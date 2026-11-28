"""Teste de conexão LLM (/api/v1/llm/test) — por provedor, sem travas."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.routers.auth import user_id_de, usuario_atual
from backend.app.schemas import LlmTestIn
from backend.core.database import Configuracao, Usuario, get_db
from backend.core.llm_router import test_provider

router = APIRouter(prefix="/llm", tags=["llm"])


def _aplicar_override(db: Session, uid: str, provider: str, payload: LlmTestIn) -> None:
    """HOTFIX 0.6.08 — grava os valores atuais da tela antes de testar.

    Sem isto, "Testar conexão" provava a chave/modelo que estavam no banco,
    não os que o utilizador acabou de escrever — e o botão precisava de um
    PUT prévio. A gravação segue o mesmo contrato do PUT /configuracoes:
    vazio não apaga segredo existente e o id do modelo sai limpo
    (`nvidia_nim/` fora; no Google, o id técnico do catálogo).
    """
    from backend.core.llm_router import limpar_nome_modelo, normalizar_modelo_google

    dados: dict[str, str] = {}
    if payload.api_key and payload.api_key.strip():
        dados[f"{provider}_api_key"] = payload.api_key.strip()
    if payload.base_url and payload.base_url.strip():
        dados[f"{provider}_base_url"] = payload.base_url.strip()
    if payload.model and payload.model.strip():
        bruto = payload.model.strip()
        valor = normalizar_modelo_google(bruto) if provider == "google" else limpar_nome_modelo(bruto)
        if valor:
            dados[f"{provider}_model"] = valor

    for chave, valor in dados.items():
        # chave composta (user_id, chave): cada conta tem as suas settings
        row = db.get(Configuracao, (uid, chave))
        if row is None:
            db.add(Configuracao(user_id=uid, chave=chave, valor=valor))
        else:
            row.valor = valor
    if dados:
        db.commit()


@router.post("/test")
def testar_llm(
    payload: LlmTestIn,
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(usuario_atual),
) -> dict:
    # testa com as chaves DO UTILIZADOR, não com as de outro
    provider = payload.provider.strip().lower()
    uid = user_id_de(usuario)
    _aplicar_override(db, uid, provider, payload)
    return test_provider(db, provider, uid)