"""Router de LLM do PandaNews — réplica da integração NVIDIA do Thunderbolt.

O projeto Thunderbolt (referência que funciona) fala com provedores
OpenAI-compatible — NVIDIA NIM, Gemini etc. — por **HTTP direto**:

    POST {base_url}/chat/completions
    Authorization: Bearer <api_key>
    Content-Type:  application/json
    {"model": ..., "messages": [...], "max_tokens": ..., "temperature": 0}

Este módulo copia essa estrutura exata, trocando `requests` por `httpx` (já
dependência do PandaNews). Nenhum SDK novo é necessário — em particular a
biblioteca `openai` **não** é usada: ela não está declarada em
requirements.txt, então instalá-la quebraria o backend com ImportError em
toda instalação nova (foi exatamente o que derrubou o fluxo antes).

Fallback implacável: qualquer exceção — HTTP 4xx/5xx (inclusive 404/410 de
modelo descontinuado), timeout, erro de rede ou JSON inválido — é registrada e
o próximo provedor da lista é acionado imediatamente. Nada escapa.
"""
from __future__ import annotations

import asyncio
import inspect
import logging
import re
from urllib.parse import urlsplit, urlunsplit

import httpx

from backend.core.config import DEFAULT_LLM_BASE_URLS, DEFAULT_LLM_MODELS

PROVEDORES = ("nvidia", "google")

# Nomes exibidos no log — a mensagem de fallback usa estes rótulos.
NOMES_PROVEDORES = {"nvidia": "NVIDIA", "google": "Google Gemini"}

# ------------------------------------------------- cliente HTTP (hotfix 0.6.01)
#
# TIMEOUT GENEROSO: a NVIDIA demora a responder em modelos grandes (o sintoma
# clássico era `httpx.ReadTimeout` a cortar a chamada). 5 minutos de leitura e
# 30 segundos de conexão.
TIMEOUT_LEITURA_SEGUNDOS = 300.0
TIMEOUT_CONEXAO_SEGUNDOS = 30.0
#
# IGNORAR PROXIES DO SISTEMA: o `httpx` lê HTTP_PROXY/HTTPS_PROXY/ALL_PROXY do
# ambiente por omissão (`trust_env=True`). O backend corre DESTACADO e herda o
# ambiente do launcher — um proxy mal configurado (ou configurado para outra
# rede) pendura a requisição em vez de a completar. A chamada à NVIDIA é
# DIRECTA: `trust_env=False`.
TRUST_ENV = False

# Mantido por compatibilidade (testes e leituras antigas).
TIMEOUT_SEGUNDOS = TIMEOUT_LEITURA_SEGUNDOS


def cliente_http() -> httpx.Client:
    """Cliente HTTP do router: timeout generoso e sem proxies do sistema."""
    return httpx.Client(
        timeout=httpx.Timeout(TIMEOUT_LEITURA_SEGUNDOS, connect=TIMEOUT_CONEXAO_SEGUNDOS),
        trust_env=TRUST_ENV,
    )

# Prefixos de convenção de proxy (LiteLLM e correlatos). A API da NVIDIA NIM
# recebe o id "cru" do modelo — `mistralai/mistral-large-4-1t-a52b` — e não
# reconhece `nvidia_nim/` na frente: devolve 404/400 de "model not found".
# A barra dentro do id (`fornecedor/modelo`) é legítima e NÃO é removida;
# apenas o prefixo de proxy é.
PREFIXOS_PROXY = ("nvidia_nim/",)

# Fallback seguro do Google: modelo garantidamente no catálogo e com
# `generateContent`. Usado quando o nome guardado está irrecuperável.
GEMINI_MODELO_SEGURO = "gemini-1.5-flash"

# O id técnico do Gemini é `gemini-2.5-flash-lite`: minúsculas, sem espaços,
# sem parênteses. A UI antiga (campo de texto livre) deixava gravar no banco
# textos de EXIBIÇÃO como `gemini 2.5 Flash Lite (atual)`, e a API responde
# `HTTP 400 (unexpected model name format)`.
_REGEX_MODELO_GEMINI = re.compile(r"^[a-z0-9][a-z0-9.\-]*$")


def normalizar_modelo_google(modelo: str) -> str:
    """Converte um nome de modelo do Google no id técnico do catálogo.

    `gemini 2.5 Flash Lite (atual)` → `gemini-2.5-flash-lite`.

    Passos: remove o prefixo `models/`, deita fora o que estiver entre
    parênteses (sufixo de exibição da UI), normaliza espaços/underscores para
    hífen, baixa a caixa e descarta caracteres que não existem num id. Se o
    resultado não tiver forma de id válido, devolve `GEMINI_MODELO_SEGURO` —
    nunca um nome vazio ou com espaço, que é o que provoca o HTTP 400.
    """
    nome = str(modelo or "").strip()
    nome = re.sub(r"^models/", "", nome, flags=re.IGNORECASE)
    nome = re.sub(r"\(.*?\)", " ", nome)  # (atual), (preview), ...
    nome = re.sub(r"\s+", "-", nome.strip())
    nome = re.sub(r"[_]+", "-", nome)
    nome = re.sub(r"[^a-zA-Z0-9.\-]", "", nome).lower()
    nome = re.sub(r"-{2,}", "-", nome).strip("-.")
    if not _REGEX_MODELO_GEMINI.match(nome):
        return GEMINI_MODELO_SEGURO
    return nome


def limpar_nome_modelo(modelo: str) -> str:
    """Remove o prefixo de proxy (``nvidia_nim/``) do id do modelo.

    Ids salvos por outra ferramenta (ou colados de documentação do LiteLLM)
    podem chegar como ``nvidia_nim/mistralai/mistral-large-4-1t-a52b``. Como
    o PandaNews faz HTTP direto para a NVIDIA, esse prefixo precisa sair
    antes de montar o payload. A remoção é repetida (prefixo colado duas
    vezes) e insensível a maiúsculas/espaços; um id sem prefixo volta
    intacto — em particular `fornecedor/modelo` não é tocado.
    """
    nome = str(modelo or "").strip()
    while nome:
        for prefixo in PREFIXOS_PROXY:
            if nome[: len(prefixo)].lower() == prefixo:
                nome = nome[len(prefixo) :].lstrip()
                break
        else:
            return nome
    return nome

# Logger filho do uvicorn.error: mensagens vão para o backend.log (e stderr),
# com a disciplina de logs do servidor.
logger = logging.getLogger("uvicorn.error.pandanews")


# --------------------------------------------------------------- endpoints

def _normalizar_base_url(base_url: str) -> str:
    """Mantém apenas esquema/host/path da Base URL (como o Thunderbolt).

    Aceita tanto ``https://host/v1`` quanto ``https://host/v1/models`` ou
    ``https://host/v1/chat/completions`` — o sufixo é descartado/refeito,
    evitando o ``/chat/completions`` duplicado que provocaria 404.
    """
    raw = str(base_url or "").strip()
    if not raw:
        return ""
    try:
        parsed = urlsplit(raw)
    except ValueError:
        return raw.rstrip("/")
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return raw.rstrip("/")
    path = parsed.path.rstrip("/")
    for sufixo in ("/chat/completions", "/models"):
        if path.endswith(sufixo):
            path = path[: -len(sufixo)]
            break
    return urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))


def chat_completions_endpoint(base_url: str) -> str:
    """Endpoint de Chat Completions — igual ao do Thunderbolt."""
    base = _normalizar_base_url(base_url)
    return f"{base}/chat/completions" if base else ""


def _headers(api_key: str) -> dict:
    """Cabeçalhos OpenAI-compatible do Thunderbolt (Accept incluído)."""
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    return headers


# ------------------------------------------------------------- acesso a config

def get_config(db, chave: str, padrao: str = "", user_id: str = "") -> str:
    """Lê uma configuração do utilizador (`user_id` = e-mail do dono).

    Multi-tenancy: sem `user_id` a leitura cai no balde legado (string vazia),
    que é onde ficam as settings anteriores à migração — usado apenas por
    caminhos internos (testes, migração). Todo endpoint protegido passa o
    e-mail do token.
    """
    from backend.core.database import Configuracao

    row = db.get(Configuracao, (user_id or "", chave))
    return row.valor if row is not None and row.valor else padrao


def _modelo_limpo(provider: str, valor: str) -> str:
    """Id do modelo pronto para o payload HTTP, por provedor.

    NVIDIA: sai o prefixo de proxy (`nvidia_nim/`). Google: HOTFIX 0.6.07 —
    além do prefixo, o nome tem de ser o **id técnico** do catálogo. A UI
    antiga deixava gravar textos de exibição (`gemini 2.5 Flash Lite (atual)`),
    e a API devolvia `HTTP 400 (unexpected model name format)`.
    """
    limpo = limpar_nome_modelo(valor)
    if provider == "google":
        return normalizar_modelo_google(limpo)
    return limpo


def provider_config(db, provider: str, user_id: str = "") -> dict:
    return {
        "api_key": get_config(db, f"{provider}_api_key", user_id=user_id),
        "base_url": get_config(db, f"{provider}_base_url", DEFAULT_LLM_BASE_URLS[provider], user_id),
        # O id sai do banco já limpo: nada de `nvidia_nim/` no payload HTTP.
        "model": _modelo_limpo(
            provider,
            get_config(db, f"{provider}_model", DEFAULT_LLM_MODELS[provider], user_id),
        ),
    }


async def _resolver(valor):
    """Aguarda se for awaitable; devolve o valor caso contrário.

    HOTFIX 0.6.06: ``gerar_texto`` passou a ser async por causa do retry do
    Gemini, mas os testes (e qualquer integração antiga) injectam dublês
    **síncronos** de ``chamar_provedor``. Sem esta ponte, um dublê sincrono
    devolvia um tuple e o ``await`` estourava com "object tuple can't be used
    in 'await' expression".
    """
    if inspect.isawaitable(valor):
        return await valor
    return valor


# ---------------------------------------------------------- chamada ao provedor

async def chamar_provedor(db, provider: str, prompt: str, max_tokens: int, user_id: str = "") -> tuple[str, str]:
    """Uma chamada de chat completion no provedor. Levanta em caso de erro.

    Cópia da estrutura do Thunderbolt: POST HTTP direto no endpoint
    ``{base_url}/chat/completions`` com Bearer token. Qualquer resposta >= 400
    levanta ``httpx.HTTPStatusError`` — capturada pelo fallback em
    ``gerar_texto``.
    """
    cfg = provider_config(db, provider, user_id)
    if not cfg["api_key"]:
        raise RuntimeError(f"{NOMES_PROVEDORES.get(provider, provider)}: API key não configurada.")
    if not cfg["model"]:
        raise RuntimeError(f"{NOMES_PROVEDORES.get(provider, provider)}: nenhum modelo configurado.")

    endpoint = chat_completions_endpoint(cfg["base_url"])
    if not endpoint:
        raise RuntimeError(f"{NOMES_PROVEDORES.get(provider, provider)}: Base URL inválida ({cfg['base_url']!r}).")

    # HOTFIX 0.5.03: `nvidia_nim/` é convenção do LiteLLM, não da API da
    # NVIDIA. O prefixo sai aqui — antes do POST — para o `model` do JSON
    # ser exatamente o id do catálogo (`mistralai/...`).
    # HOTFIX 0.6.07: para o Google o id tem de ser o técnico do catálogo —
    # `_modelo_limpo` converte `gemini 2.5 Flash Lite (atual)` em
    # `gemini-2.5-flash-lite` e cai no fallback seguro se não tiver forma de id.
    modelo = _modelo_limpo(provider, cfg["model"])
    payload = {
        "model": modelo,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.7,
        "max_tokens": max_tokens,
    }
    # HOTFIX 0.6.06: o endpoint OpenAI-compatível do Gemini activa o "thinking"
    # (raciocínio) por omissão e isso estoura o tempo de leitura. Forçar
    # `reasoning_effort: none` devolve a resposta imediata.
    if provider == "google":
        payload["reasoning_effort"] = "none"

    # HOTFIX 0.6.06: retry com backoff exponencial para o Gemini. A API do
    # Google responde 503/429 em picos de demanda ("high demand") e othinking
    # já foi desligado no payload; sem retry, a primeira resposta 503 virava
    # falha de geração. Até MAX_TENTATIVAS provedor-specificas, esperando
    # 1s → 2s → 4s (asyncio.sleep, async por natureza).
    if provider == "google":
        return await _chamar_com_retry(cfg, endpoint, modelo, payload, max_tokens)

    # HOTFIX 0.6.01: cliente com timeout de 300s e trust_env=False — o backend
    # destacado herda o ambiente do launcher e um proxy do sistema pendurava a
    # requisição (ReadTimeout).
    with cliente_http() as client:
        resposta = client.post(endpoint, headers=_headers(cfg["api_key"]), json=payload)
        resposta.raise_for_status()
        dados = resposta.json()

    return _texto_da_resposta(dados, cfg, modelo, provider)


async def _chamar_com_retry(
        cfg: dict,
        endpoint: str,
        modelo: str,
        payload: dict,
        max_tokens: int,
    ) -> tuple[str, str]:
    """Chamada ao Gemini com até MAX_TENTATIVAS tentativas (429/503).

    Backoff exponencial — 1s, 2s, 4s (``ESPERA_BASE * 2 ** tentativa``). Cada
    tentativa é registada, para que o log mostre o esforço antes de desistir.
    Esgotadas as tentativas, levanta ``RuntimeError`` com a mensagem própria
    (o fallback do ``gerar_texto`` trata o resto).
    """
    nome = NOMES_PROVEDORES.get("google", "google")
    with cliente_http() as client:
        for tentativa in range(MAX_TENTATIVAS_GEMINI):
            try:
                resposta = client.post(
                    endpoint, headers=_headers(cfg["api_key"]), json=payload
                )
            except httpx.HTTPError as exc:  # rede/timeout: não é 503, segue o fallback
                raise RuntimeError(f"{nome}: erro de rede ({exc})") from exc

            if resposta.status_code in STATUS_RETRY_GEMINI:
                if tentativa + 1 < MAX_TENTATIVAS_GEMINI:
                    espera = ESPERA_BASE_SEGUNDOS * (2 ** tentativa)
                    logger.warning(
                        "%s devolveu HTTP %s (%s) — tentativa %d de %d, nova tentativa em %ds...",
                        nome,
                        resposta.status_code,
                        resposta.text[:160],
                        tentativa + 1,
                        MAX_TENTATIVAS_GEMINI,
                        espera,
                    )
                    await asyncio.sleep(espera)
                    continue
                logger.error(
                    "%s devolveu HTTP %s em todas as %d tentativas (%s).",
                    nome,
                    resposta.status_code,
                    MAX_TENTATIVAS_GEMINI,
                    resposta.text[:160],
                )
                raise RuntimeError(MENSAGEM_GEMINI_INDISPONIVEL)

            if resposta.status_code >= 400:
                resposta.raise_for_status()
            dados = resposta.json()
            return _texto_da_resposta(dados, cfg, modelo, "google")

    raise RuntimeError(MENSAGEM_GEMINI_INDISPONIVEL)


def _texto_da_resposta(dados: dict, cfg: dict, modelo: str, provider: str) -> tuple[str, str]:
    """Extrai o conteúdo da resposta OpenAI-compatível (ou levanta)."""
    texto = ""
    escolhas = dados.get("choices") or []
    if escolhas:
        texto = (escolhas[0].get("message") or {}).get("content") or ""
    if not texto:
        raise RuntimeError(f"{NOMES_PROVEDORES.get(provider, provider)}: resposta sem conteúdo.")
    return texto, modelo or str(dados.get("model") or cfg["model"])


# Status que a API do Google devolve em pico de demanda e que fazem sentido
# repetir: 503 (Service Unavailable) e 429 (demasiados pedidos).
STATUS_RETRY_GEMINI = frozenset({429, 503})

# Fora do try/except do fallback: a mensagem que o utilizador vê quando as
# tentativas do Gemini se esgotam (hotfix 0.6.06).
MENSAGEM_GEMINI_INDISPONIVEL = (
    "O Google Gemini está com alta demanda no momento. Tente novamente mais tarde "
    "ou escolha outro modelo."
)

# Retry do Gemini (hotfix 0.6.06): 3 tentativas, backoff exponencial 1s, 2s, 4s.
MAX_TENTATIVAS_GEMINI = 3
ESPERA_BASE_SEGUNDOS = 1


async def gerar_texto(db, prompt: str, max_tokens: int = 1024, user_id: str = "") -> tuple[str, str]:
    """Gera texto com fallback ordenado. Retorna (texto, provedor_que_respondeu).

    Fallback implacável: capture ``Exception`` — não importa se é HTTP 404/410
    (modelo descontinuado), 500, timeout ou queda de rede. O incidente é
    registrado e o próximo provedor é acionado na mesma iteração.
    """
    ordem = [p.strip() for p in get_config(db, "llm_fallback_ordem", "nvidia,google", user_id).split(",") if p.strip()]
    disponiveis = [p for p in ordem if p in PROVEDORES and provider_config(db, p, user_id)["api_key"]]
    if not disponiveis:
        raise RuntimeError("Nenhum provedor de LLM configurado. Adicione uma API key em Configurações.")

    ultimo_erro: Exception | None = None
    for indice, provider in enumerate(disponiveis):
        nome = NOMES_PROVEDORES.get(provider, provider)
        proximo = disponiveis[indice + 1] if indice + 1 < len(disponiveis) else None
        nome_proximo = NOMES_PROVEDORES.get(proximo, proximo) if proximo else "nenhum provedor"

        try:
            texto, modelo = await _resolver(chamar_provedor(db, provider, prompt, max_tokens, user_id))
            logger.info("LLM: %s respondeu (modelo %s)", nome, modelo)
            # Banco/UI rotulam o provedor do Gemini como "gemini" (id de exibição,
            # não o id interno "google") — mantido desde a 0.4.05.
            return texto, "gemini" if provider == "google" else provider

        except Exception as exc:  # noqa: BLE001 — fallback implacável: TUDO troca de provedor
            ultimo_erro = exc
            eh_timeout = isinstance(exc, (httpx.TimeoutException, TimeoutError))
            if proximo:
                if eh_timeout:
                    # HOTFIX 0.6.01: timeout tem mensagem própria — era o
                    # sintoma mais confundido com falha de credencial.
                    logger.warning("Timeout na %s (%s). Acionando %s...", nome, exc, nome_proximo)
                else:
                    logger.warning("Erro na %s (%s). Acionando %s...", nome, exc, nome_proximo)
            else:
                logger.warning("Erro na %s (%s). Sem provedor restante no fallback.", nome, exc)

    raise RuntimeError(
        f"Todos os provedores de LLM falharam ({', '.join(disponiveis)}). Último erro: {ultimo_erro}"
    )


# ------------------------------------------------------------ teste de conexão

def test_provider(db, provider: str, user_id: str = "") -> dict:
    """Teste REAL de conexão: uma chamada de inferência com 1 token.

    Igual ao ``validate_openai_compatible_api_key`` do Thunderbolt — não lista
    modelos, executa um POST mínimo em ``/chat/completions``. A string de erro
    do provedor volta no JSON para o frontend exibir na tela.

    404/410 → ``degraded``: a chave pode ser válida, mas o modelo saiu do
    catálogo — o pipeline segue pelo fallback sem travar a tela.
    """
    if provider not in PROVEDORES:
        return {"ok": False, "detail": f"Provedor desconhecido: {provider}"}
    cfg = provider_config(db, provider, user_id)
    if not cfg["api_key"]:
        return {"ok": False, "detail": "API key não configurada — adicione em Configurações."}
    if not cfg["model"]:
        return {"ok": False, "detail": "Nenhum modelo configurado — selecione um antes de testar."}

    endpoint = chat_completions_endpoint(cfg["base_url"])
    if not endpoint:
        return {"ok": False, "detail": f"Base URL inválida: {cfg['base_url']!r}"}

    # Mesma sanitização da chamada real: o teste tem de provar o mesmo
    # `model` que a geração de notícias envia.
    modelo = limpar_nome_modelo(cfg["model"])
    payload = {
        "model": modelo,
        "messages": [{"role": "user", "content": "Responda apenas OK."}],
        "max_tokens": 1,
        "temperature": 0,
    }

    try:
        with cliente_http() as client:
            resp = client.post(endpoint, headers=_headers(cfg["api_key"]), json=payload)
    except httpx.HTTPError as exc:
        # ReadTimeout/ConnectTimeout caem aqui e voltam em texto legível para a
        # tela: o utilizador precisa de distinguir "a chave não funciona" de
        # "a NVIDIA demorou demais" (hotfix 0.6.01).
        if isinstance(exc, httpx.TimeoutException):
            return {
                "ok": False,
                "detail": (
                    f"Tempo esgotado ao contactar {endpoint} "
                    f"(leitura {TIMEOUT_LEITURA_SEGUNDOS:.0f}s / conexão {TIMEOUT_CONEXAO_SEGUNDOS:.0f}s): {exc}. "
                    "A NVIDIA pode estar lenta — tente novamente ou escolha outro modelo. "
                    "A geração de notícias segue pelo fallback (Gemini)."
                ),
            }
        return {"ok": False, "detail": f"Não foi possível testar {endpoint}: {exc}"}

    elapsed_ms = int(resp.elapsed.total_seconds() * 1000)

    if resp.status_code in (401, 403):
        return {
            "ok": False,
            "status": resp.status_code,
            "detail": f"O endpoint recusou a API key (HTTP {resp.status_code}). Verifique a chave em Configurações.",
        }
    if resp.status_code in (404, 410):
        return {
            "ok": False,
            "degraded": True,
            "status": resp.status_code,
            "detail": (
                f"Modelo '{modelo}' indisponível na NVIDIA (HTTP {resp.status_code}): "
                f"{resp.text[:200]} — use o botão ↻ para escolher um modelo do catálogo. "
                "As notícias seguem sendo geradas pelo Gemini (fallback)."
                if provider == "nvidia"
                else (
                    f"Modelo '{modelo}' indisponível no Gemini (HTTP {resp.status_code}): "
                    f"{resp.text[:200]} — as notícias seguem sendo geradas pela NVIDIA (primário)."
                )
            ),
        }
    if resp.status_code >= 400:
        return {
            "ok": False,
            "status": resp.status_code,
            "detail": f"O endpoint de teste devolveu HTTP {resp.status_code}: {resp.text[:400]}",
        }

    return {
        "ok": True,
        "status": 200,
        "latency_ms": elapsed_ms,
        "model": modelo,
        "base_url": cfg["base_url"],
        "endpoint": endpoint,
    }
