"""Backend opcional Supabase (Fase 6).

Detecção automática de credenciais em SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY
(ambiente — verificação de plataformas) ou na tabela configuracoes (chaves
supabase_url / supabase_service_role_key). Oferece teste de conexão, schema SQL
para o painel do Supabase e migração dos dados locais (SQLite → Supabase).
Serviços opcionais nunca bloqueiam o funcionamento local do app.
"""
from __future__ import annotations

from sqlalchemy import select

TABELAS_ESPERADAS = ("blogs", "noticias", "configuracoes", "logs", "usuarios")

SCHEMA_SQL = """-- PandaNews — schema para Supabase (execute no SQL Editor do painel)
-- Multi-tenant: user_id (e-mail do dono) em blogs, noticias e configuracoes.
-- O bucket de imagens (pandanews-imagens) e criado no painel: Storage →
-- New bucket → nome "pandanews-imagens" → Public bucket.
create table if not exists public.blogs (
  id bigint primary key generated always as identity,
  user_id text not null default '',
  nome text not null,
  tema text not null default 'geral',
  regiao text not null default 'Brasil',
  fontes_rss text not null default '[]',
  estilo_editorial text not null default '',
  frequencia_horas integer not null default 6,
  status text not null default 'ativo',
  -- HOTFIX 0.6.11: conexão WordPress própria de cada blog (multi-blogs)
  wordpress_url text not null default '',
  wordpress_user text not null default '',
  wordpress_app_password text not null default '',
  wordpress_category_id bigint,
  created_at timestamptz not null default now()
);

-- 0.6.11: bases Supabase já criadas antes do multi-blogs — colunas novas sem
-- perder dados (o app password fica na coluna; o GET nunca a expõe).
alter table public.blogs add column if not exists wordpress_url text not null default '';
alter table public.blogs add column if not exists wordpress_user text not null default '';
alter table public.blogs add column if not exists wordpress_app_password text not null default '';
alter table public.blogs add column if not exists wordpress_category_id bigint;

create table if not exists public.noticias (
  id bigint primary key generated always as identity,
  user_id text not null default '',
  blog_id bigint not null references public.blogs(id) on delete cascade,
  titulo text not null default '',
  corpo text not null default '',
  resumo text not null default '',
  imagem_url text not null default '',
  status text not null default 'rascunho',
  llm_provider text not null default '',
  wordpress_post_id bigint,
  fonte_url text not null default '',
  fonte_titulo text not null default '',
  created_at timestamptz not null default now()
);

create table if not exists public.configuracoes (
  user_id text not null default '',
  chave text not null,
  valor text not null default '',
  primary key (user_id, chave)
);

create table if not exists public.logs (
  id bigint primary key generated always as identity,
  blog_id bigint references public.blogs(id) on delete cascade,
  etapa text not null default '',
  status text not null default '',
  mensagem text not null default '',
  created_at timestamptz not null default now()
);

create table if not exists public.usuarios (
  id bigint primary key generated always as identity,
  email text not null unique,
  senha_hash text not null default '',
  criado_em timestamptz not null default now()
);

-- Índices de isolamento: toda a consulta filtra por user_id.
create index if not exists blogs_user_id_idx on public.blogs(user_id);
create index if not exists noticias_user_id_idx on public.noticias(user_id);
"""


def obter_credenciais(user_id: str = "") -> dict:
    """Credenciais do Supabase: ambiente tem prioridade; senão, configuracoes.

    Multi-tenant: as credenciais guardadas no banco são do utilizador
    (chave composta ``user_id`` + ``chave``).
    """
    import os

    url = os.environ.get("SUPABASE_URL", "")
    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")
    if url and key:
        return {"url": url, "key": key, "origem": "ambiente"}
    from backend.core.database import Configuracao, SessionLocal

    db = SessionLocal()
    try:
        row_url = db.get(Configuracao, (user_id or "", "supabase_url"))
        row_key = db.get(Configuracao, (user_id or "", "supabase_service_role_key"))
        if row_url and row_url.valor and row_key and row_key.valor:
            return {"url": row_url.valor, "key": row_key.valor, "origem": "configuracoes"}
    finally:
        db.close()
    return {"url": "", "key": "", "origem": ""}


def _client(user_id: str = ""):
    from supabase import create_client

    cred = obter_credenciais(user_id)
    if not (cred["url"] and cred["key"]):
        raise RuntimeError(
            "Credenciais do Supabase não encontradas. Defina SUPABASE_URL e SUPABASE_SERVICE_ROLE_KEY "
            "no ambiente ou informe-as em Configurações → Banco de dados."
        )
    return create_client(cred["url"], cred["key"])


def _tabela_existe(client, tabela: str) -> bool:
    try:
        client.table(tabela).select("*").limit(1).execute()
        return True
    except Exception as exc:  # noqa: BLE001
        msg = str(exc).lower()
        if "relation" in msg or "does not exist" in msg or "pgrst205" in msg:
            return False
        raise


def testar_conexao(user_id: str = "") -> dict:
    """Testa a conexão e a existência do schema (sem criar nada sozinho)."""
    client = _client(user_id)
    faltando = [t for t in TABELAS_ESPERADAS if not _tabela_existe(client, t)]
    if faltando:
        return {
            "ok": False,
            "detail": f"Conexão ok, mas faltam as tabelas: {', '.join(faltando)}. Execute o schema SQL no painel do Supabase (botão 'Ver schema SQL').",
            "faltando": faltando,
        }
    return {"ok": True, "detail": "Conexão ok e schema encontrado."}


def criar_backup_sqlite() -> dict:
    """Copia o banco local para data/backups/pandanews_AAAAMMDD_HHMMSS.db.

    Corre ANTES de qualquer migração: se algo correr mal, o original está
    intacto e datado. Em banco que não é SQLite, não há o que copiar.
    """
    import shutil
    from datetime import datetime, timezone

    from backend.core.config import DB_PATH, DB_URL

    if not DB_URL.startswith("sqlite") or not DB_PATH.exists():
        return {"ok": True, "criado": False, "detail": "Banco não-SQLite ou ainda vazio — nada a copiar."}

    backups = DB_PATH.parent / "backups"
    backups.mkdir(parents=True, exist_ok=True)
    carimbo = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    destino = backups / f"pandanews_{carimbo}.db"
    shutil.copy2(DB_PATH, destino)
    return {
        "ok": True,
        "criado": True,
        "backup": str(destino),
        "nome": destino.name,
        "tamanho_bytes": destino.stat().st_size,
        "detail": f"Backup criado em {destino}.",
    }


def migrar_do_sqlite(user_id: str = "") -> dict:
    """Copia OS DADOS DO UTILIZADOR para o Supabase (multi-tenant).

    O backup do SQLite é feito ANTES de tocar no destino: a migração é
    destrutiva do ponto de vista do utilizador (os dados passam a viver na
    nuvem) e precisa de rede de segurança. Só migra o que é do dono.
    """
    from backend.core.database import Blog, Configuracao, Log, Noticia, SessionLocal, Usuario

    backup = criar_backup_sqlite()
    uid = user_id or ""

    client = _client(uid)
    faltando = [t for t in TABELAS_ESPERADAS if not _tabela_existe(client, t)]
    if faltando:
        raise RuntimeError(
            f"Faltam as tabelas no Supabase: {', '.join(faltando)} — execute o schema SQL antes de migrar."
        )

    db = SessionLocal()
    migrados: dict[str, int] = {}
    try:
        blogs = db.scalars(select(Blog).where(Blog.user_id == uid)).all()
        if blogs:
            client.table("blogs").upsert(
                [
                    {
                        "id": b.id,
                        "user_id": b.user_id or "",
                        "nome": b.nome,
                        "tema": b.tema,
                        "regiao": b.regiao,
                        "fontes_rss": b.fontes_rss,
                        "estilo_editorial": b.estilo_editorial,
                        "frequencia_horas": b.frequencia_horas,
                        "status": b.status,
                        "created_at": b.created_at.isoformat() if b.created_at else None,
                    }
                    for b in blogs
                ]
            ).execute()
        migrados["blogs"] = len(blogs)

        noticias = db.scalars(select(Noticia).where(Noticia.user_id == uid)).all()
        if noticias:
            client.table("noticias").upsert(
                [
                    {
                        "id": n.id,
                        "user_id": n.user_id or "",
                        "blog_id": n.blog_id,
                        "titulo": n.titulo,
                        "corpo": n.corpo,
                        "resumo": n.resumo,
                        "imagem_url": n.imagem_url,
                        "status": n.status,
                        "llm_provider": n.llm_provider,
                        "fonte_url": n.fonte_url or "",
                        "fonte_titulo": n.fonte_titulo or "",
                        "created_at": n.created_at.isoformat() if n.created_at else None,
                    }
                    for n in noticias
                ]
            ).execute()
        migrados["noticias"] = len(noticias)

        confs = db.scalars(select(Configuracao).where(Configuracao.user_id == uid)).all()
        if confs:
            client.table("configuracoes").upsert(
                [{"user_id": c.user_id or "", "chave": c.chave, "valor": c.valor} for c in confs]
            ).execute()
        migrados["configuracoes"] = len(confs)

        logs = db.scalars(select(Log).order_by(Log.created_at.desc()).limit(200)).all()
        if logs:
            client.table("logs").upsert(
                [
                    {
                        "id": l.id,
                        "blog_id": l.blog_id,
                        "etapa": l.etapa,
                        "status": l.status,
                        "mensagem": l.mensagem,
                        "created_at": l.created_at.isoformat() if l.created_at else None,
                    }
                    for l in logs
                ]
            ).execute()
        migrados["logs"] = len(logs)

        usuarios = db.scalars(select(Usuario)).all()
        if usuarios:
            client.table("usuarios").upsert(
                [
                    {
                        "id": u.id,
                        "email": u.email,
                        "senha_hash": u.senha_hash,
                        "criado_em": u.criado_em.isoformat() if u.criado_em else None,
                    }
                    for u in usuarios
                ]
            ).execute()
        migrados["usuarios"] = len(usuarios)
    finally:
        db.close()

    resultado: dict = {"ok": True, "migrados": migrados, "backup": backup}
    if backup.get("criado"):
        resultado["detail"] = (
            f"{sum(migrados.values())} registo(s) migrado(s). "
            f"Backup do SQLite guardado em {backup['backup']}."
        )
    return resultado
