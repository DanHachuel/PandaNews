# Changelog

Todas as versões publicadas são registradas aqui antes do publish (regra em AGENTS.md). A etiqueta visual usa PATCH de dois dígitos (ex.: 0.1.00); o registry npm normaliza para a versão canônica (ex.: 0.1.0).

## 0.6.12 (2026-11-30)

- **README passa a descrever o comportamento real da 0.6.x**: sairam as afirmacoes erradas - "o terminal devolve o prompt" e "o backend sobrevive ao fechamento do terminal, **incluindo o Ctrl+C**". Desde a 0.6.02 o launcher tem ancora inquebravel (`setInterval` de ~24 dias) e o `Ctrl+C` cai em `encerrarSessao`, que mata o backend e libera as portas. Nova seccao **"Como encerrar o PandaNews"**, com **Parada normal** (`Ctrl+C` -> `Encerrando PandaNews...`, backend morto, portas livres) e **Parada forcada** (terminal fechado abruptamente -> backend continua em background *por design*, para nao interromper geracoes; encerra-se com `npx @danhachuel/pandanews kill` ou `pandanews kill`)
- **`pandanews kill` com mensagem clara**: em vez de `PandaNews encerrado (N processo(s))`, passa a imprimir **`Instancia do PandaNews encerrada com sucesso. Portas liberadas.`** (tarefa opcional 3) - "encerrado" sozinho nao dizia ao utilizador se podia voltar a arrancar
- **Correccao de um falso positivo do diagnostico de saida (0.6.02) - apanhada em E2E**: o `process.on('exit')` disparava em *qualquer* processo que importasse o `start.js`, e o `pandanews kill`/`version`/`help` terminam limpos. Resultado: cada kill imprimia `[pandanews] launcher encerrando com codigo 0` + uma stack que nao era inesperada nada. Agora o diagnostico so corre quando o processo e realmente o launcher (`launcherAtivo`, marcado por `manterLauncherVivo`) e a saida nao passou pelo `encerrarSessao`
- **`encerrarSessao` validado em E2E real**: launcher subido pelo `bin/cli.js start` -> portas 8000/4030 abertas e lock presente -> `pandanews kill` -> **portas 8000 e 4030 liberadas e lock global limpo**. As tres accoes (fechar a UI, matar a arvore do backend, limpar o lock) ja estavam no codigo e continuam cobertas por 4 assercoes estaticas + 1 teste dinamico
- **Testes** (`scripts/test-start-isolation.mjs`): 5 verificacoes novas - seccao "Como encerrar o PandaNews" existe, documenta `pandanews kill`, descreve a parada normal, **nao** afirma mais que o backend sobrevive ao Ctrl+C, e o diagnostico de saida fica restrito ao launcher

## 0.6.08 (2026-11-28)

- **HOTFIX — o botão "Testar conexão" deixou de exigir o "Salvar configurações" antes**: testar a NVIDIA ou o Gemini com alterações na tela provava a chave/modelo que estavam no **banco**, não os que o utilizador acabou de escrever — e nada na tela explicava que era preciso salvar primeiro. Agora o clique em "Testar conexão" **salva as configurações em background** e só depois dispara o teste: um clique único, sempre com os valores que estão na tela
- `frontend/src/pages/Configuracoes.tsx`: `payloadAtual()` extraído do `salvarTudo` (um único construtor do payload de salvamento, sem duplicação) e novo `testarESalvar(provider)` — `await salvar.mutateAsync(...)` seguido de `testar.mutate(provider)`. Sem API key (digitada **ou** já salva), o botão fica desabilitado com aviso visível ("Configure a API key para testar…") e tooltip explicativo — nenhum botão tramado sem explicação
- `backend/app/routers/llm.py` + `backend/app/schemas.py`: o endpoint `POST /api/v1/llm/test` passa a aceitar os **parâmetros atuais** no corpo (`api_key`, `model`, `base_url`, todos opcionais) e grava-os antes de testar — o banco atualizado deixa de ser pré-requisito. A gravação segue o mesmo contrato do `PUT /configuracoes`: vazio não apaga segredo, chave composta `(user_id, chave)` e o id do modelo sai limpo (Google: id técnico do catálogo; NVIDIA: sem o prefixo `nvidia_nim/`)
- `backend/tests/test_llm_test_params.py` (novo, 16 verificações): override gravado antes do teste, payload HTTP **real** capturado no fio com o modelo que estava na tela, ausência de override a deixar o banco intacto e sem commit, vazio a não apagar segredo, nome sujo do Google gravado como id técnico, override de base URL a apontar o teste ao endpoint novo, e o payload antigo `{provider}` continuando aceite — o caminho completo do botão, sem rede e sem servidor
- A chamada continua mínima (`max_tokens=1`): o teste continua a ser um teste de conexão real, não uma listagem de modelos
- **Publicação** (nota corrigida pela 0.6.09): esta versão cobre também o conteúdo da 0.6.07 (`normalizar_modelo_google`, listagem dinâmica do Gemini), que na altura do commit ainda não estava no registry. Entre o commit e o dispatch, outra sessão publicou a 0.6.07 (canónico 0.6.7) — o histórico real do `latest` é 0.6.06 → 0.6.7 (0.6.07) → 0.6.8 (0.6.08), sem versão fantasma
- Sem alteração em `scripts/`, no launcher nem no comportamento da geração — o teste é só um teste

## 0.6.11 (2026-11-28)

- **Multi-Blogs — cada blog publica no SEU WordPress**: as credenciais eram GLOBAIS (tabela `configuracoes`) e forçavam todos os blogs do utilizador a publicar no mesmo site WordPress. Agora a conexão é **do blog**: `wordpress_url`, `wordpress_user`, `wordpress_app_password` e `wordpress_category_id` (opcional) vivem na tabela `blogs`, e a publicação usa as credenciais daquele blog específico. Blog A → WordPress X, Blog B → WordPress Y, sem interferência
- **Banco de dados + migração sem perda** (`backend/core/database.py`): 4 colunas novas em `blogs` (Text/Text/Text/INTEGER); `_migrate()` acrescenta-as em bancos existentes, **copia o credencial global de `configuracoes` para o blog mais antigo do dono** (quem já usava não perde a configuração) e remove as chaves `wordpress_*` de `configuracoes` — o credencial global fica deprecado. `SCHEMA_SQL` do Supabase actualizado com as colunas + `alter table … add column if not exists` para bases já criadas
- **Publisher por blog** (`backend/core/wordpress_publisher.py`): `publish_to_wordpress(db, noticia, user_id)` mantém a assinatura (chamadores intactos) e passa a autenticar com as credenciais do blog da notícia; a categoria usa o `wordpress_category_id` do blog quando definido e cai no resolvedor por tema caso contrário. Novos `credenciais_blog_presentes()` / `testar_conexao_blog()`; funções globais (`_credenciais`/`credenciais_presentes`/`testar_conexao`) removidas
- **API**: `POST/PATCH/GET /blogs` aceitam e devolvem os campos novos — a app password **nunca sai no GET** (só flags `wordpress_configurado`/`wordpress_password_configured`, placeholder mascarado na UI; campo vazio no PATCH não apaga a senha salva, convenção do projeto). Rota global `POST /wordpress/testar` **removida**; novas `GET /wordpress/status/{blog_id}` e `POST /wordpress/testar/{blog_id}`. `POST /noticias/{id}/publicar` valida antes: blog sem Conexão WordPress devolve 400 com o aviso para configurar em Blogs → Editar
- **Frontend**: `Configuracoes.tsx` sem a secção "Integração WordPress" (credencial deixou de ser global — query `wordpress-status`, mutation e campos removidos); `Blogs.tsx` ganha a 4ª etapa do wizard **"Conexão WordPress"** (URL, usuário, senha de aplicativo, ID da categoria padrão) e badge de estado no card; `Noticias.tsx` só permite publicar quando o blog da notícia tem a conexão configurada, com aviso visível a apontar para Blogs → Editar
- **Testes** (23 verificações novas): `backend/tests/test_wordpress_multiblog.py` (16, via TestClient + httpx mockado) — dois blogs, publicação capturada no fio indo para o WordPress X e para o Y (Bearer de cada blog), payload intacto, `wordpress_category_id` com prioridade, app password ausente do GET, PATCH vazio preservando a senha, status/testar por blog, 400 sem conexão, 404 de blog alheio; `backend/tests/test_wordpress_migracao.py` (7) — base no formato antigo, credencial global copiada para o primeiro blog (barra final limpa), segundo blog sem credencial, chaves `wordpress_*` removidas e restantes intactas
- Todas as suites anteriores verdes: `test_llm_fallback`, `test_seo_auth` (payload WordPress intacto), `test_multi_tenant`, `test_llm_test_params`, `test_llm_models_fallback`, `test-start-isolation`, `tsc --noEmit`, build

## 0.6.10 (2026-11-28)

- **HOTFIX — chave mascarada (placeholder) voltou a travar a tela de Configurações**: com a chave já salva no banco, o input vazio mostra apenas o preview `AQ.A****IMcQ`; o frontend tratava isso como "chave não configurada" e desabilitava o botão "Testar conexão", e a listagem dinâmica acusava "Lista indisponível (chave não configurada…)". Os dois sintomas estão corrigidos — chave salva conta como chave disponível, sem redigitar nada
- `backend/app/routers/configuracoes.py`: `_mask()` passou a devolver **`has_api_key`** explícito (além de `configured`, mantido por compatibilidade) em `nvidia_api_key`/`google_api_key`/`supabase_service_role_key`. Os endpoints `GET /configuracoes/llm/nvidia/models` e `GET /configuracoes/llm/gemini/models` aceitam **`?api_key=`** (opcional) com prioridade sobre o banco; vazia ou ausente, cai na chave salva — o mesmo fallback que a geração de texto sempre teve. Sem nenhuma chave (banco limpo e request vazio), o 400 com mensagem clara continua
- `frontend/src/lib/types.ts`: `SecretInfo` ganhou `has_api_key?: boolean`
- `frontend/src/pages/Configuracoes.tsx`: `temChaveNvidia`/`temChaveGemini` consideram a chave digitada **ou** `has_api_key`/`configured` do banco — o botão só desabilita quando não há chave em lado nenhum (com aviso visível). As queries de modelos passam a mandar `?api_key=` apenas quando há digitação na tela; com o input vazio, o request sai sem chave e o backend usa a do banco. Os avisos "Lista indisponível" deixaram de acusar chave quando existe chave salva — passam a instruir que a chave salva continua válida
- **BUG REAL corrigido de passagem (Gemini)**: a listagem do Gemini media `dados["data"]` + campo `id` — formato OpenAI, que **não** é o da Google. Confirmado na documentação oficial (`GET /v1beta/models` devolve `{"models": [...]}` com cada modelo no campo **`name`**, ex. `models/gemini-1.5-flash`): contra a API real a lista vinha vazia e o endpoint respondia 502 "nenhum modelo de texto". O parsing agora segue o contrato real (`models`/`name`, `supportedGenerationMethods` para o filtro de embedding), com tolerância ao formato antigo (`data`/`id`) para não quebrar nada existente
- `backend/tests/test_llm_models_fallback.py` (novo, 16 verificações, via TestClient + httpx mockado): `has_api_key` True/False e isolamento multi-tenant, listagem NVIDIA/Gemini **sem** `?api_key=` a usar a chave do banco (Bearer/`?key=` capturados no fio), override com `?api_key=` a ter prioridade, override vazio a cair no banco, 400 sem chave nenhuma, e os dois formatos de resposta do Gemini (real e legado)
- Nenhuma assinatura de endpoint mudou de forma incompatível: `api_key` foi acrescentado **no fim** das duas assinaturas, com default `None` puro — chamadas posicionais `(db, usuario)` dos testes existentes continuam a funcionar
- Todas as suites anteriores verdes: `test_llm_fallback`, `test_seo_auth`, `test_multi_tenant`, `test_llm_test_params`, `node scripts/test-start-isolation.mjs`, `tsc --noEmit` e `node scripts/build.js`

## 0.6.09 (2026-11-28)

- **Correcção de registo**: a nota de publicação da 0.6.08 afirmava que o `latest` saltaria de 0.6.06 para 0.6.08 porque a 0.6.07 "ficou commitado sem publicação". Entre o commit e o dispatch da 0.6.08, outra sessão publicou a 0.6.07 (canónico 0.6.7) — a nota ficou inexacta. O histórico real fica: 0.6.06 → 0.6.7 (0.6.07) → 0.6.8 (0.6.08) → 0.6.9 (esta)
- Nenhum código muda — apenas este CHANGELOG e o bump de versão (regra do AGENTS.md: nenhuma alteração com push fica sem registo)

## 0.6.07 (2026-11-28)

- **HOTFIX — `HTTP 400 (unexpected model name format)` no Google Gemini**: o payload levava o **nome de exibição** gravado no banco (`gemini 2.5 Flash Lite (atual)` — com espaços, maiúsculas e o sufixo `(atual)` da UI antiga) em vez do **id técnico** do catálogo. A API da Google rejeita o formato e a listagem mantinha o nome inválido
- `backend/core/llm_router.py`: nova `normalizar_modelo_google()` — remove o prefixo `models/`, deita fora o que estiver entre parênteses, converte espaços/underscores em hífen, baixa a caixa e descarta caracteres estranhos: `gemini 2.5 Flash Lite (atual)` → `gemini-2.5-flash-lite`. Se o resultado não tiver forma de id válido, cai no fallback seguro `gemini-1.5-flash` (`GEMINI_MODELO_SEGURO`). Aplicada via `_modelo_limpo()` no `provider_config` **e** no `model` do payload, para que o botão "Testar conexão" use exactamente o mesmo id da geração
- `backend/app/routers/configuracoes.py`: `GET /configuracoes/llm/gemini/models` normaliza o `modelo_atual` antes de comparar — um modelo válido gravado como nome sujo deixava de aparecer como "fora do catálogo" na UI. A lista continua a devolver só ids limpos (embedding filtrado, `models/` removido, ordenada), com a chave em `?key=` e `trust_env=False`
- `frontend/src/pages/Configuracoes.tsx`: `idTecnicoGemini()` espelha a normalização no navegador. A `<option>` de fallback deixou de mostrar/gravar `{modelo} (atual)` — passa a mostrar o id técnico; o `useEffect` e o `salvarTudo` gravam o id normalizado. O `<select>` do Gemini só apresenta ids que a API aceita
- **Testes** (`backend/tests/test_llm_fallback.py`): 11 verificações novas — o caso exacto do relatório (`gemini 2.5 Flash Lite (atual)` → `gemini-2.5-flash-lite`), idempotência, fallback para nome irrecuperável, o **payload real** capturado no fio (sem espaço nem parêntese), `provider_config` e a listagem com o nome sujo no banco
- Sem alteração de comportamento da NVIDIA — a normalização é específica do Google

## 0.6.06 (2026-11-27)

- **HOTFIX — Google Gemini: listagem dinâmica e resiliência total**:
  - **Endpoint novo** `GET /api/v1/configuracoes/llm/gemini/models` (paridade com a NVIDIA): consulta `https://generativelanguage.googleapis.com/v1beta/models?key={api_key}`, filtra apenas modelos com `generateContent` (ignora `embedContent`), remove o prefixo `models/` dos ids e devolve a lista limpa e ordenada. A consulta nasce com `trust_env=False` — o backend destacado herda o ambiente do launcher e um proxy do sistema pendurava a chamada. A chave fica no banco e nunca é exposta ao frontend
  - **Frontend**: o campo "Modelo" do Gemini deixou de ser `<input>` de texto e passou a `<select>` dinâmico, com a lista do endpoint novo, botão ↻ para actualizar e o fallback resiliente (mantém o modelo actual se a lista não o trouxer)
  - **Default corrigido**: `gemini-3.8-flash` não existe no catálogo e forçava o utilizador a adivinhar o nome — o default passou a `gemini-1.5-flash`
  - **Thinking desligado**: o payload enviado ao endpoint OpenAI-compatível do Gemini leva `"reasoning_effort": "none"`. O "thinking" activo por omissão era o que estourava o tempo de leitura
  - **Retry com backoff**: até 3 tentativas para 503/429 (`STATUS_RETRY_GEMINI`), com espera exponencial de 1s → 2s → 4s via `asyncio.sleep`. Cada tentativa é registada no log. Esgotadas, a mensagem é exactamente *"O Google Gemini está com alta demanda no momento. Tente novamente mais tarde ou escolha outro modelo."*
  - **Async**: `gerar_texto`/`chamar_provedor` passaram a ser `async` (o retry precisa de `await`); `pipeline.py` cria o event loop da própria chamada com `asyncio.run` (corre dentro de uma thread do scheduler). A ponte `_resolver()` garante que dublês síncronos injectados em testes continuem a funcionar
- **Testes** (`backend/tests/test_llm_fallback.py`): 10 verificações novas — catálogo do Gemini com embedding filtrado e `models/` removido, chave em `?key=`, `trust_env=False` na consulta, `reasoning_effort='none'` no payload, 503 esgotado a fazer exactamente 3 tentativas com backoff `[1, 2]` e a mensagem própria, e 503→200 a recuperar na 2ª tentativa
- Sem alteração de comportamento da NVIDIA — o retry é específico do Gemini

## 0.6.04 (2026-11-27)

- **HOTFIX — resiliência da API da NVIDIA (timeout e proxy do sistema)**: o backend falhava com `httpx.ReadTimeout` ao contactar a NVIDIA. Duas causas, ambas corrigidas em `backend/core/llm_router.py`, que passa a ter um cliente único (`cliente_http()`):
  - **Timeout generoso**: `timeout=httpx.Timeout(300.0, connect=30.0)` — 5 minutos de leitura (a NVIDIA demora em modelos grandes), 30 segundos de conexão. Antes a geração usava 60s e o teste de conexão 20s
  - **Ignorar proxies do sistema**: `trust_env=False` — o `httpx` lê `HTTP_PROXY`/`HTTPS_PROXY`/`ALL_PROXY` do ambiente por omissão, e o backend corre **destacado**, herdando o ambiente do launcher: um proxy configurado para outra rede pendurava a requisição em vez de a completar. A chamada à NVIDIA é directa
- **Fallback rápido e explícito no timeout**: `gerar_texto` distingue `httpx.TimeoutException`/`TimeoutError` e passa a registar `Timeout na NVIDIA (...). Acionando Google Gemini...` (a mensagem antiga, "Erro na NVIDIA", era o sintoma mais confundido com falha de credencial). O Gemini assume na mesma iteração — a notícia é gerada sem tela de erro
- **"Testar conexão" com mensagem clara**: no timeout, `test_provider` devolve `Tempo esgotado ao contactar ... (leitura 300s / conexão 30s)` e explica que a geração segue pelo fallback — o utilizador distingue "chave não funciona" de "a NVIDIA demorou demais"
- **Testes** (`backend/tests/test_llm_fallback.py`): 9 verificações novas — `TRUST_ENV is False`, `timeout(300.0, connect=30.0)`, o cliente **real** capturado no fio (os kwargs com que nasce), o timeout da NVIDIA a acionar o Gemini com o log próprio, e a mensagem do botão "Testar conexão" no timeout. O teste também passa a correr sem `sqlalchemy`/`bcrypt`/`jwt` instalados (stubs), porque o `configuracoes.py` multi-tenant os importa
- Sem alteração de frontend nem do launcher

## 0.6.03 (2026-11-16)

- **Multi-tenant (SaaS) — isolamento de dados por utilizador**: `user_id` (e-mail do dono, o `sub` do JWT) em `blogs`, `noticias` e `configuracoes` (`Configuracao` passa a chave composta `(user_id, chave)`). Novo helper `user_id_de()` em `backend/app/routers/auth.py` usado por **todos** os endpoints protegidos — todas as consultas filtram `WHERE user_id = <dono>` (prevenção de IDOR)
- **Migração sem perda de histórico** em `init_db()`: dados antigos (sem `user_id`) são atribuídos ao primeiro utilizador (`dan.hachuel@gmail.com`); `configuracoes` é reconstruída com PK composta (SQLite não aceita `ADD COLUMN ... PRIMARY KEY`). Login do utilizador original continua a ver blogs/notícias migrados
- **Novo utilizador**: `POST /api/v1/auth/registro` (e-mail válido, senha mínima de 6 caracteres com bcrypt, 409 em e-mail repetido, 400 em e-mail inválido) devolve token de sessão; tela de Login ganha **"Criar nova conta"** que alterna entre entrar/registrar no mesmo cartão
- **Logs sem dono próprio**: `Log` liga-se por `blog_id` — as listagens passam a usar subquery aos blogs do utilizador (`logs.py`, `dashboard.py`)
- **Settings isoladas**: `get_config(db, chave, padrao, user_id)` em `llm_router.py` — chaves LLM/WordPress/Supabase são por conta; pipeline e `test_provider` propagam o dono; `wordpress_publisher` valida que o blog da notícia é do mesmo dono antes de publicar
- **Supabase multi-tenant**: `SCHEMA_SQL` com `user_id` + índices de isolamento e `wordpress_post_id` em `noticias`; `migrar_do_sqlite(user_id)` migra **apenas os dados do dono** (backup do SQLite antes, como antes); `obter_credenciais(user_id)`/`_client(user_id)` respeitam as credenciais da conta
- **Storage de imagens**: em modo Supabase a imagem vai para o bucket `pandanews-imagens` e passa a ser servida pela URL do Storage; modo local continua em `data/imagens`. Upload falho cai para o disco (a notícia fica sem imagem, nunca sem texto); URLs usam sempre `/` (mesmo valor em Windows e Linux); o publicador WordPress passa a ler bytes locais **ou** remotos (`_bytes_da_imagem`)
- **Testes** (179 verificações verdes, eram 150): novo `backend/tests/test_multi_tenant.py` (26 asserções) com schema legado criado por SQL cru para exercitar o caminho real de migração — migração atribui ao dono, utilizador original vê os dados, segunda conta não vê nada, IDOR devolve 404 em GET/PATCH/DELETE de blog, gerar notícia e listar por blog alheio; suites `test_seo_auth.py` (66) e `test_llm_fallback.py` (33) adaptadas à chave composta; CI passa a correr o teste novo
- **E2E medido** contra o backend real (22 verificações): migração de dados legados sem `user_id`, registo do segundo utilizador, isolamento total e IDOR — tudo verde
- Colisão de versão resolvida por renumeração: as versões anteriores do registry já estavam tomadas pelos hotfixes do launcher (sessão paralela), por isso esta release é a última publicada no `latest` + 1 patch — confirmado no registry antes de publicar
- Ficheiros alterados: `backend/core/` (database, llm_router, pipeline, image_gen, wordpress_publisher, supabase_db), `backend/app/routers/` (auth, blogs, noticias, logs, dashboard, imagens, automacao, llm, wordpress, configuracoes, main), `backend/tests/test_multi_tenant.py` + adaptações, `frontend/src/pages/Login.tsx`, `package.json`, `backend/app/main.py` (versão), `.github/workflows/publish-npm.yml` e este registo
- Sem alteração em `scripts/install.js` nem `scripts/start.js` — a instalação/execução nativa via `npx` (Windows e Linux) permanece o único método

## 0.6.02 (2026-11-16)

- **HOTFIX DEFINITIVO do launcher — morte imediata no MobaXterm**: o launcher continuava a encerrar-se a si mesmo depois de imprimir "Pressione Ctrl+C para encerrar o launcher", devolvendo o prompt `PS>` com o backend ainda no ar. CAUSA RAIZ CONFIRMADA: o backend nasce `detached: true` + `unref()` e o watchdog também é `unref()` (de propósito, nenhum dita a morte do outro) — sobrava como única âncora do Event Loop a socket de listen da UI, e no MobaXterm/npx o `stdin` chega a **EOF** (o handle do stdin é largado no EOF), o que derrubava a âncora anterior baseada em `process.stdin.resume()`
- **Âncora inquebrável**: `manterLauncherVivo()` passa a criar um `setInterval` **nunca unref'd e nunca limpo** com o MAIOR intervalo aceite pelo Node (`2147483647` ms ≈ 24.8 dias). Um handle ativo impede o Event Loop de drenar — o processo só sai pelo `process.exit()` do `encerrarSessao` (Ctrl+C/SIGTERM), que não espera por handles. `process.stdin.resume()` fica como auxiliar (ajuda a entrega do Ctrl+C em terminais remotos), mas **não é mais a âncora**
- **Diagnóstico de saída inesperada**: `process.on('exit')` passa a registar o código e a stack sempre que a morte não vem do encerramento previsto (`encerramentoLimpo`), silencioso no caminho normal. A informação vai para `<home>/data/backend.log` — uma regressão passa a ser diagnosticável sem reproduzir no terminal
- **npx no Windows**: README e o próprio launcher passam a recomendar o comando direto `node ~/.pandanews/runtime/bin/cli.js start` quando o terminal voltar ao prompt sem Ctrl+C — o `npx` usa um `.cmd` intermediário e, se esse wrapper encerrar, o prompt volta mesmo com o filho vivo
- **Testes** (70 verificações, eram 70): A/B com grupo de controle revalidado com a âncora nova (controle morre, com âncora fica vivo — ambos com `stdin` em EOF, o cenário MobaXterm), mais asserções do intervalo máximo, da âncora que nunca é limpa, do listener de `exit` e da recomendação do comando direto
- **E2E medido**: `node bin/cli.js start` com o stdin herdado — mensagem de sucesso em 5s, portas 8000/4030 abertas, processo **vivo 20s depois**. Nota de transparência: `node scripts/start.js` (comando sugerido no pedido) morre em 0,2s com código 0 **por construção** — esse ficheiro só exporta funções, não tem entry point; o entry point é `bin/cli.js`
- Colisão de versão resolvida por renumeração: 0.6.01 já estava publicada no `latest` (hotfix anterior do mesmo launcher), por isso esta release é 0.6.01 + 1 patch
- Sem alteração de backend nem de frontend — apenas `scripts/start.js`, o teste de isolamento, o README, o bump de versão e este registo

## 0.6.01 (2026-11-16)

- **HOTFIX — o launcher não se encerra mais sozinho depois de subir os servidores**: o sintoma era o prompt do PowerShell voltar logo após "Pressione Ctrl+C para encerrar o launcher", com o backend e a UI ainda no ar, órfãos. **Causa**: o backend nasce `detached: true` + `unref()` e o watchdog também é `unref()` (de propósito, nenhum dita a morte do outro) — a socket de listen da UI era a **única** âncora restante do Event Loop; sem handles ativos o Node encerrava a si mesmo. **Correção**: `manterLauncherVivo()` em `scripts/start.js` ancora o loop em `process.stdin.resume()` (mantém o terminal e o Ctrl+C) **e** num timer `setInterval` **não-unref** (`KEEPALIVE_INTERVAL_MS`), que segura o processo mesmo quando stdin é um pipe que chega a EOF. `pararKeepAlive()` solta as âncoras no encerramento
- **Ctrl+C passa a encerrar a árvore inteira**: novo `encerrarSessao(home, saida = process.exit)` — `process.on('SIGINT')` e `process.on('SIGTERM')` caem nele. Mata o backend por `encerrarPorPid` (`taskkill /PID /T /F`, silencioso), fecha a UI explicitamente (`uiServer.close()`, liberando a porta 4030+), limpa o lock global `~/.pandanews/pandanews.pid` e só então sai — nenhum zumbi para o próximo `start`. A saída é injectable para o teste exercitar a rotina sem derrubar o próprio processo
- **Nenhuma saída acidental no caminho feliz**: o fim do `runStart` não chama `process.exit(0)`; o launcher fica de pé até o Ctrl+C do utilizador
- **Teste de regressão com grupo de controle** em `scripts/test-start-isolation.mjs` (**70 verificações**, eram 51): 14 asserções estáticas (âncora presente, timer nunca unref, SIGINT ligado a `encerrarSessao`, caminho feliz sem `exit(0)`, `encerrarSessao` mata pela árvore/fecha a UI/limpa o lock); um **A/B dinâmico** que spawna um processo com **stdin em EOF** (`stdio: ['ignore', ...]`) carregando o `start.js` **sem** ancorar — morre sozinho, provando que o teste tem poder de detectar — e outro **com** `manterLauncherVivo()` — que continua de pé; e um teste da rotina `encerrarSessao` em lar temporário (cria o lock, chama a rotina com saída injectable, confirma que o lock foi limpo — lock obsoleto faria o próximo `start` matar o processo errado). Verificação por mutação feita: remover a chamada à âncora faz o teste falhar
- **E2E real medido**: launcher subido pelo `bin/cli.js start` — mensagem "Pressione Ctrl+C para encerrar o launcher" em 5s, portas 8000 e 4030 abertas e processo **vivo 25s depois** (antes morria). Limitação honesta: o `SIGINT` enviado por `kill()` do processo pai no Windows é um *hard kill* que não passa pelo handler — o Ctrl+C de console real não é simulável sem um terminal em primeiro plano, por isso essa perna fica com a verificação manual pedida
- Sem alteração de backend nem de frontend — apenas `scripts/start.js` e o teste de isolamento
- Nota de transparência: esta release leva **o hotfix do launcher sobre a base da 0.5.06**. O trabalho da arquitetura SaaS 0.6.00 continua **não commitado** na árvore de trabalho (sessão paralela) e segue para uma versão posterior — a 0.6.01 aqui não o inclui

## 0.5.06 (2026-11-13)

- **Docs: Adicionadas Skills de prevenção de regressões (LLM, Windows, SEO, WordPress)** — nova pasta `.agents/skills/` com 7 documentos que serão lidos obrigatoriamente antes de cada tarefa, cada um com o gatilho de leitura no topo:
  - `windows-runtime-guard` — runtime permanente em `~/.pandanews/runtime` (fim do EBUSY), spawn silencioso (`windowsHide` + `detached` + `stdio: 'ignore'`), helper Python `backend/core/proc.py` (`CREATE_NO_WINDOW`), armadilha do redirector do venv, watchdog com teto e auto-kill pelo lock global
  - `llm-resilience-guard` — fallback implacável (`except Exception` → próximo provedor), sanitização do prefixo `nvidia_nim/` antes do POST, proibição de dependência fantasma (o caso `openai`), "Testar Conexão" por inferência real
  - `wordpress-seo-guard` — HTML semântico obrigatório (`<h2>`/`<h3>`/`<p>`), mínimo de 1500 palavras no prompt e bloqueio duro abaixo de 300, upload de imagem em 2 etapas (`media` → `featured_media`), Basic Auth com Application Password
  - `parallel-session-guard` — `git fetch` + rebase antes de commitar, parar e reportar ao ver trabalho de outra sessão, colisão de versão resolve por renumeração (a versão publicada no `latest` vence)
  - `systemic-view-guard` — mapa de dependências (`frontend/` → `routers/` → `core/` → launcher → `~/.pandanews/runtime`) e a regra de actualizar todos os chamadores ao mudar uma assinatura
  - `surgical-scope-guard` — regra do menor arquivo possível, proibição de refatoração estética e lista de arquivos sensíveis (`package.json`, `requirements.txt`, `scripts/start.js`, `scripts/install.js`, workflow de publish)
  - `contract-test-guard` — testar o payload HTTP real e não o mock, rotas protegidas sem/com token, e a tabela regressão→teste que a prende (com verificação por mutação)
- **AGENTS.md**: novo bloco **"⚠️ ATENÇÃO AGENTE"** no topo, ordenando a leitura de `.agents/skills/*/SKILL.md` antes de qualquer tarefa, com a tabela de gatilhos
- **Testes**: stubs dedicados `backend/tests/test_windows_keepalive.py` e `backend/tests/test_wordpress_upload.py` (documentam o objectivo e correm verdes sem pytest; a cobertura equivalente vive em `scripts/test-start-isolation.mjs` e `backend/tests/test_seo_auth.py`)
- **Sem alteração de código funcional do app** — apenas documentação, testes-stub e o bump de versão
- `.agents/` entra na lista `files` do `package.json`: as skills passam a ir no tarball do npm junto com o resto da documentação
- Colisão de versão resolvida por renumeração: 0.5.05 já estava publicada no `latest` por outra sessão (regra do AGENTS.md), por isso esta release é 0.5.06

## 0.5.05 (2026-11-13)

- **Botão "Sair" no rodapé do Sidebar** (paridade com o LeadMaster): a barra lateral passou a ter um rodapé fixo — `sticky top-0 h-screen` na `<aside>` e `mt-auto` + `border-t` no bloco final — onde ficam a linha "100% local · SQLite" e o botão **Sair**. A navegação (`flex-1`) empurra o rodapé para o fundo, por isso o botão fica sempre colado à base, em qualquer altura de ecrã
- **Acção**: `handleLogout` chama o `sair()` do store de autenticação (limpa o token **e** o e-mail do `localStorage`) e navega para `/login` com `replace: true` — a navegação explícita é imediata e não depende de um re-render intermédio do `AuthGuard`
- **Ícone**: SVG inline de logout (o mesmo desenho do `LogOut` do lucide, 20px). **Não foi adicionada a dependência `lucide-react`** — a navegação desta sidebar usa emoji e uma dependência nova só para um ícone não se justifica
- **Estilo**: paleta do PandaNews (`slate`/`panda`), não a do LeadMaster. O hover segue os itens de navegação, mas em vermelho (`hover:bg-red-50 hover:text-red-600`, e o equivalente no tema escuro) para sinalizar que a acção é destrutiva da sessão — mantendo o mesmo espaçamento e cantos arredondados dos links acima
- **Lei de Fitts**: o botão tem 44px de altura (`py-3`), como os botões de acção do resto da UI
- **Verificado no browser real**: medição do DOM computado confirma 44px de altura, rodapé colado ao fundo da `<aside>` de 700px, ícone renderizado a 20px e borderline de 1px. Fluxo completo testado: login → botão visível no rodapé → clique → token removido do `localStorage` → rota `/login` → sidebar desaparecido → rota protegida (`/blogs`) redirecciona para `/login`
- 150 verificações automáticas continuam verdes (`test_seo_auth.py` 66, `test_llm_fallback.py` 33, `npm test` 51) e o build do frontend passa sem erros de TypeScript

## 0.5.04 (2026-11-13)

- **PACOTE 1 — Conteúdo pronto para AdSense (SEO)**
  - `backend/core/pipeline.py`: prompt de redação reescrito para exigir **estrutura HTML semântica** — título ≤ 60 caracteres, corpo **mínimo de 1500 palavras** (teto de 4000 tokens), `<h2>` para seções principais, `<h3>` para subseções, `<p>` com 2–3 frases, `<ul>`/`<ol>` para listas, introdução em 2 parágrafos, conclusão explícita, `<h1>` proibido (o título já é o h1 da página) e **meta description ≤ 140 caracteres** devolvida no campo `resumo` (sem tags HTML)
  - Novos helpers `_limpar_titulo` (corta em 60 caracteres na última palavra, sem pontuação pendurada) e `_limpar_meta_description`; `regenerar_noticia` também passou a usar o tecto de 4000 tokens
  - **Bloqueio de publicação sem estrutura**: `conteudo_publicavel()` exige pelo menos um `<h2>` e um `<p>`; `wordpress_publisher.validar_conteudo()` corre antes do POST e levanta "Publicação bloqueada: …" explicando o que falta e orientando a regeneração. Notícia sem estrutura não chega ao WordPress
- **PACOTE 2 — Login local (estilo ProdMaker)**
  - Tabela `usuarios` (`id`, `email` único, `senha_hash`, `criado_em`) criada no `init_db()`; no primeiro arranque é semeado o utilizador padrão **`dan.hachuel@gmail.com` / `123456`** — a senha é guardada como **hash bcrypt**, nunca em texto plano (a inicial pode vir de `PANDANEWS_SENHA_INICIAL`)
  - `backend/core/auth.py`: hash/verificação bcrypt e **JWT HS256** com `sub` + `exp` (24h), assinado por chave gerada em `~/.pandanews/data/jwt.secret` (permissão restrita, fora do código)
  - Endpoints **públicos**: `POST /api/v1/auth/login` (mensagem genérica — não revela se o e-mail existe), `GET /api/v1/auth/status`. **Protegidos**: `GET /api/v1/auth/eu`, `POST /api/v1/auth/alterar-senha` (valida senha actual, mínimo 6 caracteres, recusa senha igual à anterior)
  - **Todas as rotas de dados protegidas** (blogs, noticias, imagens, automacao, configuracoes, dashboard, llm, logs, wordpress) via `include_router(..., dependencies=[Depends(usuario_atual)])` — 401 sem token, expirado, forjado ou sem `Bearer`
  - Frontend: página **`Login.tsx`** (cartão centralizado, logo PandaNews, botão de 44px), **`AuthGuard` no layout** do `App.tsx` (nenhuma rota escapa), token no `localStorage`, e o cliente `api.ts` passou a enviar `Authorization: Bearer` e a limpar a sessão + redireccionar em 401
  - Configurações ganhou a secção **"Minha Conta"**: e-mail da sessão, troca de senha e botão **Sair**
- **PACOTE 3 — Fase 6 (Supabase + UX)**
  - `usuarios` entrou em `TABELAS_ESPERADAS`, no `SCHEMA_SQL` e na migração (antes migrava só 4 tabelas)
  - **Backup automático antes de migrar**: `criar_backup_sqlite()` copia `pandanews.db` para `data/backups/pandanews_AAAAMMDD_HHMMSS.db`; `migrar_do_sqlite()` chama-o **antes** de tocar no destino e devolve o caminho no resultado
  - `GET /api/v1/configuracoes` passou a expor `banco` — rótulo **"SQLite local"** ou **"Supabase conectado"**, credencial detectada, flag de migração e a **lista dos backups**; a UI mostra o estado, o projecto e os backups disponíveis
  - **UX (lei de Fitts)**: `Button` subiu de `h-10` (40px) para **`h-11` (44px)** — alvo confortável para rato e toque
- **Validação**: 148 verificações automáticas, 0 falhas — `test_seo_auth.py` (novo, 66: prompt, validação `<h2>`/`<p>`, título/meta, mock do LLM no payload WordPress, login, token, rotas protegidas, troca de senha, backup e status), `test_llm_fallback.py` (31), `npm test` (51). E2E com servidor real: **14/14** — login 200/401, rota protegida 401→200, status do banco, backup criado e listado, `/login` servido pelo fallback SPA
- Nota: a exigência de login é **local e sem travas** — credenciais só são pedidas no momento da acção que precisa delas (regra do AGENTS.md)

## 0.5.03 (2026-11-09)

- **HOTFIX — prefixo `nvidia_nim/` removido antes de chamar a API da NVIDIA**: os ids de modelo estavam a ser guardados/enviados com o prefixo de convenção do LiteLLM (`nvidia_nim/mistralai/mistral-large-4-1t-a52b`). Como o PandaNews faz HTTP directo para `https://integrate.api.nvidia.com/v1/chat/completions` — e não passa por um proxy — a NVIDIA não reconhecia o prefixo e devolvia erro de modelo não encontrado
- `backend/core/llm_router.py`: novo helper `limpar_nome_modelo()` (+ `PREFIXOS_PROXY`) que remove o prefixo do id sem tocar na barra legítima de `fornecedor/modelo`. `provider_config` já entrega o modelo limpo; o payload do POST em `chamar_provedor` e em `test_provider` monta `"model": "mistralai/mistral-large-4-1t-a52b"`, e o modelo devolvido ao caller também é o id limpo
- `backend/app/routers/configuracoes.py`: `GET /configuracoes` exibe o id limpo; `PUT /configuracoes` grava apenas o id limpo (um valor prefixado nunca mais entra no banco); `GET /configuracoes/llm/nvidia/models` devolve a lista limpa e compara `modelo_atual_disponivel` id-limpo com id-limpo — antes um modelo correcto salvo com prefixo aparecia na UI como "fora do catálogo"
- **Frontend** (`Configuracoes.tsx`): `limparModelo()` aplicado à lista de modelos, ao valor do `<select>` e ao payload de salvamento — defesa em profundidade, a UI nunca mostra nem reenvia o prefixo
- **Testes**: 19 verificações novas em `backend/tests/test_llm_fallback.py` (35 no total, todas verdes local e no CI). O teste captura o JSON real do POST e exige `model == "mistralai/mistral-large-4-1t-a52b"` sem resto de `nvidia_nim`, tanto na geração quanto no teste de conexão, e cobre a descoberta de modelos e o PUT
- **CHANGELOG**: removida a entrada duplicada da 0.5.02 (a sessão anterior deixou duas secções para a mesma versão; a mantida é a mais completa)

## 0.5.02 (2026-11-09)

- **BUG MEDIDO antes de corrigir**: nesta máquina havia **2 backends uvicorn simultâneos** (porta 8000 e porta 8001) e o ficheiro de PID `data/backend.pid` apontava para o processo **errado** — sintomas exactos do efeito colateral do isolamento por `detached: true`: o backend sobrevive ao terminal, e cada `pandanews start` reaproveitava ou empilhava outra instância em vez de actualizar. Resultado para o utilizador: a UI nova a ser servida por um backend de versão velha
- **Lock global `~/.pandanews/pandanews.pid`**: o PID deixa de ser gravado em `data/backend.pid` e passa a viver no lar estável do utilizador — **fora da pasta do pacote npm**, que o `npx` apaga ao atualizar. O lock guarda o launcher **e** o backend em JSON (`{launcher, backend, port}`), porque `kill` e o auto-kill precisam dos dois
- **Auto-kill no arranque**: `runStart` chama `matarInstanciasAntigas(home)` **antes** de subir o backend e depois arranca sempre fresco — nada de reaproveitar zombie. **Duas redes de segurança**, porque o lock pode ficar obsoleto (foi o que aconteceu): os PIDs registados no lock **e** quem estiver dono de uma porta candidata. `pidDaPorta()` descobre esse dono via `netstat -ano` no Windows (spawn silencioso: `windowsHide` + `stdio: 'pipe'`), o único caminho que apanha o zombie que o ficheiro perdeu. Após matar, espera 1s para o SO libertar ficheiros e portas antes do bind seguinte
- **Nenhum processo se mata a si mesmo**: `matarInstanciasAntigas` e `comandoKill` ignoram qualquer PID igual a `process.pid` — dois launchers a arrancar ao mesmo tempo não se suicidam mutuamente
- **Comando `pandanews kill`** (alias `pandanews stop`) no `bin/cli.js`: lê o lock global, encerra backend e launcher por código, limpa o lock. Permite encerrar o app em background sem reiniciar a máquina
- **`taskkill`/`netstat` do ciclo de vida silenciosos**: `windowsHide: true` + `detached: true` + `stdio: 'ignore'` no kill e `stdio: 'pipe'` no netstat — nenhuma janela de console em nenhum caminho
- **FIX DO EBUSY (raiz, não workaround) — runtime permanente**: o servidor **nunca** corre de dentro do cache do `npx`. `install` copia o código para `~/.pandanews/runtime` (marcador `.version` incluído) e o `start` actualiza essa cópia quando a versão muda, subindo backend e UI sempre a partir daí (`cwd: codeDir`). Sem processos vivos dentro do cache, o `npx` pode renomeá-lo sem `EBUSY`. Em checkout de desenvolvimento, a raiz do repositório serve de código
- **README**: documenta o `EBUSY` do `npx` no Windows, por que acontecia e que está corrigido — com `npm install -g` recomendado por evitar o download repetido
- **AGENTS.md**: nova regra permanente "Ciclo de vida das instâncias" — lock global, auto-kill, comando `kill`, runtime permanente e a limitação do `npx`
- **Teste de regressão ampliado**: 51 verificações (eram 34), cobrindo o lock global, a ordem matar-depois-iniciar, a protecção contra auto-kill, o `netstat` silencioso, a espera de 1s e o comando `kill` no CLI. Validação funcional: após `pandanews kill`, os 2 zombies desapareceram e as portas 8000/8001 ficaram livres
- **E2E do ciclo de vida**: duas sessões do launcher em sequência — a segunda matou a primeira, sobrou exactamente um uvicorn novo, o lock foi actualizado para o backend novo, a porta 8001 nunca foi ocupada e `pandanews kill` limpou tudo no fim
- Colisão de versão resolvida por renumeração (0.5.01 já publicado, regra do AGENTS.md)

## 0.4.12 (2026-11-08)

- **Regra permanente documentada no AGENTS.md** — duas armadilhas que causaram os hotfixes 0.4.04 e 0.4.11, agora escritas para não se repetirem:
  - **Armadilha do redirector do venv (Windows)**: `windowsHide: true` no spawn do launcher não basta quando o binário é o `venv/Scripts/python.exe` do python-build-standalone — ele re-executa o interpretador real e o neto nasce sem as flags do pai, e o Windows aloca um console novo. O launcher sobe o interpretador **base** com o `site-packages` do venv no `PYTHONPATH`; nunca o `venvBin()` direto no Windows
  - **Watchdog sem teto é loop de janelas**: rotina que reergue o backend sem limite máximo transforma falha de bind em spawned infinito. Teto duro `MAX_REINICIOS = 3`, encerramento por código, `exit(1)` e reaproveitamento de backend vivo antes de reiniciar
- Sem alteração de código — apenas documentação das regras permanentes (regra do AGENTS.md exige entrada no CHANGELOG para qualquer alteração com push)

## 0.4.11 (2026-11-08)

- **CAUSA RAIZ DAS JANELAS CMD — medida, não adivinhada**: no Windows o `venv/Scripts/python.exe` das distribuições python-build-standalone é um **REDIRECIONADOR**: ele re-executa o interpretador real (`.runtime/python/python.exe`) e esse **neto nasce sem as flags de ocultação do pai**. O Windows então aloca um console NOVO para o neto. Experimento no próprio repositório (spawn com `detached` + `windowsHide`, `stdio` no arquivo): venv python = **1 processo filho + 1 hospedeiro de console novo**; python base + `PYTHONPATH` = **0 filhos, 0 console novo**
- **Correção**: `startBackend` passa a subir o **interpretador base** diretamente, com o `site-packages` do venv no `PYTHONPATH` — um único processo, sem neto, sem console novo. Dependências idênticas (verificado: import do app inteiro com o python base). No Unix o `venv/bin/python` é symlink, então lá seguimos usando o venv
- **Watchdog com teto duro (`MAX_REINICIOS = 3`)**: 3 falhas de leitura consecutivas disparam um reinício, mas no máximo 3 tentativas. Ao estourar, o watchdog **encerra o backend zumbi por código, mostra o erro e o caminho do `backend.log`, e sai com `exit(1)`** — um backend que não sobe nunca mais vira loop infinito de spawns (e cada spawn era candidato a janela)
- **Watchdog não empilha mais instâncias**: antes de reiniciar, consulta `backendJaRodando()` e reaproveita um backend vivo. Backend duplicado era o que fazia a porta "morrer" para o proxy e disparar reinício atrás de reinício — foi isso que apareceu no log como "crash loop" (37 marcadores de início em ~80 min, embora cada um terminasse em `Application startup complete`)
- **`taskkill` do encerramento silencioso de verdade**: além de `windowsHide: true` e `detached: true`, agora com `stdio: 'ignore'` — nenhuma saída vazando para o terminal
- **Teste de mutação ampliado**: `scripts/test-start-isolation.mjs` passa a auditar as funções isoladamente — `encerrarPorPid` (kill: `windowsHide` + `detached` + `stdio: 'ignore'`), `iniciarWatchdog` (teto, `exit(1)`, reset do contador, caminho pelo `startBackend`) e a escolha do binário (`pythonBin` prefere o base, injeta `PYTHONPATH`, e o spawn do backend **não** usa `venvBin` direto). Total: 34 verificações
- **Verificação E2E com grupo de controle**: subindo o launcher real, o processo python ficou com **0 filhos** (antes: 1, o redirector). O hospedeiro de console que apareceu na medição foi atribuído ao próprio `Start-Job` do PowerShell — um job **vazio**, sem nenhum processo filho, já cria 1 `conhost`. Ou seja: nenhuma janela é atribuível ao PandaNews
- **Causa do "backend morrendo" descartada**: todos os módulos importam limpo — `backend.app.main`, `wordpress_publisher`, `pipeline`, `scheduler`, `proc`. Nenhum `openai` no código, nenhuma dependência de terceiros faltando em `requirements.txt`. O `backend.log` confirma 35 inicializações completas; o backend atual está no ar desde 21:20
- Colisão de versão resolvida por renumeração (0.4.10 já publicado, regra do AGENTS.md)

## 0.5.01 (2026-11-08)

- **Badge de versão dinâmica no sidebar** (padrão Thunderbolt/ProdMaker): `PandaNews vX.Y.Z` ao lado do nome, com a versão injetada do `package.json` da raiz via `define` do Vite (`__APP_VERSION__`) — atualiza sozinha a cada release, sem edição manual do React; `vite-env.d.ts` tipa a global
- Removida a versão hardcoded do rodapé do sidebar (agora só a badge dinâmica)

## 0.5.00 (2026-11-08)

- **Módulo Publicador WordPress** (preparação para monetização AdSense): credenciais `wordpress_url` / `wordpress_user` / `wordpress_app_password` salvas no banco local e mascaradas no frontend; coluna `noticias.wordpress_post_id` (com migração leve para bancos existentes)
- `backend/core/wordpress_publisher.py`: teste de conexão real (`GET /wp-json/wp/v2/users/me`), upload de imagem em 2 etapas (`POST /wp-json/wp/v2/media` → `featured_media`) e criação do post (`POST /wp-json/wp/v2/posts`, `status: publish`, categoria resolvida pelo tema do blog — busca ou cria)
- Endpoint `POST /api/v1/noticias/{id}/publicar`: bloqueia republicação (400 "Já publicado"), exige **mínimo de 300 palavras** (diretriz AdSense), grava `status=publicado` + `wordpress_post_id` e devolve o link do post; `GET /api/v1/wordpress/status` + `POST /api/v1/wordpress/testar`
- Frontend: seção **Integração WordPress** em Configurações (URL, usuário, senha de aplicativo mascarada, Testar Conexão com estado) e botão **🌐 Publicar no WordPress** nos cards de notícias — loading durante o envio, badge "Publicado" + link "Ver no site" após o sucesso
- **Diretriz rígida AdSense no prompt do LLM**: "O texto final deve ter no mínimo 1500 palavras. Expanda o contexto, traga implicações e detalhes para criar um artigo profundo e otimizado para SEO. Nunca gere textos com menos de 1000 palavras." — teto de tokens da redação elevado para 4000

## 0.4.10 (2026-11-08)

- **Cobertura E2E pelo caminho HTTP real**: o teste de fallback ganhou um cenário que substitui apenas o `httpx.Client` — `chamar_provedor`, a construção da URL, os headers e o `raise_for_status` rodam de verdade. A NVIDIA devolve 410, o Gemini devolve 200 e a notícia nasce do Gemini com o log `Erro na NVIDIA (...). Acionando Google Gemini...` emitido. Fecha a lacuna de testar só a função mockada
- Teste sobe para 16 verificações, todas verdes local e no CI

## 0.4.09 (2026-11-08)

- **Frontend — Gemini tratado como a NVIDIA no teste de conexão**: o badge agora distingue `degraded` (âmbar, modelo em fim de vida 404/410) de `falhou` (vermelho) e a mensagem de detalhe usa a cor correspondente. Antes um 404/410 do Gemini aparecia como "falhou" vermelho — agora o usuário entende que é o modelo, não a chave, e que a geração segue pela NVIDIA

## 0.4.08 (2026-11-08)

- **Mantém o rótulo `gemini` em `noticias.llm_provider`**: a reescrita do router (0.4.07) devolvia o id interno `google`, o que regrediria o alinhamento banco/UI feito na 0.4.05/0.4.06. `gerar_texto` volta a devolver `"gemini"` quando o provedor do Google responde — Dashboards, filtros e exibição continuam consistentes
- Nenhuma outra mudança funcional

## 0.4.07 (2026-11-08)

- **CORREÇÃO DEFINITIVA da NVIDIA NIM — réplica do Thunderbolt**: `backend/core/llm_router.py` reescrito para falar com provedores OpenAI-compatible por **HTTP direto** (`POST {base_url}/chat/completions`, `Authorization: Bearer`, `Content-Type: application/json`, `Accept: application/json`), a mesma estrutura que funciona no projeto Thunderbolt — `requests` trocado por `httpx`, já dependência do projeto
- **Causa raiz 1 — dependência fantasma**: o 0.4.05/0.4.06 importava `from openai import APIStatusError, OpenAI`, mas `openai` **não está** em `requirements.txt`. Em instalação nova o backend morria com `ImportError` antes de qualquer chamada — era a exceção quebrando o fluxo antes da troca de provedor. A dependência foi eliminada: nada de SDK extra para instalar
- **Causa raiz 2 — modelo em fim de vida**: o default `meta/llama-3.3-70b-instruct` chegou ao fim da vida em 2026-08-26 e devolve **HTTP 410 Gone**; `meta/llama-3.1-nemotron-70b-instruct` devolve **HTTP 404 page not found**. O default agora é `mistralai/mistral-large-2-instruct`, verificado no catálogo ao vivo (`GET https://integrate.api.nvidia.com/v1/models`)
- **Endpoint à prova de 404**: a Base URL é normalizada antes do uso (`/v1`, `/v1/models` e `/v1/chat/completions` são aceitos sem duplicar o sufixo) — o `/chat/completions` duplicado era uma fonte de 404
- **Fallback implacável**: `except Exception` captura tudo — HTTP 4xx/5xx, 404/410, timeout, rede e JSON inválido. O log registra exatamente `Erro na NVIDIA ({e}). Acionando Google Gemini...` e o próximo provedor assume na mesma iteração; a notícia é gerada sem tela de erro
- **"Testar conexão" valida inferência real**: `POST /api/v1/llm/test` executa um `chat/completions` de verdade com `max_tokens=1` (não lista modelos). A string de erro do provedor volta no JSON para o frontend exibir; 404/410 marcam `degraded` com instrução de trocar de modelo
- **Proxy de modelos reforçado**: `/configuracoes/llm/nvidia/models` normaliza a URL, distingue 401/403 (chave recusada) de outros erros e devolve `modelo_atual_disponivel`
- **Frontend**: aviso vermelho quando o modelo selecionado saiu do catálogo da NVIDIA (404/410) — o usuário vê o problema antes de clicar em testar, com a indicação de que as gerações estão caindo no Gemini
- **Teste funcional novo**: `backend/tests/test_llm_fallback.py` (13 verificações, roda sem pytest e sem servidor) cobre o fallback no 410, a mensagem de log exigida, o erro quando todos os provedores falham, o formato do `test_provider` e a normalização do endpoint — agregado ao CI
- Colisão de versão resolvida por renumeração (0.4.06 já publicado), conforme a regra de sessões simultâneas do AGENTS.md

## 0.4.04 (2026-11-08)

- **HOTFIX real — fim das janelas de CMD no instalador**: o 0.4.03 blindou apenas o launcher (`start.js`) e deixou o **caminho de instalação** descoberto. No Windows, `tar` (extração do Python portátil), `python -m venv` e `pip install -r requirements.txt` eram lançados **sem `windowsHide`** — era aí que as múltiplas janelas de terminal apareciam. Os três `spawnSync` de `scripts/install.js` agora nascem com `windowsHide: true` (`CREATE_NO_WINDOW`)
- `scripts/build.js` blindado também: `npm install` e `npm run build` do frontend são chamados com `shell: true` (o wrapper `cmd.exe`/`npm.cmd` entra na conta) — ambos agora com `windowsHide: true`, sem piscar tela preta
- Saída preservada: o instalador mantém `stdio: 'inherit'`, então o progresso continua visível **no console que o usuário já abriu** — só a janela extra deixa de existir (verificado empiricamente no Windows)
- **Helper Python único e obrigatório**: `backend/core/proc.py` expõe `run_silent_process` / `run_silent` / `spawn_silent` / `call_silent` / `check_output_silent` / `system_silent`, aplicando `CREATE_NO_WINDOW = 0x08000000` via `creationflags` no Windows. O pipeline e o APScheduler rodam em memória (threads do `BackgroundScheduler`), sem processos do SO; o helper é o ponto único para qualquer subprocesso futuro
- **Teste de regressão ampliado e validado**: `scripts/test-start-isolation.mjs` deixa de olhar só o `start.js` e passa a varrer **todos** os pontos de entrada — `start.js`, `install.js`, `build.js` e `bin/cli.js` — exigindo `windowsHide: true` em cada `spawn`/`spawnSync`/`exec`/`execSync` (inclusive quando as opções vêm de constante compartilhada, ex. `...SILENT_WINDOWS`)
- O teste também trava regressões do backend Python: qualquer `subprocess.run/Popen/call/check_output/check_call` ou `os.system`/`os.popen` direto em `backend/**/*.py` falha o build (precisa passar por `backend.core.proc`)
- E ainda barra `uvicorn` com `--reload`/`--workers` no launcher — cada worker é um processo filho extra que, no Windows, pode alocar console próprio e ignorar as flags do pai
- **Guard verificado por mutação**: com a flag removida do `pip`, com um `subprocess.run` direto no backend e com `--reload` no uvicorn, o teste falha em todos os casos (exit 1) — não é carimbo de borracha
- Nota de transparência: a colisão de versão com o 0.4.03 já publicado no registry foi resolvida por renumeração, conforme a regra de sessões simultâneas do AGENTS.md

## 0.4.06 (2026-11-08)

- Rótulos de exibição do LLM alinhados ao critério de aceitação: o provedor do Google passa a ser gravado/exposto como **`gemini`** em `noticias.llm_provider` (antes o id interno `google`), e os warning de fallback usam os nomines "NVIDIA NIM" e "Gemini" — `Modelo NVIDIA NIM indisponível (Status 404). Acionando fallback para Gemini.`
- Nenhuma mudança funcional de roteamento — apenas nomenclatura consistente entre banco, log e UI

## 0.4.05 (2026-11-08)

- **HOTFIX — fallback à prova de falhas no LLM Router** (crítico): roteamento reescrito em `backend/core/llm_router.py`, agora explícito provedor por provedor na ordem configurada. Qualquer erro HTTP (4xx/5xx, incluindo **404/410** da NVIDIA) é interceptado, registrado (`Modelo nvidia indisponível (Status {status}). Acionando fallback para {próximo}.`) e o próximo provedor é acionado imediatamente — a geração não trava mais. A função devolve qual provedor respondeu (`noticias.llm_provider`) e o incidente fica em `backend.log`
- **HOTFIX — janelas de CMD na instalação**: os spawns de `tar` (extração do Python portátil), `python -m venv` e `pip install` em `scripts/install.js` nasciam sem `windowsHide` no Windows — origem das múltiplas janelas de terminal. Todos agora usam `SILENT_WINDOWS` (CREATE_NO_WINDOW), com `stdio: 'inherit'` (progresso continua visível no console que o usuário já abriu, sem janela extra). `scripts/build.js` (npm) e o helper `backend/core/proc.py` (subprocessos Python) seguem a mesma regra
- **Teste de conexão real**: `/api/v1/llm/test` dispara POST `/chat/completions` de verdade; 404/410 devolvem estado **`degraded`** com a mensagem "Sua chave da NVIDIA retornou erro 404. O sistema usará o Gemini (fallback) para gerar as notícias."
- Frontend: badge âmbar `degraded` no resultado do teste + tag vermelha **[Indisponível]** ao lado do select de modelos — destacada mas mantida selecionável
- Validado em E2E com mock servers: NVIDIA → 404 → Gemini → 200 → notícia gerada com `llm_provider='google'` e logs do incidente em `backend.log`

## 0.4.03 (2026-11-08)

- **Regra permanente no AGENTS.md**: é PROIBIDO criar/publicar versões que abram janelas de terminal (CMD/PowerShell/console Python) no computador do usuário — todo processo filho deve nascer com `windowsHide: true` + grupo isolado, rodar em background com saída apenas em log e ser encerrado por código; versão que exiba janela de console é inválida (hotfix + CHANGELOG)
- Teste de regressão reforçado: varre **todas** as chamadas `spawn`/`spawnSync` do launcher e falha se qualquer uma perder `windowsHide`/`detached` — o CI passa a barrar isso automaticamente
- `taskkill` do encerramento gracioso também com `detached: true` (uniformidade da regra)

## 0.4.02 (2026-11-08)

- **Seletor dinâmico de modelos NVIDIA NIM**: novo endpoint proxy `GET /api/v1/configuracoes/llm/nvidia/models` que consulta a NVIDIA em tempo real com a chave do usuário — a API key nunca é exposta ao frontend/Network tab
- Campo "Modelo" da NVIDIA em Configurações agora é um `<select>` populado automaticamente (5 min de cache, botão ↻ para recarregar) — o usuário não digita mais IDs
- Resiliência: sem chave, offline ou lista indisponível, o select mantém o modelo atual como opção (fallback) com aviso âmbar — nada de travar a tela

## 0.4.01 (2026-11-08)

- **Isolamento de processos (Windows/MobaXterm)**: o backend Python roda em grupo de processos próprio (`detached: true` → `CREATE_NEW_PROCESS_GROUP`) com `windowsHide: true` (sem janela fantasma) e `stdio` em fd do arquivo — um Ctrl+C no terminal agora derruba **apenas o launcher Node**; o backend e as gerações em andamento sobrevivem
- **Fim do processo órfão na porta 8000**: ao reabrir o app, o launcher detecta o backend vivo (`backend.pid` + probe de porta) e o **reaproveita**, em vez de subir uma segunda instância
- **Log sem terminal**: a inicialização do uvicorn e as requisições ficam registradas em `data/backend.log` mesmo com o terminal fechado (auditoria preservada)
- Encerramento do backend **sempre por código**: `taskkill /PID /F /T` no Windows, `kill` no grupo no Unix — sinais do terminal nunca chegam ao backend
- `unref()` no processo filho + watchdog de saúde (polling de porta a cada 10s; 3 falhas reerguem o backend silenciosamente)
- Teste de regressão `scripts/test-start-isolation.mjs` (`npm test`) roda no CI verificando as flags de isolamento — passo adicionado ao workflow de publish

## 0.4.00 (2026-10-30)

- **Supabase opcional (Fase 6)**: detecção automática de credenciais (`SUPABASE_URL`/`SUPABASE_SERVICE_ROLE_KEY` no ambiente ou em Configurações); teste de conexão real (`POST /configuracoes/testar-supabase`); schema SQL pronto para o SQL Editor (`GET /configuracoes/schema-supabase`); migração dos dados locais SQLite → Supabase (`POST /configuracoes/migrar-supabase`) com relatório por tabela. O app continua 100% local e funcional sem Supabase
- **Meta diária** (Gradiente de Meta): card "Meta de hoje" no Dashboard com "faltam X notícias para bater a meta", barra de progresso e campo configurável em Configurações → Agendamento (`meta_diaria`)
- **Breadcrumbs** em todas as telas internas (Lei de Jakob): Dashboard / Blogs, Dashboard / Notícias, etc.
- **Configurações reformulada**: seção Banco de dados com status do backend ativo (SQLite local), detecção de credenciais, teste, schema SQL e migração — sem travas de pré-registro
- Revisão das 7 leis de usabilidade: Fitts (CTAs ≥40px), Hick (menu 7 itens, wizard 3 passos, expanders), Zeigarnik (checklist + stepper + meta), Jakob (breadcrumbs, ações destrutivas isoladas), Gradiente de Meta (meta diária, gráfico 7 dias), von Restorff (CTA verde, badge âmbar de rascunho), Miller (blocos ≤7, datas pt-BR)

## 0.3.01 (2026-10-25)

- **Páginas legais e de verificação** em `legal/` (padrão AutoPost-Lunga, adaptado ao PandaNews): `index.html` (apresentação do app, funcionalidades e provedores de API), `terms.html` (Termos de Uso em pt-BR) e `privacy.html` (Política de Privacidade em conformidade com a LGPD — Lei 13.709/2018)
- Backend serve as páginas em `/legal/index.html`, `/legal/terms.html` e `/legal/privacy.html` (whitelist de arquivos, servidos também via UI em `/legal/*` através do proxy)
- Conteúdo específico do PandaNews: dados de configuração de blogs, feeds RSS, chaves de API locais (NVIDIA NIM, Google Gemini, Supabase), compartilhamento mínimo com provedores (apenas prompts/contexto editorial), direitos do titular exercidos localmente, armazenamento em SQLite (`data/pandanews.db`) e imagens em `data/imagens/`
- `legal/` passa a fazer parte do tarball npm (`files`)

## 0.3.00 (2026-10-24)

- **Pipeline de notícias completo** (Fase 3): coleta RSS (feedparser) → filtragem por relevância (palavras-chave do tema + bônus de região) → redação via LLM com fallback NVIDIA → Gemini (resposta em JSON: título, resumo, corpo) → imagem fotojornalística via Gemini Image salva em `data/imagens/`
- **Scheduler ativo** (Fase 5): APScheduler com um job por blog ativo (intervalo = frequência do blog), toggle global em Automação liga/desliga de fato, recarregamento automático ao criar/editar/pausar/excluir blogs
- **Novos endpoints**: `POST /api/v1/noticias/gerar` (dispara o pipeline), `POST /api/v1/noticias/{id}/regenerar`, `GET/POST /api/v1/imagens` (galeria, arquivo e geração manual por prompt), `GET /api/v1/automacao/status` (próxima execução por blog), `POST /api/v1/automacao/executar`
- Dedup de itens: tabela `vistos` evita reutilizar o mesmo item de feed; migração leve adiciona `fonte_url`/`fonte_titulo` às notícias em bancos existentes
- Logs de execução por etapa (coleta/redação/imagem/pipeline) visíveis na página Logs
- UI: botão "Gerar notícia agora" com stepper de progresso (Gradiente de Meta: coletando → redigindo → gerando imagem → salvo), ação Regenerar nas notícias, galeria real de imagens com geração manual e próxima execução por blog na Automação

## 0.2.02 (2026-10-24)

- **O sistema NUNCA abre o navegador**: o app exibe o endereço no terminal e o usuário decide quando abrir (dependência `open` removida)
- **Terminal limpo**: logs de acesso do uvicorn (stdout — `GET /health`, `GET /api/v1/*` etc.) vão apenas para `data/backend.log`; o console mantém somente stderr (banner de inicialização, WARNING/ERROR e tracebacks)
- **Fallback de porta também para o backend**: se 8000 estiver ocupada (ex.: outra instância), o backend sobe em 8001, 8002... e o proxy da UI segue automaticamente — junto com o fallback já existente da UI (4030, 4031...)
- Novo endpoint `GET /health` na raiz (200 OK) para clientes que esperam esse caminho — elimina os 404; o health canônico segue em `/api/v1/health`
- `data/backend.log` continua registrando TODAS as requisições (incluindo `/health`) para auditoria — o filtro no logger `uvicorn.access` (Python) foi deliberadamente evitado: removeria `/health` também do arquivo de auditoria; o silenciamento é feito apenas no console

## 0.2.01 (2026-10-23)

- **Blindagem do backend**: saída do uvicorn espelhada no console e gravada em `<home>/data/backend.log` — queda anormal registra o motivo para diagnóstico
- **Auto-restart**: se o backend encerrar com código anormal (ex.: 103), reinicia sozinho em 3s (até 5 tentativas) — a UI não cai junto
- `install`: correção idempotente dos caminhos absolutos do `pyvenv.cfg` após migração de runtime (venv movida herdava caminhos antigos)

## 0.2.00 (2026-10-23)

- **UI React completa** (Fase 2): Vite + TypeScript + Tailwind, sidebar com 7 seções, topbar com seletor de blog e tema claro/escuro
  - Dashboard: checklist de onboarding (efeito Zeigarnik) com barra de progresso, estatísticas, gráfico de geração dos últimos 7 dias e últimos erros
  - Blogs: cards, criação em assistente de 3 passos (Lei de Hick), edição, pausar/ativar e exclusão com confirmação modal (Lei de Jakob)
  - Notícias: filtros por blog/status, badges de status (rascunho em âmbar — von Restorff), aprovar/rejeitar e edição manual
  - Configurações: NVIDIA NIM e Google Gemini com keys mascaradas e teste de conexão real, ordem de fallback reordenável, banco SQLite/Supabase e agendamento — em blocos expansíveis (Lei de Miller)
  - Automação: toggle global do scheduler e por blog; Imagens e Logs com empty states
- **Favicon de urso-panda** 🐼 nas guias do navegador (SVG) — também no placeholder
- **Backend Fase 1**: SQLite com tabelas blogs/noticias/configuracoes/logs criadas no startup, CRUD de blogs (`/api/v1/blogs`), configurações mascaradas (`/api/v1/configuracoes`), teste de LLM real por provedor (`/api/v1/llm/test`), dashboard (`/api/v1/dashboard`), notícias e logs
- `start.js`: proxy `/api` → backend (UI same-origin) e fallback SPA para rotas do React Router
- Workflow: build do frontend antes do publish (`frontend/dist` entra no tarball)

## 0.1.03 (2026-10-23)

- Runtime movido para um diretório **estável por usuário** (`~/.pandanews`, sobrescrevível via `PANDANEWS_HOME`): upgrades de versão do pacote não reinstalam mais Python/dependências — o instalador detecta o que já existe e só instala o que falta
- **Migração automática**: runtimes de instalações anteriores (cache do npx ou layout antigo na pasta do pacote) são localizados e reaproveitados em vez de baixados de novo (`PANDANEWS_SKIP_MIGRATE=1` força instalação limpa)
- **Fingerprint de dependências** (requirements.txt + versão do Python): o pip só roda quando os requisitos mudam
- Reinstalação do Python apenas quando a versão do runtime muda (limpeza automática do antigo)
- Workflow: passo `npm ci` antes do smoke test — o checkout do CI não tem `node_modules` e o launcher (que importa `fs-extra`) falhava com ERR_MODULE_NOT_FOUND

## 0.1.02 (2026-10-23)

- Porta padrão da UI alterada de 3030 para **4030** (sobrescrevível via `PANDANEWS_UI_PORT`)
- Fallback automático de porta: se 4030 estiver ocupada, o PandaNews tenta a seguinte (4031, 4032, ...) em até 20 tentativas, com mensagem clara se nenhuma estiver livre
- CORS do backend passa a aceitar localhost/127.0.0.1 em qualquer porta, acompanhando a porta dinâmica da UI

## 0.1.01 (2026-10-23)

- README reescrito para o fluxo de um único comando via npx (padrão Thunderbolt): `npx @danhachuel/pandanews` instala tudo junto e sobe o app; removidas as instruções manuais de desenvolvimento (pip, uvicorn, npm)
- Instalador completo (`pandanews install`): download de Python 3.12.7 portátil (python-build-standalone), criação de virtualenv e instalação de todas as dependências do backend em um único passo — nenhum Python pré-instalado necessário (antecipação do núcleo da Fase 4)
- `pandanews` (start) agora sobe o backend FastAPI em 127.0.0.1:8000, serve página em 127.0.0.1:3030 e abre o navegador automaticamente; instala o runtime sozinho na primeira execução
- Tratamento de porta ocupada (EADDRINUSE) com mensagem clara; portas configuráveis via `PANDANEWS_API_PORT` / `PANDANEWS_UI_PORT` e sem processos órfãos no encerramento
- CORS habilitado no backend para a UI local (127.0.0.1:3030)

## 0.1.00 (2026-10-23)

Bootstrap inicial do repositório PandaNews.

- Estrutura base de pastas: `bin/`, `scripts/`, `backend/` (app + core), `frontend/`, `.github/workflows/`
- `AGENTS.md` com as regras permanentes do projeto (versionamento de dois dígitos, push obrigatório, release via GitHub Actions, CHANGELOG obrigatório, sessões simultâneas)
- `package.json` com pacote `@danhachuel/pandanews` e binário `pandanews`
- CLI `pandanews` com comandos `install`, `start` e `build` (instalação estrutural funcional; Python portátil chega na 0.2.00, Fase 4)
- Workflow `publish-npm.yml`: validação de metadados, smoke test do instalador, publicação com dist-tag `next` via dispatch e promoção a `latest` via tags `vX.Y.ZZ`
- Correção do passo `Apply requested version`: a etiqueta visual de dois dígitos (ex.: `0.1.00`) é normalizada para semver canônico (ex.: `0.1.0`) antes do `npm version` — o primeiro dispatch falhou com "Version not changed"
- `README.md`, `LICENSE` (MIT), `.gitignore`, `CHANGELOG.md`
- Release placeholder no registry npm para criar o pacote `@danhachuel/pandanews`
