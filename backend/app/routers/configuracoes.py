"""Configurações (/api/v1/configuracoes) — API keys mascaradas, sem travas."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.app.routers.auth import user_id_de, usuario_atual
from backend.app.schemas import ConfiguracoesPatch
from backend.core.config import DEFAULT_LLM_BASE_URLS, DEFAULT_LLM_MODELS, SUPABASE_URL
from backend.core.database import Configuracao, Usuario, get_db
from backend.core.llm_router import get_config, limpar_nome_modelo, normalizar_modelo_google

router = APIRouter(prefix="/configuracoes", tags=["configuracoes"])

SECRET_KEYS = ("nvidia_api_key", "google_api_key", "supabase_service_role_key")

# Chaves de configuração que guardam id de modelo — passam pela sanitização
# do prefixo de proxy (`nvidia_nim/`) tanto na leitura quanto na escrita.
CHAVES_MODELO = ("nvidia_model", "google_model")


def _mask(value: str) -> dict:
    # HOTFIX 0.6.10: `has_api_key` explícito — a UI usa esta flag para decidir
    # se o botão "Testar conexão"/↻ pode actuar (chave no banco, input vazio).
    if not value:
        return {"configured": False, "has_api_key": False, "preview": ""}
    if len(value) <= 8:
        return {"configured": True, "has_api_key": True, "preview": "••••"}
    return {"configured": True, "has_api_key": True, "preview": f"{value[:4]}••••{value[-4:]}"}


def _listar_backups() -> list[dict]:
    """Backups do SQLite em data/backups (mais recente primeiro)."""
    from backend.core.config import DATA_DIR

    pasta = DATA_DIR / "backups"
    if not pasta.exists():
        return []
    arquivos = sorted(pasta.glob("pandanews_*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
    return [
        {
            "nome": p.name,
            "tamanho_bytes": p.stat().st_size,
            "criado_em": datetime.fromtimestamp(p.stat().st_mtime, timezone.utc).isoformat(),
        }
        for p in arquivos[:10]
    ]


def _status_banco(db: Session, user_id: str = "") -> dict:
    """Estado do banco activo para a UI — 'SQLite local' ou 'Supabase conectado'.

    Nunca levanta: uma falha ao inspeccionar o Supabase (dependência ausente,
    projecto alcançável mas sem schema) degrada para "SQLite local" com a nota
    do problema. A página de Configurações não pode ficar em branco por causa
    de um serviço opcional.
    """
    backups = _listar_backups()
    migrado = get_config(db, "supabase_migrado", "", user_id) == "true"

    try:
        from backend.core import supabase_db

        cred = supabase_db.obter_credenciais(user_id)
    except Exception as exc:  # noqa: BLE001 — Supabase é opcional
        return {
            "backend": "sqlite",
            "rotulo": "SQLite local",
            "detectado": False,
            "migrado": migrado,
            "backups": backups,
            "detalhe": f"Dados em data/pandanews.db nesta máquina (Supabase indisponível: {exc})",
        }

    detectado = bool(cred["url"] and cred["key"])
    em_uso = get_config(db, "db_backend", "supabase" if detectado else "sqlite", user_id)

    if em_uso == "supabase" and detectado:
        return {
            "backend": "supabase",
            "rotulo": "Supabase conectado",
            "detectado": True,
            "migrado": migrado,
            "backups": backups,
            "detalhe": f"Projeto: {cred['url'].split('//')[-1].split('.')[0]} (credencial em: {cred['origem']})",
        }
    return {
        "backend": "sqlite",
        "rotulo": "SQLite local",
        "detectado": detectado,
        "migrado": migrado,
        "backups": backups,
        "detalhe": "Dados em data/pandanews.db nesta máquina" + (
            " (credenciais Supabase disponíveis para migrar)" if detectado else ""
        ),
    }


@router.get("")
def obter_configuracoes(
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(usuario_atual),
) -> dict:
    uid = user_id_de(usuario)
    return {
        "nvidia_api_key": _mask(get_config(db, "nvidia_api_key", user_id=uid)),
        "nvidia_base_url": get_config(db, "nvidia_base_url", DEFAULT_LLM_BASE_URLS["nvidia"], uid),
        "nvidia_model": limpar_nome_modelo(get_config(db, "nvidia_model", DEFAULT_LLM_MODELS["nvidia"], uid)),
        "google_api_key": _mask(get_config(db, "google_api_key", user_id=uid)),
        "google_base_url": get_config(db, "google_base_url", DEFAULT_LLM_BASE_URLS["google"], uid),
        "google_model": limpar_nome_modelo(get_config(db, "google_model", DEFAULT_LLM_MODELS["google"], uid)),
        "llm_fallback_ordem": get_config(db, "llm_fallback_ordem", "nvidia,google", uid),
        "db_backend": get_config(db, "db_backend", "supabase" if SUPABASE_URL else "sqlite", uid),
        "supabase_url": SUPABASE_URL,
        "supabase_service_role_key": _mask(get_config(db, "supabase_service_role_key", user_id=uid)),
        "scheduler_ativo": get_config(db, "scheduler_ativo", "true", uid) == "true",
        "intervalo_padrao_horas": int(get_config(db, "intervalo_padrao_horas", "6", uid) or 6),
        "meta_diaria": int(get_config(db, "meta_diaria", "3", uid) or 3),
        "supabase_detectado": bool(SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY)
        or bool(get_config(db, "supabase_url", user_id=uid) and get_config(db, "supabase_service_role_key", user_id=uid)),
        "banco": _status_banco(db, uid),
    }


@router.get("/llm/nvidia/models")
def listar_modelos_nvidia(
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(usuario_atual),
    # HOTFIX 0.6.10: query param opcional (`?api_key=`) — default None puro (não
    # Query()) para a chamada directa em testes continuar a funcionar: o valor
    # literal do default seria um objecto FastAPI, nunca None.
    api_key: str | None = None,
) -> dict:
    """Lista os modelos NVIDIA NIM disponíveis para a chave configurada.

    Proxy: a API key fica no banco local e nunca é exposta ao frontend.
    Retorna 400 sem chave; 502 em falha de consulta. A Base URL é normalizada
    pelo mesmo helper do Thunderbolt, então ``/v1``, ``/v1/models`` e
    ``/v1/chat/completions`` são aceitos sem duplicar o sufixo.

    HOTFIX 0.5.03: os ids voltam **limpos** — sem o prefixo ``nvidia_nim/``
    de convenção do LiteLLM. O frontend só exibe (e só pode salvar) o id que
    a API da NVIDIA aceita no ``/chat/completions``.

    HOTFIX 0.6.10: ``?api_key=`` (opcional) tem prioridade — a chave digitada
    na tela funciona sem ser salva. Vazia ou ausente, cai na chave do banco:
    a listagem nunca mais falha por "chave não configurada" quando existe
    chave salva (mesmo fallback da geração de texto).
    """
    import httpx

    from backend.core.llm_router import _normalizar_base_url, provider_config

    cfg = provider_config(db, "nvidia", user_id_de(usuario))
    if api_key and api_key.strip():
        cfg = {**cfg, "api_key": api_key.strip()}
    if not cfg["api_key"]:
        raise HTTPException(status_code=400, detail="API Key da NVIDIA não configurada — adicione-a antes de listar os modelos.")
    base = _normalizar_base_url(cfg["base_url"])
    if not base:
        raise HTTPException(status_code=400, detail=f"Base URL da NVIDIA inválida: {cfg['base_url']!r}")
    url = f"{base}/models"
    try:
        resposta = httpx.get(
            url,
            headers={"Accept": "application/json", "Authorization": f"Bearer {cfg['api_key']}"},
            timeout=20.0,
        )
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"Erro ao consultar a NVIDIA: {exc}") from exc
    if resposta.status_code in (401, 403):
        raise HTTPException(
            status_code=502,
            detail=f"A NVIDIA recusou a API key (HTTP {resposta.status_code}). Verifique a chave em Configurações.",
        )
    if resposta.status_code != 200:
        raise HTTPException(
            status_code=502,
            detail=f"NVIDIA respondeu {resposta.status_code}: {resposta.text[:200]}",
        )
    try:
        dados = resposta.json()
    except ValueError as exc:
        raise HTTPException(status_code=502, detail="A NVIDIA devolveu uma resposta que não é JSON.") from exc
    # Ids limpos: `nvidia_nim/` (convenção LiteLLM) fora, `fornecedor/modelo` intacto.
    ids = sorted({limpar_nome_modelo(m.get("id")) for m in (dados.get("data") or []) if m.get("id")})
    if not ids:
        raise HTTPException(status_code=502, detail="A NVIDIA não devolveu nenhum modelo para esta chave.")
    modelo_atual = limpar_nome_modelo(cfg["model"])
    return {
        "models": ids,
        "modelo_atual": modelo_atual,
        "base_url": cfg["base_url"],
        "modelo_atual_disponivel": modelo_atual in ids,
    }


GEMINI_MODELS_URL = "https://generativelanguage.googleapis.com/v1beta/models"


def _modelo_gemini_util(item: dict) -> bool:
    """True só para modelos que geram texto (ignora embedding e correlatos)."""
    metodos = item.get("supportedGenerationMethods") or []
    if not isinstance(metodos, list):
        return True
    return "generateContent" in metodos


@router.get("/llm/gemini/models")
def listar_modelos_gemini(
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(usuario_atual),
    api_key: str | None = None,
) -> dict:
    """Lista os modelos Gemini disponíveis para a chave configurada.

    HOTFIX 0.6.06: parity com a NVIDIA — acabou o campo de texto livre com um
    default inválido (`gemini-3.8-flash`). A chave do Google é passada como
    query param (`?key=`), que é o esquema da Generative Language API; ela
    fica no banco local e nunca é exposta ao frontend.

    Filtra apenas modelos com `generateContent` (ignora embedding) e devolve os
    ids **sem** o prefixo `models/`, ordenados.

    HOTFIX 0.6.10: ``?api_key=`` (opcional) tem prioridade — a chave digitada
    na tela funciona sem ser salva. Vazia ou ausente, cai na chave do banco.
    """
    import httpx

    from backend.core.llm_router import provider_config

    cfg = provider_config(db, "google", user_id_de(usuario))
    if api_key and api_key.strip():
        cfg = {**cfg, "api_key": api_key.strip()}
    if not cfg["api_key"]:
        raise HTTPException(
            status_code=400,
            detail="API Key do Google não configurada — adicione-a antes de listar os modelos.",
        )
    try:
        # trust_env=False: o backend destacado herda o ambiente do launcher e um
        # proxy do sistema pendurava a consulta (hotfix 0.6.06).
        with httpx.Client(timeout=30.0, trust_env=False) as client:
            resposta = client.get(
                GEMINI_MODELS_URL,
                params={"key": cfg["api_key"]},
                headers={"Accept": "application/json"},
            )
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"Erro ao consultar o Google: {exc}") from exc
    if resposta.status_code in (401, 403):
        raise HTTPException(
            status_code=502,
            detail="O Google recusou a API key (HTTP "
            f"{resposta.status_code}). Verifique a chave em Configurações.",
        )
    if resposta.status_code != 200:
        raise HTTPException(
            status_code=502,
            detail=f"Google respondeu {resposta.status_code}: {resposta.text[:200]}",
        )
    try:
        dados = resposta.json()
    except ValueError as exc:
        raise HTTPException(status_code=502, detail="O Google devolveu uma resposta que não é JSON.") from exc
    # HOTFIX 0.6.10 — parsing do contrato REAL da Google (confirmado na
    # documentação de GET /v1beta/models): envelope `models`, cada item com o
    # campo `name` (`models/gemini-1.5-flash`) e `supportedGenerationMethods`.
    # A 0.6.06/0.6.07 lia `data` + `id` (formato OpenAI) — contra a API real a
    # lista vinha sempre vazia ("nenhum modelo de texto"). Mantida tolerância
    # ao formato antigo (`data`/`id`) para não quebrar o que já existe.
    items = dados.get("models") or dados.get("data") or []
    ids = sorted(
        {
            limpo
            for limpo in (
                str(m.get("name") or m.get("id") or "").replace("models/", "", 1)
                for m in items
                if (m.get("name") or m.get("id")) and _modelo_gemini_util(m)
            )
            if limpo
        }
    )
    if not ids:
        raise HTTPException(status_code=502, detail="O Google não devolveu nenhum modelo de texto para esta chave.")
    # HOTFIX 0.6.07: o id guardado no banco pode ser um nome de exibição da UI
    # antiga; normalizar aqui faz `modelo_atual_disponivel` comparar id com id —
    # sem isso um modelo válido aparecia como "fora do catálogo" na UI.
    modelo_atual = normalizar_modelo_google(
        limpar_nome_modelo(get_config(db, "google_model", DEFAULT_LLM_MODELS["google"], user_id_de(usuario)))
    )
    return {
        "models": ids,
        "modelo_atual": modelo_atual,
        "base_url": cfg["base_url"],
        # O nome sujo NÃO entra na lista: a UI só pode selecionar ids reais.
        "modelo_atual_disponivel": modelo_atual in ids,
    }


@router.post("/testar-supabase")
def testar_supabase(
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(usuario_atual),
) -> dict:
    from backend.core import supabase_db

    uid = user_id_de(usuario)
    try:
        cred = supabase_db.obter_credenciais(uid)
        return {**supabase_db.testar_conexao(uid), "credencial_em": cred["origem"]}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "detail": str(exc)[:400]}


@router.get("/schema-supabase")
def schema_supabase() -> dict:
    from backend.core import supabase_db

    return {"sql": supabase_db.SCHEMA_SQL}


@router.post("/migrar-supabase")
def migrar_supabase(
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(usuario_atual),
) -> dict:
    from backend.core import supabase_db

    uid = user_id_de(usuario)
    try:
        return supabase_db.migrar_do_sqlite(uid)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "detail": str(exc)[:400]}


@router.put("")
def salvar_configuracoes(
    payload: ConfiguracoesPatch,
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(usuario_atual),
) -> dict:
    uid = user_id_de(usuario)
    data = payload.model_dump(exclude_none=True)
    for chave, valor in data.items():
        # user_id nunca vem do payload: muda de dono é privilégio do servidor
        if chave == "user_id":
            continue
        if chave in CHAVES_MODELO and isinstance(valor, str):
            # HOTFIX 0.5.03: grava só o id limpo — `nvidia_nim/` nunca entra
            # no banco, então a UI e a próxima chamada já nascem corretas.
            valor = limpar_nome_modelo(valor)
            if not valor:
                continue  # string vazia após limpeza não apaga o modelo atual
        if chave in SECRET_KEYS and isinstance(valor, str) and valor.strip() == "":
            continue  # vazio não apaga segredo existente (UX sem travas)
        if isinstance(valor, bool):
            valor = "true" if valor else "false"
        # chave composta (user_id, chave): cada conta tem as suas settings
        row = db.get(Configuracao, (uid, chave))
        if row is None:
            row = Configuracao(user_id=uid, chave=chave, valor=str(valor))
            db.add(row)
        else:
            row.valor = str(valor)
    db.commit()
    if "scheduler_ativo" in data:
        from backend.core import scheduler

        bruto = data["scheduler_ativo"]
        ligado = bruto if isinstance(bruto, bool) else str(bruto).lower() == "true"
        if ligado and not scheduler.esta_ativo():
            scheduler.iniciar()
            scheduler.recarregar()
        elif ligado:
            scheduler.recarregar()
        else:
            scheduler.parar()
    return obter_configuracoes(db, usuario)
