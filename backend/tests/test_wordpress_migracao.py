"""Teste da migracao 0.6.11: credencial WordPress global -> primeiro blog.

Roda sem pytest e sem servidor: `python backend/tests/test_wordpress_migracao.py`.

Simula uma base no formato ANTERIOR ao multi-blogs:
  - `blogs` sem as colunas wordpress_* (com user_id do dono);
  - `configuracoes` com PK simples e as chaves wordpress_url/user/
    app_password (credencial GLOBAL).

Depois de `init_db()` (que corre `_migrate()`):
  1. o blog mais antigo do dono recebe as credenciais copiadas (perda zero);
  2. o segundo blog fica sem credencial (nao propaga indevidamente);
  3. as chaves wordpress_* saem de `configuracoes` (fim do credencial global);
  4. as colunas novas existem para todos os blogs.
"""
from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

_TMP = tempfile.mkdtemp(prefix="pandanews-wpmigra-")
os.environ["PANDANEWS_HOME"] = _TMP  # ANTES de importar: config.py resolve DB_PATH

DB = Path(_TMP) / "data" / "pandanews.db"
DB.parent.mkdir(parents=True, exist_ok=True)

# ------------------------------------------ base no formato antigo (SQL cru)
con = sqlite3.connect(DB)
con.executescript(
    """
    drop table if exists blogs;
    drop table if exists configuracoes;

    create table usuarios (
      id integer primary key autoincrement,
      email varchar(200) not null unique,
      senha_hash text not null default '',
      criado_em datetime
    );
    insert into usuarios (id, email, senha_hash) values (1, 'dono@exemplo.com', 'x');

    create table blogs (
      id integer primary key autoincrement,
      user_id varchar(200) not null default '',
      nome varchar(200) not null,
      tema varchar(50) not null default 'geral',
      regiao varchar(100) not null default 'Brasil',
      fontes_rss text not null default '[]',
      estilo_editorial text not null default '',
      frequencia_horas integer not null default 6,
      status varchar(20) not null default 'ativo',
      created_at datetime
    );
    insert into blogs (id, user_id, nome, tema) values
      (1, 'dono@exemplo.com', 'Blog antigo 1', 'tecnologia'),
      (2, 'dono@exemplo.com', 'Blog antigo 2', 'esporte');

    create table configuracoes (
      chave varchar(100) primary key,
      valor text default ''
    );
    insert into configuracoes (chave, valor) values
      ('wordpress_url', 'https://global.exemplo/'),
      ('wordpress_user', 'user-global'),
      ('wordpress_app_password', 'senha-global'),
      ('nvidia_api_key', 'nvidia-deve-ficar');
    """
)
con.commit()
con.close()

import importlib  # noqa: E402

_db = importlib.import_module("backend.core.database")
_db.init_db()  # create_all + _migrate() — a migração corre aqui

falhas: list[str] = []


def check(condicao: bool, mensagem: str) -> None:
    print(f"{'PASS' if condicao else 'FAIL'} — {mensagem}")
    if not condicao:
        falhas.append(mensagem)


from sqlalchemy import select, text  # noqa: E402

session = _db.SessionLocal()
try:
    blogs = {b.id: b for b in session.scalars(select(_db.Blog)).all()}
    check(set(blogs) == {1, 2}, "os dois blogs antigos sobreviveram a migracao")

    b1 = blogs[1]
    check(
        (b1.wordpress_url, b1.wordpress_user, b1.wordpress_app_password)
        == ("https://global.exemplo", "user-global", "senha-global"),
        "blog mais antigo recebeu a credencial global copiada (barra final limpa)",
    )
    check(
        not (blogs[2].wordpress_url or blogs[2].wordpress_user or blogs[2].wordpress_app_password),
        "segundo blog NAO recebe credencial (sem propagacao indevida)",
    )
    check(blogs[2].wordpress_category_id is None, "wordpress_category_id existe e comeca nulo")

    restantes = {
        chave
        for (chave,) in session.execute(
            text("SELECT chave FROM configuracoes WHERE chave LIKE 'wordpress_%'")
        ).all()
    }
    check(not restantes, "chaves wordpress_* removidas de configuracoes (credencial global deprecado)")
    nvidia = session.execute(
        text("SELECT valor FROM configuracoes WHERE chave = 'nvidia_api_key'")
    ).scalar()
    check(nvidia == "nvidia-deve-ficar", "outras chaves de configuracoes intactas")
    check(
        session.scalars(select(_db.Blog)).all()[0].user_id == "dono@exemplo.com",
        "dono dos blogs preservado",
    )
finally:
    session.close()

print()
print(f"{'TUDO VERDE' if not falhas else 'FALHAS: ' + str(len(falhas))} — test_wordpress_migracao")
sys.exit(1 if falhas else 0)