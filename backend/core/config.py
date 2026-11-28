"""Configuração de runtime do PandaNews.

Resolve a raiz estável do runtime (mesma lógica do CLI em Node):
PANDANEWS_HOME -> ~/.pandanews. Carrega .env quando presente.
"""
from __future__ import annotations

import os
from pathlib import Path

try:
    from dotenv import load_dotenv

    load_dotenv()
except Exception:  # noqa: S110 - .env é opcional
    pass


def resolve_home() -> Path:
    env = os.environ.get("PANDANEWS_HOME")
    if env:
        return Path(env).expanduser().resolve()
    return Path.home() / ".pandanews"


HOME = resolve_home()
DATA_DIR = HOME / "data"
IMAGES_DIR = DATA_DIR / "imagens"
DB_PATH = DATA_DIR / "pandanews.db"
DB_URL = os.environ.get("PANDANEWS_DB_URL", f"sqlite:///{DB_PATH}")

# Raiz do pacote (backend/core/config.py -> parents[2])
PKG_DIR = Path(__file__).resolve().parents[2]
LEGAL_DIR = PKG_DIR / "legal"

SUPABASE_URL = os.environ.get("SUPABASE_URL", "")
SUPABASE_SERVICE_ROLE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")

DEFAULT_LLM_BASE_URLS = {
    "nvidia": "https://integrate.api.nvidia.com/v1",
    "google": "https://generativelanguage.googleapis.com/v1beta/openai",
}
# Modelos precisam existir no catálogo do provedor. O default anterior da
# NVIDIA (meta/llama-3.3-70b-instruct) chegou ao fim da vida em 2026-08-26 e
# passou a devolver HTTP 410 "Gone" — o sintoma que o usuário via como 404.
# `mistralai/mistral-large-2-instruct` está no catálogo atual (verificado
# contra https://integrate.api.nvidia.com/v1/models).
DEFAULT_LLM_MODELS = {
    "nvidia": "mistralai/mistral-large-2-instruct",
    # HOTFIX 0.6.06: `gemini-3.8-flash` não existe no catálogo — obrigava o
    # utilizador a adivinhar o nome no campo de texto livre. O select dinâmico
    # (GET /configuracoes/llm/gemini/models) passa a listar os modelos reais.
    "google": "gemini-1.5-flash",
}
