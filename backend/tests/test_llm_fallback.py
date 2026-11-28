"""Teste funcional do fallback implacável do router de LLM.

Roda sem pytest e sem servidor: `python backend/tests/test_llm_fallback.py`.

Cobre exatamente o que a correção promete:
  1. NVIDIA devolve HTTP 410 (modelo em fim de vida) -> o Gemini assume,
     sem exceção vazando para o pipeline.
  2. A mensagem de log é a pedida: "Erro na NVIDIA (...). Acionando Google
     Gemini..."
  3. Todos os provedores falhando -> RuntimeError clara (não silenciosa).
  4. `test_provider` devolve a string de erro do provedor ( HTTP 410/404 ),
     marcando `degraded`, para o frontend exibir.
  5. HOTFIX 0.5.03 — o prefixo de proxy `nvidia_nim/` (convenção LiteLLM)
     nunca chega ao POST /v1/chat/completions: o JSON enviado à NVIDIA
     carrega só `mistralai/mistral-large-4-1t-a52b`.
"""
from __future__ import annotations

import asyncio
import json
import logging
import sys
import types
from datetime import timedelta as _timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

# O teste não precisa de banco: `llm_router.get_config` importa
# `backend.core.database` de forma preguiçosa (dentro da função), o que
# exigiria SQLAlchemy só para rodar os assertions. Um stub do módulo mantém
# o teste autônomo — sem servidor, sem pytest, sem dependências extras.
import types  # noqa: E402

if "backend.core.database" not in sys.modules:
    _stub = types.ModuleType("backend.core.database")

    class _ConfiguracaoStub:
        """Stub do modelo ORM: o FakeDB abaixo responde ao `.get()` sem tocar no ORM.

        Multi-tenant: chave composta ``(user_id, chave)``.
        """

        def __init__(self, user_id: str = "", chave: str = "", valor: str = "") -> None:
            self.user_id = user_id
            self.chave = chave
            self.valor = valor

    class _UsuarioStub:  # multi-tenant: auth.py precisa do modelo no import
        pass

    _stub.Configuracao = _ConfiguracaoStub
    _stub.Usuario = _UsuarioStub
    _stub.SessionLocal = lambda *a, **k: None
    _stub.get_db = lambda: None
    sys.modules["backend.core.database"] = _stub

from backend.core import llm_router  # noqa: E402

import httpx  # noqa: E402 — usado pelos cenários de timeout do hotfix 0.6.01


class _Row:
    def __init__(self, valor: str) -> None:
        self.valor = valor


class FakeDB:
    """Banco mínimo: só o que provider_config()/get_config() precisam.

    Multi-tenant: o modelo `Configuracao` tem chave composta
    ``(user_id, chave)``, por isso `.get()` recebe um tuple.
    """

    def __init__(self, valores: dict[str, str]) -> None:
        self.valores = dict(valores)

    def get(self, _modelo, chave):
        if isinstance(chave, tuple):  # (user_id, chave) — chave composta
            chave = chave[1]
        return _Row(self.valores[chave]) if chave in self.valores else None

    def add(self, row) -> None:  # PUT de configurações grava por aqui
        self.valores[getattr(row, "chave", row.chave)] = row.valor

    def commit(self) -> None:
        pass


def _db_com_chaves() -> FakeDB:
    return FakeDB(
        {
            "nvidia_api_key": "nv-test",
            "nvidia_model": "meta/llama-3.3-70b-instruct",  # EOL de propósito
            "google_api_key": "go-test",
            "google_model": "gemini-3.8-flash",
            "llm_fallback_ordem": "nvidia,google",
        }
    )


falhas: list[str] = []


def check(condicao: bool, mensagem: str) -> None:
    print(f"{'PASS' if condicao else 'FAIL'} — {mensagem}")
    if not condicao:
        falhas.append(mensagem)


# ------------------------------------------------------- 1) fallback no 410

class _Resposta410:
    """Simula httpx.HTTPStatusError do raise_for_status() num 410."""

    status_code = 410


def _chamar_nvidia_410(db, provider, prompt, max_tokens, user_id=""):
    if provider == "nvidia":
        raise RuntimeError("410 Gone: modelo 'meta/llama-3.3-70b-instruct' chegou ao fim da vida")
    return "noticia gerada pelo gemini", "gemini-3.8-flash"


original_chamar = llm_router.chamar_provedor
llm_router.chamar_provedor = _chamar_nvidia_410

registros: list[str] = []


class _Capturador(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        registros.append(record.getMessage())


llm_router.logger.addHandler(_Capturador())
llm_router.logger.setLevel(logging.INFO)

texto, provedor = asyncio.run(llm_router.gerar_texto(_db_com_chaves(), "escreva uma noticia"))

check(provedor == "gemini", "NVIDIA com 410 -> o Gemini assume (provedor devolvido: gemini)")
check("noticia gerada pelo gemini" in texto, "o texto devolvido é o do Gemini, não uma exceção")

mensagem_esperada = "Erro na NVIDIA (410 Gone"
check(
    any(mensagem_esperada in m and "Acionando Google Gemini" in m for m in registros),
    f"log no formato pedido: 'Erro na NVIDIA ({{e}}). Acionando Google Gemini...' — obtido: {registros}",
)

# --------------------------------------------- 2) todos falham -> erro claro

def _chamar_todos_falham(db, provider, prompt, max_tokens, user_id=""):
    raise RuntimeError(f"{provider} fora do ar")


llm_router.chamar_provedor = _chamar_todos_falham
try:
    asyncio.run(llm_router.gerar_texto(_db_com_chaves(), "prompt"))
    check(False, "todos os provedores falhando devolve RuntimeError")
except RuntimeError as exc:
    check(
        "Todos os provedores de LLM falharam" in str(exc),
        "todos os provedores falhando -> RuntimeError clara (sem silêncio)",
    )

llm_router.chamar_provedor = original_chamar

# ------------------------------------------- 3) test_provider devolve o erro

class _FakeResponse:
    def __init__(self, status_code: int, texto: str) -> None:
        self.status_code = status_code
        self.text = texto
        self.elapsed = _timedelta(milliseconds=42)


def _testar_com_resposta(status_code: int, texto: str) -> dict:
    class _ClientFake:
        def __init__(self, *a, **k) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def post(self, *a, **k):
            return _FakeResponse(status_code, texto)

    llm_router.httpx.Client = _ClientFake
    return llm_router.test_provider(_db_com_chaves(), "nvidia")


resultado_410 = _testar_com_resposta(
    410, '{"detail":"The model has reached its end of life"}'
)
check(resultado_410["ok"] is False, "test_provider: HTTP 410 -> ok=False")
check(resultado_410.get("degraded") is True, "test_provider: HTTP 410 -> degraded=True (fallback avisa)")
check(
    "fim de vida" in resultado_410["detail"] or "410" in resultado_410["detail"],
    "test_provider: a string de erro do provedor volta no JSON para a tela",
)

resultado_401 = _testar_com_resposta(401, "unauthorized")
check(
    "recusou a API key" in resultado_401["detail"],
    "test_provider: HTTP 401 -> mensagem de credencial explícita",
)

resultado_500 = _testar_com_resposta(500, "internal error")
check(
    "HTTP 500" in resultado_500["detail"],
    "test_provider: HTTP 500 -> código e corpo devolvidos ao frontend",
)

# ------------------------------------ 3b) E2E pelo caminho HTTP real (Chamar)

# Diferente dos cenários acima (que trocam `chamar_provedor` por um dublê),
# aqui só o `httpx.Client` é substituído: `chamar_provedor`, a construção da
# URL, os headers e o `raise_for_status` rodam de verdade. A NVIDIA devolve
# 410 e o Gemini devolve 200 — a notícia tem de nascer do Gemini.
llm_router.chamar_provedor = original_chamar


class _RespostaHttp:
    def __init__(self, status_code: int, corpo: dict) -> None:
        self.status_code = status_code
        self._corpo = corpo
        self.text = json.dumps(corpo)
        self.elapsed = _timedelta(milliseconds=1)

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}: {self.text}")

    def json(self) -> dict:
        return self._corpo


def _post_e2e(self, endpoint, headers=None, json=None):
    # distingue pelo modelo pedido: nvidia (410) vs google/gemini (200)
    modelo = (json or {}).get("model", "")
    if "gemini" in modelo:
        return _RespostaHttp(
            200,
            {"choices": [{"message": {"content": '{"titulo":"T","resumo":"R","corpo":"C"}'}}], "model": modelo},
        )
    return _RespostaHttp(410, {"detail": "The model has reached its end of life"})


class _ClientE2E:
    def __init__(self, *a, **k) -> None:
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def post(self, endpoint, headers=None, json=None):
        return _post_e2e(self, endpoint, headers, json)


llm_router.httpx.Client = _ClientE2E

registros.clear()

texto_e2e, provedor_e2e = asyncio.run(llm_router.gerar_texto(_db_com_chaves(), "escreva uma noticia"))

check(provedor_e2e == "gemini", "E2E HTTP: NVIDIA 410 -> Gemini assume (provedor: gemini)")
check("titulo" in texto_e2e, "E2E HTTP: o conteúdo devolvido é o do Gemini (JSON utilizável)")
check(
    any("Erro na NVIDIA (" in m and "Acionando Google Gemini" in m for m in registros),
    "E2E HTTP: log 'Erro na NVIDIA (...). Acionando Google Gemini...' emitido",
)

# ------------------------------------------- 4) endpoint replicado do Thunderbolt

check(
    llm_router.chat_completions_endpoint("https://integrate.api.nvidia.com/v1")
    == "https://integrate.api.nvidia.com/v1/chat/completions",
    "endpoint: base '/v1' -> '/v1/chat/completions' (igual ao Thunderbolt)",
)
check(
    llm_router.chat_completions_endpoint("https://integrate.api.nvidia.com/v1/models")
    == "https://integrate.api.nvidia.com/v1/chat/completions",
    "endpoint: base com '/models' não duplica o sufixo (evita 404)",
)
check(
    llm_router.chat_completions_endpoint("https://integrate.api.nvidia.com/v1/chat/completions")
    == "https://integrate.api.nvidia.com/v1/chat/completions",
    "endpoint: base já com '/chat/completions' não duplica (evita 404)",
)
headers = llm_router._headers("chave-abc")
check(
    headers.get("Authorization") == "Bearer chave-abc"
    and headers.get("Content-Type") == "application/json"
    and headers.get("Accept") == "application/json",
    "headers OpenAI-compatible: Bearer + Content-Type + Accept (como o Thunderbolt)",
)

# ------------------------------- 5) HOTFIX 0.5.03 — prefixo nvidia_nim/ fora

# O id `nvidia_nim/mistralai/mistral-large-4-1t-a52b` é convenção do LiteLLM.
# A API da NVIDIA só aceita `mistralai/mistral-large-4-1t-a52b` — o payload do
# POST /v1/chat/completions tem de sair limpo.
check(
    llm_router.limpar_nome_modelo("nvidia_nim/mistralai/mistral-large-4-1t-a52b")
    == "mistralai/mistral-large-4-1t-a52b",
    "limpar_nome_modelo: 'nvidia_nim/' é removido do id",
)
check(
    llm_router.limpar_nome_modelo("mistralai/mistral-large-4-1t-a52b")
    == "mistralai/mistral-large-4-1t-a52b",
    "limpar_nome_modelo: id sem prefixo (barra de fornecedor inclusa) fica intacto",
)
check(
    llm_router.limpar_nome_modelo(" NVIDIA_NIM/nvidia_nim/meta/llama-3.3-70b-instruct ")
    == "meta/llama-3.3-70b-instruct",
    "limpar_nome_modelo: maiúsculas, espaços e prefixo duplicado também saem",
)
check(
    llm_router.limpar_nome_modelo("") == "" and llm_router.limpar_nome_modelo(None) == "",
    "limpar_nome_modelo: vazio/None não explodem",
)

db_prefixada = FakeDB(
    {
        "nvidia_api_key": "nv-test",
        # valor como viria de outra ferramenta (LiteLLM) ou de dump de config
        "nvidia_model": "nvidia_nim/mistralai/mistral-large-4-1t-a52b",
    }
)

check(
    llm_router.provider_config(db_prefixada, "nvidia")["model"] == "mistralai/mistral-large-4-1t-a52b",
    "provider_config: o modelo sai do banco já limpo (sem nvidia_nim/)",
)

# 5b) o payload REAL do POST /v1/chat/completions — capturado no fio.
payloads_enviados: list[dict] = []


class _ClientCapturador:
    """Guarda o JSON de cada post e devolve 200 com conteúdo utilizável."""

    def __init__(self, *a, **k) -> None:
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def post(self, endpoint, headers=None, json=None):
        payloads_enviados.append(json)
        modelo = (json or {}).get("model", "")
        return _RespostaHttp(
            200,
            {"choices": [{"message": {"content": '{"titulo":"T","resumo":"R","corpo":"C"}'}}], "model": modelo},
        )


llm_router.httpx.Client = _ClientCapturador

texto_hotfix, modelo_hotfix = asyncio.run(llm_router.chamar_provedor(db_prefixada, "nvidia", "escreva uma noticia", 64))

payload_hotfix = payloads_enviados[-1]
check(
    payload_hotfix.get("model") == "mistralai/mistral-large-4-1t-a52b",
    f"chamar_provedor: payload['model'] limpo — obtido: {payload_hotfix.get('model')!r}",
)
check(
    "nvidia_nim" not in str(payload_hotfix.get("model", "")),
    "chamar_provedor: nenhum resto de 'nvidia_nim' no model do JSON enviado",
)
check(
    payload_hotfix.get("messages") == [{"role": "user", "content": "escreva uma noticia"}]
    and payload_hotfix.get("max_tokens") == 64,
    "chamar_provedor: o resto do payload (messages/max_tokens) intacto",
)
check(
    modelo_hotfix == "mistralai/mistral-large-4-1t-a52b",
    "chamar_provedor: o modelo devolvido ao caller também é o id limpo",
)
check("titulo" in texto_hotfix, "chamar_provedor: a chamada com prefixo chega ao 200 normalmente")

# 5c) o teste de conexão prova o MESMO model que a geração envia
resultado_hotfix = llm_router.test_provider(db_prefixada, "nvidia")
check(
    resultado_hotfix.get("ok") is True,
    f"test_provider: OK com o modelo antes prefixado — detail: {resultado_hotfix.get('detail')}",
)
check(
    payloads_enviados[-1].get("model") == "mistralai/mistral-large-4-1t-a52b",
    "test_provider: o POST de teste também vai com o id limpo",
)
check(
    resultado_hotfix.get("model") == "mistralai/mistral-large-4-1t-a52b",
    "test_provider: 'model' do JSON de resposta é o id limpo",
)

# 5d) descoberta de modelos + PUT: a UI só vê e só salva o id limpo
try:
    import sqlalchemy.orm  # noqa: F401
except ModuleNotFoundError:  # CI instala só httpx — stub mantém o teste autônomo
    _stub_sa = types.ModuleType("sqlalchemy")
    _stub_orm = types.ModuleType("sqlalchemy.orm")

    # auth.py (multi-tenant) importa bcrypt/jwt só para os tipos; o teste de
    # LLM nunca executa hash nem assinatura.
    for _nome in ("bcrypt", "jwt"):
        if _nome not in sys.modules:
            _stub_extra = types.ModuleType(_nome)
            if _nome == "bcrypt":
                _stub_extra.hashpw = lambda *a, **k: b""
                _stub_extra.gensalt = lambda *a, **k: b""
                _stub_extra.checkpw = lambda *a, **k: False
            else:
                _stub_extra.encode = lambda *a, **k: b""
                _stub_extra.decode = lambda *a, **k: {}
            sys.modules[_nome] = _stub_extra

    class _SessionStub:  # só existe por causa da anotação de tipo da rota
        pass

    _stub_orm.Session = _SessionStub
    _stub_sa.orm = _stub_orm

    def _select_stub(*a, **k):  # auth.py importa `select`; o teste nunca executa a query
        raise RuntimeError("select() só existe com sqlalchemy instalado")

    _stub_sa.select = _select_stub
    sys.modules["sqlalchemy"] = _stub_sa
    sys.modules["sqlalchemy.orm"] = _stub_orm

if not hasattr(sys.modules["backend.core.database"], "get_db"):
    sys.modules["backend.core.database"].get_db = lambda: None

from backend.app.routers import configuracoes  # noqa: E402
from backend.app.schemas import ConfiguracoesPatch  # noqa: E402

# A NVIDIA (ou um proxy à frente dela) devolve um id já com o prefixo.
_resposta_get_original = llm_router.httpx.get
llm_router.httpx.get = lambda url, **kw: _RespostaHttp(
    200,
    {
        "data": [
            {"id": "nvidia_nim/mistralai/mistral-large-4-1t-a52b"},
            {"id": "mistralai/mistral-large-2-instruct"},
        ]
    },
)
class _UtilizadorFalso:  # multi-tenant: endpoints protegidos exigem o dono
    email = "teste@exemplo.com"


try:
    catalogo = configuracoes.listar_modelos_nvidia(db_prefixada, _UtilizadorFalso())
finally:
    llm_router.httpx.get = _resposta_get_original

check(
    catalogo.get("models")
    == ["mistralai/mistral-large-2-instruct", "mistralai/mistral-large-4-1t-a52b"],
    f"descoberta: lista devolvida à UI sem 'nvidia_nim/' — obtido: {catalogo.get('models')}",
)
check(
    catalogo.get("modelo_atual") == "mistralai/mistral-large-4-1t-a52b"
    and catalogo.get("modelo_atual_disponivel") is True,
    "descoberta: modelo salvo com prefixo é reconhecido no catálogo (id limpo dos dois lados)",
)

db_put = FakeDB({})
configuracoes.salvar_configuracoes(
    ConfiguracoesPatch(nvidia_model="nvidia_nim/mistralai/mistral-large-4-1t-a52b"),
    db_put,
    _UtilizadorFalso(),
)
check(
    db_put.valores.get("nvidia_model") == "mistralai/mistral-large-4-1t-a52b",
    f"PUT: grava só o id limpo no banco — obtido: {db_put.valores.get('nvidia_model')!r}",
)
check(
    configuracoes.obter_configuracoes(db_put, _UtilizadorFalso())["nvidia_model"]
    == "mistralai/mistral-large-4-1t-a52b",
    "GET: a UI recebe o id limpo mesmo com valor prefixado no banco",
)

# --------------------------- 6) HOTFIX 0.6.01 — timeout generoso + trust_env

check(
    llm_router.TRUST_ENV is False,
    "hotfix 0.6.01: TRUST_ENV é False — o cliente ignora HTTP_PROXY/HTTPS_PROXY do sistema",
)
check(
    llm_router.TIMEOUT_LEITURA_SEGUNDOS == 300.0 and llm_router.TIMEOUT_CONEXAO_SEGUNDOS == 30.0,
    "hotfix 0.6.01: leitura de 300s e conexão de 30s (a NVIDIA demora em modelos grandes)",
)

# O cliente REAL tem de nascer com esses valores — capturados no fio.
kwargs_cliente: list[dict] = []


class _ClientQueCapturaKwargs:
    def __init__(self, *a, **k) -> None:
        kwargs_cliente.append(k)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def post(self, endpoint, headers=None, json=None):
        return _RespostaHttp(
            200,
            {"choices": [{"message": {"content": "ok"}}], "model": (json or {}).get("model", "")},
        )


llm_router.httpx.Client = _ClientQueCapturaKwargs
asyncio.run(llm_router.chamar_provedor(_db_com_chaves(), "nvidia", "escreva", 64))

check(
    len(kwargs_cliente) > 0 and kwargs_cliente[-1].get("trust_env") is False,
    "hotfix 0.6.01: httpx.Client nasce com trust_env=False na chamada de geração",
)
timeout_usado = kwargs_cliente[-1].get("timeout") if kwargs_cliente else None
check(
    getattr(timeout_usado, "read", None) == 300.0 and getattr(timeout_usado, "connect", None) == 30.0,
    f"hotfix 0.6.01: httpx.Client nasce com timeout(300.0, connect=30.0) — obtido: {timeout_usado!r}",
)

# 6b) Timeout na NVIDIA -> Gemini assume, com a mensagem própria no log
class _ClientTimeout:
    """Timeout só na NVIDIA; o Gemini responde normalmente."""

    def __init__(self, *a, **k) -> None:
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def post(self, endpoint, headers=None, json=None):
        if "gemini" in (json or {}).get("model", ""):
            return _RespostaHttp(
                200,
                {"choices": [{"message": {"content": "noticia do gemini"}}], "model": (json or {}).get("model", "")},
            )
        raise httpx.ReadTimeout("timed out", request=None)


llm_router.httpx.Client = _ClientTimeout
registros.clear()
texto_timeout, provedor_timeout = asyncio.run(llm_router.gerar_texto(_db_com_chaves(), "escreva uma noticia"))
check(provedor_timeout == "gemini", "timeout na NVIDIA -> o Gemini assume a geração")
check(
    any("Timeout na NVIDIA (" in m and "Acionando Google Gemini" in m for m in registros),
    f"timeout na NVIDIA -> log 'Timeout na NVIDIA (...). Acionando Google Gemini...' — obtido: {registros}",
)

# 6c) o botão "Testar conexão" devolve uma mensagem que distingue timeout de credencial
resultado_timeout = llm_router.test_provider(_db_com_chaves(), "nvidia")
check(
    resultado_timeout.get("ok") is False and "Tempo esgotado" in resultado_timeout.get("detail", ""),
    "test_provider: timeout devolve 'Tempo esgotado...' em texto legível para a tela",
)
check(
    "fallback" in resultado_timeout.get("detail", ""),
    "test_provider: a mensagem de timeout explica que a geração segue pelo Gemini",
)

llm_router.httpx.Client = _ClientQueCapturaKwargs


# --------------------- 7) HOTFIX 0.6.06 — Gemini: listagem dinâmica + retry

# 7a) GET /configuracoes/llm/gemini/models filtra embedding e limpa "models/"
class _ClientGetFake:
    """Intercepta o GET ao catálogo do Google e regista o que foi pedido."""

    def __init__(self, *a, **k) -> None:
        self.kwargs = k

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get(self, url, **kw):
        pedidos_gemini.append({"url": url, "params": kw.get("params"), "kwargs": self.kwargs})
        return _RespostaHttp(
            200,
            {
                "data": [
                    {"id": "models/gemini-2.0-flash", "supportedGenerationMethods": ["generateContent"]},
                    {"id": "models/gemini-1.5-flash", "supportedGenerationMethods": ["generateContent"]},
                    {"id": "models/text-embedding-004", "supportedGenerationMethods": ["embedContent"]},
                    {"id": "models/embedding-gecko-003", "supportedGenerationMethods": ["embedContent"]},
                ]
            },
        )


pedidos_gemini: list[dict] = []
_db_gemini = FakeDB({"google_api_key": "go-test", "google_model": "gemini-1.5-flash"})
_httpx_client_original = llm_router.httpx.Client
llm_router.httpx.Client = _ClientGetFake
try:
    catalogo_gemini = configuracoes.listar_modelos_gemini(_db_gemini, _UtilizadorFalso())
finally:
    llm_router.httpx.Client = _httpx_client_original

check(
    catalogo_gemini.get("models") == ["gemini-1.5-flash", "gemini-2.0-flash"],
    f"gemini/models: embedding filtrado, prefixo 'models/' removido e lista ordenada — obtido: {catalogo_gemini.get('models')}",
)
check(
    pedidos_gemini and pedidos_gemini[0]["params"] == {"key": "go-test"},
    f"gemini/models: a chave vai em ?key= (esquema da Google) — obtido: {pedidos_gemini[:1]}",
)
check(
    pedidos_gemini and pedidos_gemini[0]["kwargs"].get("trust_env") is False,
    "gemini/models: consulta ao catálogo também nasce com trust_env=False (sem proxy do sistema)",
)

# 7b) payload do Gemini com reasoning_effort: none
payloads_gemini: list[dict] = []


class _ClientPayloadGemini:
    def __init__(self, *a, **k) -> None:
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def post(self, endpoint, headers=None, json=None):
        payloads_gemini.append(json)
        return _RespostaHttp(
            200,
            {"choices": [{"message": {"content": "ok"}}], "model": (json or {}).get("model", "")},
        )


llm_router.httpx.Client = _ClientPayloadGemini
asyncio.run(llm_router.chamar_provedor(_db_gemini, "google", "escreva", 64))
check(
    payloads_gemini and payloads_gemini[-1].get("reasoning_effort") == "none",
    f"gemini: payload leva reasoning_effort='none' (thinking desligado) — obtido: {payloads_gemini[-1] if payloads_gemini else None}",
)

# 7c) retry com backoff: 503 em todas as tentativas -> 3 chamadas e a mensagem própria
tentativas_gemini: list[int] = []


class _Client503:
    """Sempre 503 — força o esgotamento das MAX_TENTATIVAS_GEMINI tentativas."""

    def __init__(self, *a, **k) -> None:
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def post(self, endpoint, headers=None, json=None):
        tentativas_gemini.append(1)
        return _RespostaHttp(503, {"error": {"message": "high demand"}})


_SLEEP_ORIGINAL = llm_router.asyncio.sleep


async def _sleep_falso(segundos):
    esperas_gemini.append(segundos)


llm_router.httpx.Client = _Client503
esperas_gemini: list[float] = []
llm_router.asyncio.sleep = _sleep_falso  # type: ignore[assignment]
try:
    try:
        asyncio.run(llm_router.chamar_provedor(_db_gemini, "google", "escreva", 64))
        levantou = False
        msg = ""
    except RuntimeError as exc:
        levantou = True
        msg = str(exc)
finally:
    llm_router.asyncio.sleep = _SLEEP_ORIGINAL  # type: ignore[assignment]
    llm_router.httpx.Client = _httpx_client_original

check(levantou, "gemini: 503 esgotado levanta RuntimeError (não silencia)")
check(
    msg == llm_router.MENSAGEM_GEMINI_INDISPONIVEL,
    f"gemini: mensagem exacta pedida — obtido: {msg!r}",
)
check(
    len(tentativas_gemini) == llm_router.MAX_TENTATIVAS_GEMINI,
    f"gemini: {llm_router.MAX_TENTATIVAS_GEMINI} tentativas feitas antes de desistir — obtido: {len(tentativas_gemini)}",
)
check(
    esperas_gemini == [1, 2],
    f"gemini: backoff exponencial 1s, 2s (sem espera após a última) — obtido: {esperas_gemini}",
)

# 7d) 503 na 1ª e 200 na 2ª -> recupera sem esgotar tentativas
estado_503 = {"n": 0}


class _Client503Depois200:
    def __init__(self, *a, **k) -> None:
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def post(self, endpoint, headers=None, json=None):
        estado_503["n"] += 1
        if estado_503["n"] == 1:
            return _RespostaHttp(503, {"error": {"message": "high demand"}})
        return _RespostaHttp(
            200, {"choices": [{"message": {"content": "noticia do gemini"}}], "model": "gemini-1.5-flash"}
        )


llm_router.httpx.Client = _Client503Depois200
esperas_gemini = []
llm_router.asyncio.sleep = _sleep_falso  # type: ignore[assignment]
try:
    texto_retry, modelo_retry = asyncio.run(
        llm_router.chamar_provedor(_db_gemini, "google", "escreva", 64)
    )
finally:
    llm_router.asyncio.sleep = _SLEEP_ORIGINAL  # type: ignore[assignment]
    llm_router.httpx.Client = _httpx_client_original

check(estado_503["n"] == 2, f"gemini: 503 seguido de 200 recupera na 2ª tentativa — obtido: {estado_503['n']}")
check(texto_retry == "noticia do gemini", "gemini: conteúdo devolvido depois do retry")
check(esperas_gemini == [1], f"gemini: só uma espera (1s) entre a falha e a recuperação — obtido: {esperas_gemini}")


# ---------------- 8) HOTFIX 0.6.07 — nome de modelo do Google normalizado

check(
    llm_router.normalizar_modelo_google("gemini 2.5 Flash Lite (atual)")
    == "gemini-2.5-flash-lite",
    "0.6.07: 'gemini 2.5 Flash Lite (atual)' -> 'gemini-2.5-flash-lite' (o HTTP 400 era isto)",
)
check(
    llm_router.normalizar_modelo_google("models/gemini-2.5-flash-lite") == "gemini-2.5-flash-lite",
    "0.6.07: prefixo 'models/' também sai do nome",
)
check(
    llm_router.normalizar_modelo_google("Gemini 2.5 Flash") == "gemini-2.5-flash",
    "0.6.07: maiúsculas e espaços normalizados para o id do catálogo",
)
check(
    llm_router.normalizar_modelo_google("") == llm_router.GEMINI_MODELO_SEGURO
    and llm_router.normalizar_modelo_google("   ") == llm_router.GEMINI_MODELO_SEGURO
    and llm_router.normalizar_modelo_google("???") == llm_router.GEMINI_MODELO_SEGURO,
    f"0.6.07: nome irrecuperável cai no fallback seguro ({llm_router.GEMINI_MODELO_SEGURO})",
)
check(
    llm_router.normalizar_modelo_google("gemini-2.5-flash-lite") == "gemini-2.5-flash-lite",
    "0.6.07: id já limpo passa intacto (idempotente)",
)

# O payload REAL do Gemini tem de levar o id técnico, mesmo com o banco sujo.
payloads_sujos: list[dict] = []


class _ClientPayloadSujo:
    def __init__(self, *a, **k) -> None:
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def post(self, endpoint, headers=None, json=None):
        payloads_sujos.append(json)
        return _RespostaHttp(
            200,
            {"choices": [{"message": {"content": "ok"}}], "model": (json or {}).get("model", "")},
        )


_db_sujo = FakeDB(
    {"google_api_key": "go-test", "google_model": "gemini 2.5 Flash Lite (atual)"}
)
_httpx_client_atual = llm_router.httpx.Client
llm_router.httpx.Client = _ClientPayloadSujo
try:
    asyncio.run(llm_router.chamar_provedor(_db_sujo, "google", "escreva", 64))
finally:
    llm_router.httpx.Client = _httpx_client_atual

check(
    payloads_sujos
    and payloads_sujos[-1].get("model") == "gemini-2.5-flash-lite",
    f"0.6.07: payload['model'] do Gemini é o id técnico — obtido: {payloads_sujos[-1].get('model') if payloads_sujos else None!r}",
)
check(
    payloads_sujos and " " not in str(payloads_sujos[-1].get("model", ""))
    and "(" not in str(payloads_sujos[-1].get("model", "")),
    "0.6.07: nenhum espaço nem parêntese no model enviado (causa do HTTP 400)",
)

# provider_config já entrega o id limpo — o teste de conexão usa o mesmo valor.
check(
    llm_router.provider_config(_db_sujo, "google")["model"] == "gemini-2.5-flash-lite",
    "0.6.07: provider_config devolve o id técnico (teste de conexão incluído)",
)

# A listagem continua a devolver só ids limpos e o modelo sujo não entra nela.
pedidos_gemini_607: list[dict] = []


class _ClientGetSujo:
    def __init__(self, *a, **k) -> None:
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get(self, url, **kw):
        pedidos_gemini_607.append({"url": url, "params": kw.get("params")})
        return _RespostaHttp(
            200,
            {
                "data": [
                    {"id": "models/gemini-2.5-flash-lite", "supportedGenerationMethods": ["generateContent"]},
                    {"id": "models/gemini-1.5-flash", "supportedGenerationMethods": ["generateContent"]},
                ]
            },
        )


llm_router.httpx.Client = _ClientGetSujo
try:
    catalogo_sujo = configuracoes.listar_modelos_gemini(_db_sujo, _UtilizadorFalso())
finally:
    llm_router.httpx.Client = _httpx_client_atual

check(
    catalogo_sujo.get("models") == ["gemini-1.5-flash", "gemini-2.5-flash-lite"],
    f"0.6.07: listagem sem 'models/' e ordenada — obtido: {catalogo_sujo.get('models')}",
)
check(
    catalogo_sujo.get("modelo_atual") == "gemini-2.5-flash-lite"
    and catalogo_sujo.get("modelo_atual_disponivel") is True,
    "0.6.07: modelo guardado como nome sujo é reconhecido no catálogo (id limpo dos dois lados)",
)
check(
    pedidos_gemini_607
    and pedidos_gemini_607[0]["url"] == "https://generativelanguage.googleapis.com/v1beta/models"
    and pedidos_gemini_607[0]["params"] == {"key": "go-test"},
    f"0.6.07: URL e chave em ?key= correctos — obtido: {pedidos_gemini_607[:1]}",
)


# ------------------------------------------------------------- veredicto

print()
if falhas:
    print(f"Fallback do router LLM: {len(falhas)} verificação(ões) falharam.")
    sys.exit(1)
print("Fallback do router LLM: todas as verificações passaram.")
sys.exit(0)
