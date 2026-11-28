"""Teste dos endpoints de listagem de modelos LLM e do has_api_key.

Roda sem pytest e sem servidor: `python backend/tests/test_llm_models_fallback.py`.

Cobre os criterios do HOTFIX 0.6.10 (chaves mascaradas nao travam mais a tela):
  1. `GET /configuracoes` devolve `has_api_key` explicito (banco) — a UI usa
     para habilitar "Testar conexao" e o refresh da lista com o input vazio;
  2. `GET /configuracoes/llm/nvidia/models` e `/llm/gemini/models` sem
     `?api_key=` usam a chave SALVA no banco (fallback — nunca mais "chave nao
     configurada" com chave existente);
  3. `?api_key=` (chave digitada na tela) tem prioridade sobre a do banco;
  4. `?api_key=` vazia/espacos cai no banco (nao sobrescreve com vazio);
  5. sem chav nenhuma (banco limpo, nada no request) -> 400 claro.

Nada toca na rede: httpx.get / httpx.Client sao substituidos por capturadores.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

_TMP = tempfile.mkdtemp(prefix="pandanews-models-")
os.environ["PANDANEWS_HOME"] = _TMP  # isolado da base real antes de importar

import importlib  # noqa: E402

importlib.import_module("backend.core.database").init_db()

from fastapi.testclient import TestClient  # noqa: E402

from backend.app.main import app  # noqa: E402
import httpx  # noqa: E402

cliente = TestClient(app)

falhas: list[str] = []


def check(condicao: bool, mensagem: str) -> None:
    print(f"{'PASS' if condicao else 'FAIL'} — {mensagem}")
    if not condicao:
        falhas.append(mensagem)


# --------------------------------------------- capturadores HTTP (sem rede)

CAPTURA_GET: dict = {}
CAPTURA_CLIENT: dict = {}
# Formato REAL da Google (documentação GET /v1beta/models) vs. legado da 0.6.06.
FORMATO_GEMINI = {"modo": "real"}


class _RespostaFalsa:
    def __init__(self, payload: dict) -> None:
        self.status_code = 200
        self._payload = payload
        self.text = __import__("json").dumps(payload)

    def json(self):
        return self._payload


def _fake_get(url, headers=None, timeout=None, **kw):  # usado pela NVIDIA
    CAPTURA_GET.clear()
    CAPTURA_GET.update({"url": url, "headers": headers or {}})
    return _RespostaFalsa({"data": [{"id": "mistralai/mistral-large-4-1t-a52b"}, {"id": "meta/llama-3.3-70b-instruct"}]})


class _ClientFalso:
    def __init__(self, *a, **kw):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get(self, url, params=None, headers=None):  # usado pelo Gemini
        CAPTURA_CLIENT.clear()
        CAPTURA_CLIENT.update({"url": url, "params": params or {}})
        if FORMATO_GEMINI["modo"] == "real":
            return _RespostaFalsa(
                {
                    "models": [
                        {"name": "models/gemini-2.5-flash-lite", "supportedGenerationMethods": ["generateContent"]},
                        {"name": "models/embedding-001", "supportedGenerationMethods": ["embedContent"]},
                    ],
                    "nextPageToken": None,
                }
            )
        return _RespostaFalsa(  # formato legado que a 0.6.06/0.6.07 assumia
            {
                "data": [
                    {"id": "models/gemini-2.0-flash", "supportedGenerationMethods": ["generateContent"]},
                    {"id": "models/text-embedding-004", "supportedGenerationMethods": ["embedContent"]},
                ]
            }
        )


_httpx_get_original = httpx.get
_httpx_client_original = httpx.Client
httpx.get = _fake_get
httpx.Client = _ClientFalso

try:
    AUTH = "/api/v1/auth/registro"
    CONFIG = "/api/v1/configuracoes"
    MODELOS_NV = "/api/v1/configuracoes/llm/nvidia/models"
    MODELOS_GO = "/api/v1/configuracoes/llm/gemini/models"

    # ---------------------------------------- conta A: com chave salva
    r = cliente.post(AUTH, json={"email": "chaveada@exemplo.com", "senha": "senha-de-seis"})
    token_a = r.json().get("token", "")
    H = {"Authorization": f"Bearer {token_a}"}

    r = cliente.get(CONFIG, headers=H)
    check(
        r.status_code == 200 and r.json()["nvidia_api_key"].get("has_api_key") is False,
        "GET /configuracoes sem chave: has_api_key=False explicito",
    )

    r = cliente.put(CONFIG, json={"nvidia_api_key": "chave-do-banco", "google_api_key": "chave-google-banco"}, headers=H)
    check(r.status_code == 200, "PUT /configuracoes grava as chaves")

    r = cliente.get(CONFIG, headers=H)
    check(
        r.json()["nvidia_api_key"].get("has_api_key") is True
        and r.json()["nvidia_api_key"].get("configured") is True
        and r.json()["google_api_key"].get("has_api_key") is True,
        "GET /configuracoes com chave no banco: has_api_key=True (e configured mantido)",
    )

    # ---------------------------------------- listagem NVIDIA: fallback do banco
    r = cliente.get(MODELOS_NV, headers=H)
    check(r.status_code == 200 and len(r.json()["models"]) == 2, "lista NVIDIA 200 com a chave do banco")
    check(
        CAPTURA_GET.get("headers", {}).get("Authorization") == "Bearer chave-do-banco",
        "lista NVIDIA sem ?api_key= usa a chave salva no banco (capturado no fio)",
    )

    # ---------------------------------------- listagem NVIDIA: override digitado
    r = cliente.get(MODELOS_NV, params={"api_key": "chave-digitada"}, headers=H)
    check(r.status_code == 200, "lista NVIDIA 200 com ?api_key= digitada")
    check(
        CAPTURA_GET.get("headers", {}).get("Authorization") == "Bearer chave-digitada",
        "lista NVIDIA com ?api_key= usa a chave da tela (prioridade sobre o banco)",
    )

    # ---------------------------------------- override vazio cai no banco
    r = cliente.get(MODELOS_NV, params={"api_key": "   "}, headers=H)
    check(r.status_code == 200, "lista NVIDIA aceita ?api_key= vazia sem estourar")
    check(
        CAPTURA_GET.get("headers", {}).get("Authorization") == "Bearer chave-do-banco",
        "lista NVIDIA com ?api_key= vazia cai na chave do banco (nao sobrescreve)",
    )

    # ---------------------------------------- listagem Gemini: fallback + override
    r = cliente.get(MODELOS_GO, headers=H)
    check(
        r.status_code == 200 and "gemini-2.5-flash-lite" in r.json()["models"],
        "lista Gemini 200 com a chave do banco (formato REAL: models/name, embedding filtrado)",
    )
    check(
        CAPTURA_CLIENT.get("params", {}).get("key") == "chave-google-banco",
        "lista Gemini sem ?api_key= usa a chave salva (?key= capturado)",
    )

    r = cliente.get(MODELOS_GO, params={"api_key": "chave-google-digitada"}, headers=H)
    check(
        CAPTURA_CLIENT.get("params", {}).get("key") == "chave-google-digitada",
        "lista Gemini com ?api_key= usa a chave da tela",
    )

    # ---------------------------------------- contrato real vs. legado
    FORMATO_GEMINI["modo"] = "legado"
    r = cliente.get(MODELOS_GO, headers=H)
    check(
        r.status_code == 200 and "gemini-2.0-flash" in r.json()["models"],
        "lista Gemini continua aceitando o formato legado (data/id) sem quebrar",
    )
    FORMATO_GEMINI["modo"] = "real"

    # ---------------------------------------- conta B: nenhuma chave -> 400 claro
    r = cliente.post(AUTH, json={"email": "sem-chave@exemplo.com", "senha": "senha-de-seis"})
    token_b = r.json().get("token", "")
    HB = {"Authorization": f"Bearer {token_b}"}
    r = cliente.get(CONFIG, headers=HB)
    check(
        r.json()["nvidia_api_key"].get("has_api_key") is False,
        "segunda conta sem chave: has_api_key=False (isolamento multi-tenant)",
    )
    r = cliente.get(MODELOS_NV, headers=HB)
    check(
        r.status_code == 400 and "não configurada" in r.json()["detail"],
        "sem chave nenhuma: 400 com mensagem clara",
    )
    r = cliente.get(MODELOS_GO, headers=HB)
    check(
        r.status_code == 400 and "não configurada" in r.json()["detail"],
        "Gemini sem chave nenhuma: 400 com mensagem clara",
    )

finally:
    httpx.get = _httpx_get_original
    httpx.Client = _httpx_client_original

print()
print(f"{'TUDO VERDE' if not falhas else 'FALHAS: ' + str(len(falhas))} — test_llm_models_fallback")
sys.exit(1 if falhas else 0)