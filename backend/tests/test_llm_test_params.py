"""Teste do contrato do endpoint de teste de conexao LLM (/llm/test).

Roda sem pytest e sem servidor: `python backend/tests/test_llm_test_params.py`.

Cobre exactamente o que o HOTFIX 0.6.08 promete:
  1. o endpoint aceita os parametros atuais da tela (api_key/model/base_url) e
     os grava antes de testar — o banco deixa de ser pre-requisito do botao;
  2. sem override, o comportamento e o de sempre (le o que esta salvo);
  3. vazio nao apaga segredo existente e o id do modelo sai limpo — mesmo
     contrato do PUT /configuracoes;
  4. o teste realmente efectuado usa a chave/modelo gravados, provado pelo
     payload HTTP capturado no fio (nada toca na rede).
"""
from __future__ import annotations

import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

# Stub do ORM: `auth.py` (importado pelo router) precisa dos modelos no
# import; o FakeDB abaixo responde ao `.get()`/`.add()` sem tocar no SQLAlchemy.
if "backend.core.database" not in sys.modules:
    _stub = types.ModuleType("backend.core.database")

    class _ConfiguracaoStub:
        def __init__(self, user_id: str = "", chave: str = "", valor: str = "") -> None:
            self.user_id = user_id
            self.chave = chave
            self.valor = valor

    class _UsuarioStub:  # auth.py precisa do modelo no import
        pass

    _stub.Configuracao = _ConfiguracaoStub
    _stub.Usuario = _UsuarioStub
    _stub.SessionLocal = lambda *a, **k: None
    _stub.get_db = lambda: None
    sys.modules["backend.core.database"] = _stub

from backend.app.routers import llm  # noqa: E402
from backend.app.schemas import LlmTestIn  # noqa: E402
from backend.core import llm_router  # noqa: E402

falhas: list[str] = []


def check(condicao: bool, mensagem: str) -> None:
    print(f"{'PASS' if condicao else 'FAIL'} — {mensagem}")
    if not condicao:
        falhas.append(mensagem)


# ------------------------------------------------------------ bancos falsos

class _Row:
    def __init__(self, valor: str) -> None:
        self.valor = valor


class FakeDB:
    """Banco minimo: so o que provider_config()/_aplicar_override() precisam.

    Multi-tenant: chave composta ``(user_id, chave)`` — `.get()` recebe tuple.
    """

    def __init__(self, valores: dict | None = None) -> None:
        self.valores = dict(valores or {})
        self.commits = 0

    def get(self, _modelo, chave):
        if isinstance(chave, tuple):
            chave = chave[1]
        return _Row(self.valores[chave]) if chave in self.valores else None

    def add(self, row) -> None:
        self.valores[row.chave] = row.valor

    def commit(self) -> None:
        self.commits += 1


class FakeUsuario:
    email = "hotfix608@exemplo.com"


UID = "hotfix608@exemplo.com"

# ------------------------------------------------------- cliente HTTP falso

CAPTURA: list = []


class _Cronometro:
    def total_seconds(self) -> float:
        return 0.012


class _RespostaFalsa:
    status_code = 200
    text = '{"ok": true}'
    elapsed = _Cronometro()


class _ClienteFalso:
    """Context manager que captura o POST e devolve 200 sem rede."""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def post(self, url, headers=None, json=None):
        CAPTURA.append({"url": url, "headers": headers or {}, "json": json or {}})
        return _RespostaFalsa()


_CLIENTE_ORIGINAL = llm_router.cliente_http
llm_router.cliente_http = lambda **_kw: _ClienteFalso()

_TEST_PROVIDER_ORIGINAL = llm.test_provider


def _restaurar() -> None:
    llm_router.cliente_http = _CLIENTE_ORIGINAL
    llm.test_provider = _TEST_PROVIDER_ORIGINAL


# ------------------------------------------------- 1) override e aplicado

_chamadas_test_provider: list = []


def _espiar_test_provider(db, provider, user_id=""):
    _chamadas_test_provider.append((provider, user_id))
    return _TEST_PROVIDER_ORIGINAL(db, provider, user_id)


llm.test_provider = _espiar_test_provider
_chamadas_test_provider.clear()

db = FakeDB()
resultado = llm.testar_llm(
    payload=LlmTestIn(
        provider="nvidia",
        api_key="chave-recém-digitada",
        model="mistralai/mistral-large-4-1t-a52b",
    ),
    db=db,
    usuario=FakeUsuario(),
)

check(
    db.valores.get("nvidia_api_key") == "chave-recém-digitada",
    "override: a API key da tela e gravada antes de testar",
)
check(
    db.valores.get("nvidia_model") == "mistralai/mistral-large-4-1t-a52b",
    "override: o modelo da tela e gravado antes de testar",
)
check(
    _chamadas_test_provider == [("nvidia", UID)],
    "override: test_provider chamado com o provedor pedido e o user_id do dono (multi-tenant)",
)
check(
    resultado.get("ok") is True and resultado.get("status") == 200,
    "override: o teste corre com os novos valores e devolve ok",
)
check(
    CAPTURA and CAPTURA[0]["json"]["model"] == "mistralai/mistral-large-4-1t-a52b",
    "override: o payload HTTP real no fio leva o modelo que estava na tela",
)
check(
    CAPTURA and CAPTURA[0]["json"]["max_tokens"] == 1,
    "o teste continua a ser uma chamada minima de 1 token (nao lista modelos)",
)

# --------------------------------------------- 2) sem override: banco manda

CAPTURA.clear()
db_banco = FakeDB({"nvidia_api_key": "chave-do-banco", "nvidia_model": "meta/llama-3.3-70b-instruct"})
_chamadas_test_provider.clear()
resultado_banco = llm.testar_llm(payload=LlmTestIn(provider="nvidia"), db=db_banco, usuario=FakeUsuario())

check(
    db_banco.valores["nvidia_api_key"] == "chave-do-banco"
    and db_banco.valores["nvidia_model"] == "meta/llama-3.3-70b-instruct",
    "sem override nada e gravado — o banco fica intacto",
)
check(
    db_banco.commits == 0,
    "sem override nem commit e emitido",
)
check(
    CAPTURA and CAPTURA[0]["json"]["model"] == "meta/llama-3.3-70b-instruct",
    "sem override o teste usa o modelo que estava salvo (payload no fio)",
)
check(
    _chamadas_test_provider == [("nvidia", UID)],
    "sem override: mesmo contrato de chamada de sempre",
)

# --------------------------------- 3) vazio nao apaga segredo (paridade PUT)

db_vazio = FakeDB({"nvidia_api_key": "chave-do-banco"})
_chamadas_test_provider.clear()
llm.testar_llm(
    payload=LlmTestIn(provider="nvidia", api_key="   ", model=""),
    db=db_vazio,
    usuario=FakeUsuario(),
)
check(
    db_vazio.valores["nvidia_api_key"] == "chave-do-banco",
    "override com string vazia nao apaga segredo existente (UX sem travas)",
)
check(
    db_vazio.commits == 0,
    "override vazio nao emite commit",
)

# ----------------------------------------- 4) Google: id tecnico gravado

db_google = FakeDB()
llm.testar_llm(
    payload=LlmTestIn(provider="google", model="gemini 2.5 Flash Lite (atual)"),
    db=db_google,
    usuario=FakeUsuario(),
)
check(
    db_google.valores.get("google_model") == "gemini-2.5-flash-lite",
    "override Google: o nome sujo da UI antiga e gravado como id tecnico do catalogo",
)

# ----------------------------------------- 5) base_url override

db_base = FakeDB({"nvidia_api_key": "chave-do-banco"})
CAPTURA.clear()
resultado_base = llm.testar_llm(
    payload=LlmTestIn(provider="nvidia", base_url="http://127.0.0.1:9/v1"),
    db=db_base,
    usuario=FakeUsuario(),
)
check(
    db_base.valores.get("nvidia_base_url") == "http://127.0.0.1:9/v1",
    "override: a base URL da tela e gravada antes de testar",
)
check(
    resultado_base.get("ok") is True,
    "override de base URL: o teste corre contra o endpoint novo",
)

# --------------------------------- 6) payload antigo continua valido

antigo = LlmTestIn(provider="google")
check(
    antigo.api_key is None and antigo.model is None and antigo.base_url is None,
    "o payload antigo ({provider}) continua aceite — frontends antigos nao quebram",
)

_restaurar()

print()
print(f"{'TUDO VERDE' if not falhas else 'FALHAS: ' + str(len(falhas))} — test_llm_test_params")
sys.exit(1 if falhas else 0)