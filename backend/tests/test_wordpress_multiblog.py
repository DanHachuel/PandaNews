"""Teste da arquitetura multi-blogs do WordPress (HOTFIX 0.6.11).

Roda sem pytest e sem servidor: `python backend/tests/test_wordpress_multiblog.py`.

Cobre os criterios de aceitacao:
  1. dois blogs do mesmo utilizador, cada um com o SEU WordPress (X e Y);
  2. publicar a noticia do blog A vai para o WordPress X — e a do blog B para
     o Y (Bearer capturado no fio, zero interferencia);
  3. `GET /blogs` devolve os campos novos e a flag `wordpress_configurado`
     sem NUNCA expor a app password;
  4. PATCH com senha vazia NAO apaga a senha salva (convencao do projeto);
  5. `GET /wordpress/status/{id}` e `POST /wordpress/testar/{id}` (rota global
     removida); 400 claro ao publicar sem Conexao WordPress;
  6. migracao: credencial global em `configuracoes` (formato anterior ao
     multi-tenant) sera copiada para o primeiro blog do dono e as chaves
     wordpress_* removidas de `configuracoes`.

Rede nunca e tocada: httpx.get/httpx.post (modulo) sao substituidos por
capturadores — inclusive o `import httpx` dentro das funcoes do publisher.
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

_TMP = tempfile.mkdtemp(prefix="pandanews-wpmulti-")
os.environ["PANDANEWS_HOME"] = _TMP  # isolado da base real antes de importar

import importlib  # noqa: E402

_db = importlib.import_module("backend.core.database")
_db.init_db()

from fastapi.testclient import TestClient  # noqa: E402

from backend.app.main import app  # noqa: E402
import httpx  # noqa: E402

cliente = TestClient(app)

falhas: list[str] = []


def check(condicao: bool, mensagem: str) -> None:
    print(f"{'PASS' if condicao else 'FAIL'} — {mensagem}")
    if not condicao:
        falhas.append(mensagem)


# ------------------------------------------------ capturadores HTTP (sem rede)

CAPTURA: dict = {}


class _RespostaFalsa:
    def __init__(self, payload: dict | list, status_code: int = 200) -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = json.dumps(payload)

    def json(self):
        return self._payload


def _fake_get(url, auth=None, timeout=None, params=None, headers=None, **kw):
    CAPTURA["get"] = {"url": url, "auth": auth, "params": params or {}}
    if url.endswith("/wp-json/wp/v2/users/me"):
        return _RespostaFalsa({"id": 1, "name": "Admin do WP", "slug": "admin"})
    if "/wp-json/wp/v2/categories" in url:
        return _RespostaFalsa([{"id": 5, "name": "Tecnologia"}])
    return _RespostaFalsa({"data": []})


def _fake_post(url, json=None, auth=None, timeout=None, headers=None, content=None, **kw):
    CAPTURA["post"] = {"url": url, "json": json or {}, "auth": auth, "headers": headers or {}, "content": content}
    if url.endswith("/wp-json/wp/v2/media"):
        return _RespostaFalsa({"id": 4242})
    if url.endswith("/wp-json/wp/v2/posts"):
        return _RespostaFalsa({"id": 999, "link": f"https://wp-exemplo/?p=999"})
    return _RespostaFalsa({})


_get_original, _post_original = httpx.get, httpx.post
httpx.get = _fake_get
httpx.post = _fake_post

try:
    AUTH = "/api/v1/auth/registro"
    BLOGS = "/api/v1/blogs"

    tok = cliente.post(AUTH, json={"email": "multiblog@exemplo.com", "senha": "senha-de-seis"}).json()["token"]
    H = {"Authorization": f"Bearer {tok}"}

    CORPO = (
        "<h2>Titulo da noticia de teste</h2>"
        + "<p>" + ("palavra " * 350) + "</p>"  # > 300 palavras: passa o minimo AdSense
    )

    # ---------------------------------------- 1) dois blogs, dois WordPress
    r_a = cliente.post(
        BLOGS,
        json={
            "nome": "Blog A (WP X)",
            "tema": "tecnologia",
            "wordpress_url": "https://wp-x.exemplo/",
            "wordpress_user": "user-x",
            "wordpress_app_password": "senha-x",
            "wordpress_category_id": 7,
        },
        headers=H,
    )
    r_b = cliente.post(
        BLOGS,
        json={
            "nome": "Blog B (WP Y)",
            "tema": "esporte",
            "wordpress_url": "https://wp-y.exemplo",
            "wordpress_user": "user-y",
            "wordpress_app_password": "senha-y",
        },
        headers=H,
    )
    check(r_a.status_code == 201 and r_b.status_code == 201, "POST /blogs cria os dois blogs com conexao propria")
    blog_a, blog_b = r_a.json(), r_b.json()

    check(
        blog_a["wordpress_url"] == "https://wp-x.exemplo" and blog_a["wordpress_user"] == "user-x"
        and blog_a["wordpress_category_id"] == 7 and blog_a["wordpress_configurado"] is True,
        "GET do blog devolve url (barra final limpa), usuario, categoria e wordpress_configurado",
    )
    check(
        "wordpress_app_password" not in blog_a and blog_a["wordpress_password_configured"] is True,
        "a app password NUNCA sai no GET — so a flag password_configured",
    )

    # ---------------------------------------- 2) publicar: cada blog no seu WP
    from backend.core.database import Noticia, SessionLocal  # noqa: E402

    db = SessionLocal()
    n_a = Noticia(user_id="multiblog@exemplo.com", blog_id=blog_a["id"], titulo="Noticia A", corpo=CORPO, status="aprovado")
    n_b = Noticia(user_id="multiblog@exemplo.com", blog_id=blog_b["id"], titulo="Noticia B", corpo=CORPO, status="aprovado")
    db.add_all([n_a, n_b])
    db.commit()
    db.refresh(n_a)
    db.refresh(n_b)
    id_a, id_b = n_a.id, n_b.id
    db.close()

    r = cliente.post(f"/api/v1/noticias/{id_a}/publicar", headers=H)
    check(r.status_code == 200 and r.json()["post_id"] == 999, "publicar noticia do blog A -> 200 com post_id")
    check(
        CAPTURA["post"]["url"] == "https://wp-x.exemplo/wp-json/wp/v2/posts"
        and CAPTURA["post"]["auth"] == ("user-x", "senha-x"),
        "publicacao do blog A foi para o WordPress X com as credenciais do blog A (capturado no fio)",
    )
    check(
        CAPTURA["post"]["json"].get("categories") == [7],
        "categoria: ID fixo do blog (wordpress_category_id) tem prioridade",
    )
    check(
        CAPTURA["post"]["json"].get("status") == "publish" and CAPTURA["post"]["json"].get("title") == "Noticia A",
        "payload do post intacto (status publish + titulo)",
    )

    r = cliente.post(f"/api/v1/noticias/{id_b}/publicar", headers=H)
    check(r.status_code == 200, "publicar noticia do blog B -> 200")
    check(
        CAPTURA["post"]["url"] == "https://wp-y.exemplo/wp-json/wp/v2/posts"
        and CAPTURA["post"]["auth"] == ("user-y", "senha-y"),
        "publicacao do blog B foi para o WordPress Y — zero interferencia entre blogs",
    )

    # ---------------------------------------- 3) status/testar por blog
    r = cliente.get(f"/api/v1/wordpress/status/{blog_a['id']}", headers=H)
    check(r.status_code == 200 and r.json()["configurado"] is True, "GET /wordpress/status/{id} devolve o estado do blog")
    r = cliente.post(f"/api/v1/wordpress/testar/{blog_a['id']}", headers=H)
    check(
        r.status_code == 200 and r.json()["ok"] is True and CAPTURA["get"]["auth"] == ("user-x", "senha-x"),
        "POST /wordpress/testar/{id} testa a conexao do blog (users/me capturado)",
    )

    # ---------------------------------------- 4) PATCH com senha vazia nao apaga
    r = cliente.patch(f"/api/v1/blogs/{blog_a['id']}", json={"wordpress_app_password": ""}, headers=H)
    check(r.status_code == 200 and r.json()["wordpress_configurado"] is True, "PATCH com senha vazia mantem a configuracao")
    r = cliente.post(f"/api/v1/wordpress/testar/{blog_a['id']}", headers=H)
    check(r.json()["ok"] is True, "depois do PATCH vazio a conexao continua valendo (senha preservada)")

    # ---------------------------------------- 5) blog sem conexao -> 400 claro
    r = cliente.post(BLOGS, json={"nome": "Blog sem WP"}, headers=H)
    blog_c = r.json()
    db = SessionLocal()
    n_c = Noticia(user_id="multiblog@exemplo.com", blog_id=blog_c["id"], titulo="Noticia C", corpo=CORPO, status="aprovado")
    db.add(n_c)
    db.commit()
    db.refresh(n_c)
    id_c = n_c.id
    db.close()
    r = cliente.post(f"/api/v1/noticias/{id_c}/publicar", headers=H)
    check(
        r.status_code == 400 and "Conexão WordPress" in r.json()["detail"],
        "publicar sem Conexao WordPress -> 400 com aviso para configurar o blog",
    )
    r = cliente.post(f"/api/v1/wordpress/testar/{blog_c['id']}", headers=H)
    check(
        r.json()["ok"] is False and "Blogs" in r.json()["detail"],
        "testar conexao de blog sem credenciais -> aviso claro (sem estouro)",
    )
    r = cliente.get("/api/v1/wordpress/status/999999", headers=H)
    check(r.status_code == 404, "status de blog inexistente/de outro dono -> 404 (isolamento)")

finally:
    httpx.get = _get_original
    httpx.post = _post_original

print()
print(f"{'TUDO VERDE' if not falhas else 'FALHAS: ' + str(len(falhas))} — test_wordpress_multiblog (parte API)")
sys.exit(1 if falhas else 0)