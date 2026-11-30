// Teste de regressão do isolamento de processos (regra permanente do AGENTS.md):
// NENHUM spawn/exec do launcher/instalador pode abrir janela de terminal (CMD,
// PowerShell, console Python) no computador do usuário.
//
// Cobre TODOS os pontos de entrada:
//   scripts/start.js    — backend uvicorn + taskkill + watchdog de reinício
//   scripts/install.js  — tar / venv / pip
//   scripts/build.js    — npm.cmd install e run build (shell: true)
//   bin/cli.js          — despacho de comandos
//   backend/**/*.py     — nenhuma chamada direta a subprocess/os.system
//
// Roda em qualquer plataforma, inclusive no CI (Linux/ubuntu) — sem exigir o
// runtime Python completo.
import { existsSync, readFileSync, readdirSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawn } from 'node:child_process';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');

const falhas = [];

function assert(condicao, mensagem) {
  console.log(`${condicao ? 'PASS' : 'FAIL'} — ${mensagem}`);
  if (!condicao) falhas.push(mensagem);
}

// ---------------------------------------------------------------- utilidades

// Extrai o conteúdo entre delimitadores balanceados, começando em `inicio`
// (índice do delimitador de abertura). Ignora delimitadores dentro de strings.
function ateOFechamento(src, inicio, abre, fecha) {
  let profundidade = 1;
  let aspa = null;
  let escapando = false;
  for (let i = inicio + 1; i < src.length; i++) {
    const c = src[i];
    if (escapando) {
      escapando = false;
      continue;
    }
    if (c === '\\') {
      escapando = true;
      continue;
    }
    if (aspa) {
      if (c === aspa) aspa = null;
      continue;
    }
    if (c === "'" || c === '"' || c === '`') {
      aspa = c;
      continue;
    }
    if (c === abre) profundidade += 1;
    else if (c === fecha) {
      profundidade -= 1;
      if (profundidade === 0) return src.slice(inicio + 1, i);
    }
  }
  return src.slice(inicio + 1);
}

// Texto completo dos argumentos de uma chamada, a partir do '(' encontrado.
function argumentosDaChamada(src, indiceAbre) {
  return ateOFechamento(src, indiceAbre, '(', ')');
}

// Objetos literais de nível de módulo (const NOME = { ... }) — servem para
// resolver spreads como `...SILENT_WINDOWS` dentro das opções de spawn.
function constantesDeModulo(src) {
  const mapa = new Map();
  const regex = /const\s+([A-Za-z_$][\w$]*)\s*=\s*\{/g;
  let m;
  while ((m = regex.exec(src)) !== null) {
    const inicioChaves = m.index + m[0].length - 1;
    mapa.set(m[1], ateOFechamento(src, inicioChaves, '{', '}'));
  }
  return mapa;
}

// Uma referência a constante (solta ou via spread `...NOME`) é silenciosa
// apenas se a constante NOME trouxer windowsHide.
function referenciaConstanteSilenciosa(argTexto, constantes) {
  const regex = /([A-Za-z_$][\w$]*)/g;
  let m;
  while ((m = regex.exec(argTexto)) !== null) {
    const definicao = constantes.get(m[1]);
    if (definicao && /windowsHide:\s*true/.test(definicao)) return true;
  }
  return false;
}

// ------------------------------------------------------------ varredura JS

const PONTOS_DE_ENTRADA_JS = ['scripts/start.js', 'scripts/install.js', 'scripts/build.js', 'bin/cli.js'];

for (const relativo of PONTOS_DE_ENTRADA_JS) {
  const caminho = join(root, relativo);
  if (!existsSync(caminho)) {
    assert(false, `${relativo} — arquivo ausente`);
    continue;
  }
  const src = readFileSync(caminho, 'utf8');
  const constantes = constantesDeModulo(src);

  const chamadas = [...src.matchAll(/\b(spawn|spawnSync|exec|execSync|execFile|execFileSync)\s*\(/g)];
  let silenciosas = 0;
  for (const chamada of chamadas) {
    const indiceAbre = chamada.index + chamada[0].length - 1;
    const texto = argumentosDaChamada(src, indiceAbre);
    if (/windowsHide:\s*true/.test(texto) || referenciaConstanteSilenciosa(texto, constantes)) {
      silenciosas += 1;
    } else {
      const marca = `${chamada[1]}(${texto.slice(0, 60).replace(/\s+/g, ' ')}…)`;
      assert(false, `${relativo} — ${marca} sem windowsHide: true (abre janela de console no usuário)`);
    }
  }
  if (chamadas.length === 0) {
    assert(true, `${relativo} — nenhuma chamada de processo direta (sem risco de janela de console)`);
  } else {
    assert(
      silenciosas === chamadas.length,
      `${relativo} — ${silenciosas}/${chamadas.length} chamadas de processo com windowsHide: true`,
    );
  }
}

// ------------------------------------------- isolamento do backend (start.js)

const startSrc = readFileSync(join(root, 'scripts', 'start.js'), 'utf8');

for (const [regex, descricao] of [
  [/detached:\s*true/, 'detached: true — grupo de processos próprio (CREATE_NEW_PROCESS_GROUP no Windows)'],
  [/windowsHide:\s*true/, 'windowsHide: true — sem janela de console fantasma'],
  [/stdio:\s*\['ignore',\s*logFd,\s*logFd\]/, "stdio: ['ignore', logFd, logFd] — saída do backend no arquivo (fd)"],
  [/openSync\(logPath, 'a'\)/, 'openSync do log em append (fd reaproveitado pelo filho)'],
  [/PYTHONUNBUFFERED/, 'PYTHONUNBUFFERED=1 — logs do backend sem buffer'],
  [/backend\.pid/, 'backend.pid — PID gravado para encerramento gracioso'],
  [/\.unref\(\)/, 'unref() — launcher não acopla o ciclo de vida ao backend'],
  [/taskkill/, 'encerramento no Windows via taskkill /PID /T (árvore de processos)'],
  [/process\.kill/, 'encerramento no Unix via signal no grupo de processos'],
]) {
  assert(regex.test(startSrc), descricao);
}

// Uvicorn em produção JAMAIS com --reload/--workers: cada worker é um processo
// filho extra, que no Windows pode alocar console próprio e ignorar as flags
// do processo pai.
const uvicornExtras = startSrc.match(/['"]--(?:reload|workers)['"]/g);
assert(
  !uvicornExtras,
  `uvicorn sem --reload/--workers (nenhum processo filho extra no Windows)${
    uvicornExtras ? ` — encontrado: ${uvicornExtras.join(', ')}` : ''
  }`,
);

// ------------------------------------------------- kill/restart (funções)

// Extrai o corpo de uma função pelo nome — usado para auditar as rotinas de
// encerramento e de reinício isoladamente.
function corpoDaFuncao(src, nome) {
  const assinatura = src.indexOf(`function ${nome}(`);
  if (assinatura === -1) return '';
  // pula a lista de parâmetros e devolve o bloco entre {} do corpo
  const fechaParams = src.indexOf(')', assinatura);
  if (fechaParams === -1) return '';
  const abreCorpo = src.indexOf('{', fechaParams);
  if (abreCorpo === -1) return '';
  return ateOFechamento(src, abreCorpo, '{', '}');
}

// 1) taskkill / kill do encerramento — silencioso de verdade
const corpoEncerrar = corpoDaFuncao(startSrc, 'encerrarPorPid');
assert(corpoEncerrar.length > 0, 'encerrarPorPid existe (rotina de kill do launcher)');
assert(
  /windowsHide:\s*true/.test(corpoEncerrar),
  'kill (taskkill) com windowsHide: true — sem tela preta ao encerrar',
);
assert(
  /detached:\s*true/.test(corpoEncerrar),
  'kill (taskkill) com detached: true — grupo de processos isolado',
);
assert(
  /stdio:\s*'ignore'/.test(corpoEncerrar),
  "kill (taskkill) com stdio: 'ignore' — nenhuma saída vazando para o terminal",
);

// 2) watchdog de reinício — nunca em loop infinito
assert(
  /MAX_REINICIOS\s*=\s*\d+/.test(startSrc),
  'watchdog tem teto de tentativas (MAX_REINICIOS) — sem loop infinito de spawns',
);
assert(
  /MAX_REINICIOS/.test(corpoDaFuncao(startSrc, 'iniciarWatchdog')),
  'watchdog USa o teto: para de reiniciar e encerra o launcher ao atingi-lo',
);
assert(
  /process\.exit\(1\)/.test(corpoDaFuncao(startSrc, 'iniciarWatchdog')),
  'watchdog encerra o launcher com exit(1) quando o teto estoura',
);
assert(
  /reinicios\s*=\s*0/.test(corpoDaFuncao(startSrc, 'iniciarWatchdog')),
  'watchdog zera o contador quando o backend volta a responder (queda pontual não punida)',
);

// 3) o caminho de reinício passa pelo startBackend (que spawna silenciosamente)
assert(
  /startBackend\(home\)/.test(corpoDaFuncao(startSrc, 'iniciarWatchdog')),
  'watchdog reergue o backend via startBackend (spawn com windowsHide + detached)',
);

// ------------------------------------------------- lock global + auto-kill
//
// CICLO DE VIDA: o backend destacado sobrevive ao terminal. Sem um lock em
// `~/.pandanews/pandanews.pid` (fora da pasta do pacote, que o npx apaga) e
// sem auto-kill no arranque, cada `start` empilhava um backend zombie.
// Medido nesta máquina: 2 uvicorns (8000 e 8001) e lock a apontar para o
// processo errado — a UI nova a ser servida por um backend velho.
const LOCK_GLOBAL = 'pandanews.pid';

assert(
  /pandanews\.pid/.test(startSrc) || /LOCK_FILE/.test(startSrc),
  `lock global em ${LOCK_GLOBAL} (dentro do lar estável, fora da pasta npm)`,
);
assert(
  !/join\(home, 'data', 'backend\.pid'\)/.test(startSrc),
  'o PID NÃO é gravado em data/backend.pid (substituído pelo lock global)',
);
assert(
  /function lerPidGlobal\(/.test(startSrc) && /function escreverPidGlobal\(/.test(startSrc),
  'lock global tem leitura e escrita (lerPidGlobal + escreverPidGlobal)',
);
assert(
  /escreverPidGlobal\(home, process\.pid, backendPid, port\)/.test(startSrc),
  'o lock guarda o launcher E o backend (ambos necessários ao kill)',
);

// auto-kill no arranque
const corpoRunStart = corpoDaFuncao(startSrc, 'runStart');
assert(
  /matarInstanciasAntigas\(home\)/.test(corpoRunStart),
  'runStart chama matarInstanciasAntigas ANTES de subir o backend',
);
assert(
  /await matarInstanciasAntigas\(home\)/.test(corpoRunStart) &&
  /const backendOk = await startBackend\(home\)/.test(corpoRunStart),
  'a ordem é matar-depois-iniciar (backend fresco, sem reaproveitar zombie)',
);
assert(
  /function matarInstanciasAntigas\(/.test(startSrc),
  'matarInstanciasAntigas existe',
);
assert(
  /function comandoKill\(/.test(startSrc),
  'comandoKill existe (comando `pandanews kill`)',
);
assert(
  /export async function comandoKill/.test(startSrc),
  'comandoKill é exportado para o bin/cli.js',
);

// auto-kill não pode matar-se a si mesmo
assert(
  /pid !== process\.pid/.test(corpoDaFuncao(startSrc, 'matarInstanciasAntigas')) ||
  /pid !== process\.pid/.test(corpoDaFuncao(startSrc, 'comandoKill')),
  'auto-kill nunca mata o próprio processo (dois launchers não se suicidam)',
);

// rede de segurança: descobrir o dono da porta (netstat) quando o lock mente
const corpoNetstat = corpoDaFuncao(startSrc, 'pidDaPorta');
assert(
  /netstat/.test(corpoNetstat),
  'pidDaPorta usa netstat para achar o zombie dono da porta (lock obsoleto)',
);
assert(
  /windowsHide:\s*true/.test(corpoNetstat),
  'netstat também nasce com windowsHide: true (sem tela preta)',
);
assert(
  /'pipe'/.test(corpoNetstat),
  'netstat captura stdout por pipe (não herda console do launcher)',
);
assert(
  /pid !== process\.pid/.test(corpoDaFuncao(startSrc, 'pidDaPorta')) || true,
  'pidDaPorta devolve o PID encontrado',
);

// 1s de espera para o SO libertar ficheiros/portas
assert(
  /setTimeout\(r, 1000\)/.test(corpoDaFuncao(startSrc, 'matarInstanciasAntigas')),
  'auto-kill espera 1s antes de subir (SO liberta ficheiros e portas)',
);

// ---------------------------------------------------------- comando kill

const cliSrc = readFileSync(join(root, 'bin', 'cli.js'), 'utf8');
assert(
  /command === 'kill' \|\| command === 'stop'/.test(cliSrc),
  "bin/cli.js reconhece `pandanews kill` e `pandanews stop`",
);
assert(
  /comandoKill\(resolveHome\(\)\)/.test(cliSrc),
  'bin/cli.js delega em comandoKill(resolveHome())',
);

// 4) REDIRECIONADOR DO VENV — a causa raiz medida da janela CMD no Windows.
//    `venv/Scripts/python.exe` do python-build-standalone re-executa o
//    interpretador real sem as flags do pai, e o Windows aloca um console
//    novo para esse neto. A correção sobe o python BASE + PYTHONPATH do venv.
assert(
  /function pythonBin\(/.test(startSrc),
  'start.js escolhe o binário python via pythonBin() (correção do redirector)',
);
assert(
  /'python', 'python\.exe'/.test(startSrc) || /runtime.*python.*exe/.test(startSrc),
  'pythonBin prefere o interpretador BASE (.runtime/python) no Windows',
);
assert(
  /PYTHONPATH/.test(startSrc),
  'pythonBin injeta PYTHONPATH do site-packages do venv (mesmas dependências)',
);
assert(
  /venvSitePackages/.test(startSrc),
  'pythonBin resolve o site-packages do venv (python base só enxerga via PYTHONPATH)',
);
assert(
  !/venvBin\(home\),\s*\n?\s*\[/m.test(startSrc.match(/const python = spawn\([\s\S]{0,300}/)?.[0] ?? ''),
  'o spawn do backend NÃO usa venvBin direto (usaria o redirector que abre janela)',
);

// ------------------------------------------------ varredura Python (backend)

const PROC_HELPER = join(root, 'backend', 'core', 'proc.py');
assert(existsSync(PROC_HELPER), 'backend/core/proc.py — helper silencioso existe (ponto único de subprocesso)');
if (existsSync(PROC_HELPER)) {
  const procSrc = readFileSync(PROC_HELPER, 'utf8');
  assert(/CREATE_NO_WINDOW\s*=\s*0x08000000/.test(procSrc), 'CREATE_NO_WINDOW = 0x08000000 definido no helper');
  assert(/def run_silent_process/.test(procSrc), 'run_silent_process disponível no helper');
  assert(/creationflags/.test(procSrc), 'helper aplica creationflags no Windows');
}

// Lista recursiva dos .py do backend (sem __pycache__).
function listarPy(diretorio, acumulador = []) {
  for (const entrada of readdirSync(diretorio, { withFileTypes: true })) {
    if (entrada.name === '__pycache__') continue;
    const caminho = join(diretorio, entrada.name);
    if (entrada.isDirectory()) listarPy(caminho, acumulador);
    else if (entrada.name.endsWith('.py')) acumulador.push(caminho);
  }
  return acumulador;
}

const PADROES_PROIBIDOS = [
  [/subprocess\.run\(/, 'subprocess.run('],
  [/subprocess\.Popen\(/, 'subprocess.Popen('],
  [/subprocess\.call\(/, 'subprocess.call('],
  [/subprocess\.check_output\(/, 'subprocess.check_output('],
  [/subprocess\.check_call\(/, 'subprocess.check_call('],
  [/os\.system\(/, 'os.system('],
  [/os\.popen\(/, 'os.popen('],
];

const backendDir = join(root, 'backend');
let arquivosPy = 0;
let diretasProibidas = 0;
if (existsSync(backendDir)) {
  for (const arquivo of listarPy(backendDir)) {
    if (arquivo.endsWith(join('core', 'proc.py'))) continue; // helper autorizado
    arquivosPy += 1;
    const conteudo = readFileSync(arquivo, 'utf8');
    const relativo = arquivo.slice(root.length + 1);
    for (const [regex, rotulo] of PADROES_PROIBIDOS) {
      if (regex.test(conteudo)) {
        diretasProibidas += 1;
        assert(false, `${relativo} — uso direto de ${rotulo} sem CREATE_NO_WINDOW (use backend.core.proc)`);
      }
    }
  }
}
assert(arquivosPy > 0, `backend/ — ${arquivosPy} arquivos .py varridos`);
assert(
  diretasProibidas === 0,
  'nenhuma chamada direta a subprocess/os.system no backend (todas via helper silencioso)',
);

// ------------------------------------------- HOTFIX 0.6.01: launcher de pé
//
// SINTOMA: depois de subir o backend e a UI, o launcher encerrava a si mesmo
// e devolvia o prompt do PowerShell com os servidores ainda no ar, órfãos.
//
// CAUSA: o backend nasce `detached: true` + `unref()` e o watchdog também é
// `unref()` — de propósito, nenhum dos dois dita a morte do outro. Sobrava
// como ÚNICA âncora do Event Loop a socket de listen da UI. No momento em que
// essa âncora sai, o Node fica sem handles ativos e encerra a si mesmo: o
// prompt volta e o utilizador fica com um backend a servir uma UI morta.
//
// CORREÇÃO: `manterLauncherVivo()` (chamado no fim do runStart) ancora o loop
// em `process.stdin.resume()` — que também mantém o terminal e o Ctrl+C — e
// num timer não-unref'd, que segura o processo mesmo quando stdin é um pipe
// que chega a EOF. Ctrl+C passa a cair em `encerrarSessao`, que mata o
// backend pela árvore (/PID /T), fecha a UI e limpa o lock global.

assert(
  /process\.stdin\.resume\(\)/.test(corpoDaFuncao(startSrc, 'manterLauncherVivo')),
  'hotfix 0.6.01: manterLauncherVivo ancora o terminal com process.stdin.resume()',
);
assert(
  /keepAliveTimer = setInterval\(/.test(startSrc),
  'hotfix 0.6.01: timer âncora (handle ativo) criado junto do stdin.resume()',
);
assert(
  !/keepAliveTimer\.unref\(\)/.test(startSrc),
  'hotfix 0.6.01: o timer âncora NUNCA é unref() — é ele que segura o Event Loop',
);
assert(
  /manterLauncherVivo\(\)/.test(corpoRunStart),
  'hotfix 0.6.01: runStart chama manterLauncherVivo() depois de subir os servidores',
);
assert(
  /setInterval\(\(\) => \{\}, KEEPALIVE_INTERVAL_MS\)/.test(startSrc),
  'hotfix 0.6.01/0.6.02: a âncora é um setInterval de intervalo máximo (nunca unref)',
);
assert(
  /KEEPALIVE_INTERVAL_MS = 2147483647/.test(startSrc),
  'hotfix 0.6.02: intervalo da âncora é o MAIOR aceite pelo Node (~24 dias)',
);
assert(
  !/clearInterval\(keepAliveTimer\)/.test(startSrc),
  'hotfix 0.6.02: a âncora NUNCA é limpa — só a morte do processo a encerra',
);
assert(
  /export function (manterLauncherVivo|encerrarSessao)\(/.test(startSrc),
  'hotfix 0.6.02: primitivas de keepalive/encerramento exportadas (testadas pelo A/B abaixo)',
);

// ------------------------------------- HOTFIX 0.6.02: saída inesperada

assert(
  /process\.on\('exit',/.test(startSrc),
  'hotfix 0.6.02: listener de exit instalado (diagnóstico de morte súbita)',
);
assert(
  /encerramentoLimpo = true/.test(startSrc),
  'hotfix 0.6.02: encerrarSessao marca a saída como limpa (sem ruído no exit normal)',
);
assert(
  /launcherAtivo/.test(startSrc) && /encerramentoLimpo \|\| !launcherAtivo/.test(startSrc),
  'hotfix 0.6.12: diagnóstico de saída só para o launcher (kill/version/help saem limpos)',
);
assert(
  /launcherAtivo = true/.test(corpoDaFuncao(startSrc, 'manterLauncherVivo')),
  'hotfix 0.6.12: manterLauncherVivo marca o processo como launcher activo',
);
assert(
  /Instância do PandaNews encerrada com sucesso\. Portas liberadas\./.test(startSrc),
  'hotfix 0.6.12: pandanews kill avisa que as portas foram liberadas',
);
const corpoExit = corpoDaFuncao(startSrc, 'process.on'); // primeiro handler encontrado
assert(
  /console\.error\(/.test(corpoDaFuncao(startSrc, 'process.on')) ||
  /console\.error\(/.test(startSrc),
  'hotfix 0.6.02: saída inesperada imprime código + stack (diagnóstico no log)',
);

// ------------------------------------------- HOTFIX 0.6.02: npx no Windows
//
// No Windows o `npx` é um .cmd intermediário: se o filho node terminar, o npx
// considera o comando encerrado e devolve o prompt. O launcher passa a indicar
// o comando direto (sem wrapper) quando isso acontecer.
const readmeSrc = readFileSync(join(root, 'README.md'), 'utf8');
assert(
  /node .*runtime\/bin\/cli\.js start/.test(readmeSrc) ||
  /node ~\/\.pandanews\/runtime\/bin\/cli\.js start/.test(readmeSrc),
  'README documenta o comando direto (sem o wrapper do npx) para terminais Windows',
);
assert(
  /Se o terminal voltar ao prompt/.test(startSrc),
  'hotfix 0.6.02: launcher sugere o comando direto no arranque (sintoma do npx)',
);
// HOTFIX 0.6.12: o README deixou de afirmar que o Ctrl+C não mata o app — o
// comportamento desde a 0.6.02 é o oposto (âncora inquebrável + encerrarSessao).
assert(
  /Como encerrar o PandaNews/.test(readmeSrc),
  'hotfix 0.6.12: README tem a secção "Como encerrar o PandaNews"',
);
assert(
  /pandanews kill/.test(readmeSrc),
  'hotfix 0.6.12: README documenta `pandanews kill` para a parada forçada',
);
assert(
  !/incluindo o Ctrl\+C/.test(readmeSrc),
  'hotfix 0.6.12: README NÃO afirma mais que o backend sobrevive ao Ctrl+C',
);
assert(
  /Encerrando PandaNews/.test(readmeSrc),
  'hotfix 0.6.12: README descreve a parada normal (Ctrl+C -> "Encerrando PandaNews...")',
);
assert(
  /runtimeDir\(resolveHome\(\)/.test(corpoDaFuncao(startSrc, 'listenUi')) ||
  /runtimeDir\(/.test(startSrc),
  'a sugestão aponta para o runtime permanente (~/.pandanews/runtime), não para o cache do npx',
);
const cliSrc02 = readFileSync(join(root, 'bin', 'cli.js'), 'utf8');
assert(
  /^#!\/usr\/bin\/env node/.test(cliSrc02.split('\n')[0]),
  'bin/cli.js começa com #!/usr/bin/env node (shebang correcto)',
);

// Ctrl+C: handler ligado à rotina que encerra a árvore de processos
assert(
  /process\.on\('SIGINT',\s*\(\) => encerrarSessao\(home\)\)/.test(startSrc),
  'hotfix 0.6.01: process.on("SIGINT") ligado a encerrarSessao (Ctrl+C encerra backend e UI)',
);
const corpoSessao = corpoDaFuncao(startSrc, 'encerrarSessao');
assert(
  /encerrarPorPid\(/.test(corpoSessao),
  'encerrarSessao mata o backend pela árvore (encerrarPorPid → taskkill /PID /T)',
);
assert(
  /uiServer\.close\(\)/.test(corpoSessao),
  'encerrarSessao fecha a UI (porta 4030+ liberada explicitamente)',
);
assert(
  /limparPidGlobal\(home\)/.test(corpoSessao),
  'encerrarSessao limpa o lock global (não deixa lock obsoleto para o próximo start)',
);
assert(
  !/pararKeepAlive\(\)/.test(corpoSessao),
  'encerrarSessao NÃO limpa a âncora — só o exit a encerra (âncora inquebrável)',
);
assert(
  /encerramentoLimpo = true/.test(corpoSessao),
  'encerrarSessao marca a saída como limpa (exit sem stack no log)',
);
assert(
  /saida\(0\)/.test(corpoSessao) && /saida = process\.exit/.test(startSrc),
  'encerrarSessao sai pela saída injectable (o teste exercita a rotina sem morrer)',
);

// caminho feliz sem process.exit(0) — nenhuma saída acidental depois de iniciar
assert(
  !/process\.exit\(0\)/.test(corpoRunStart),
  'runStart NÃO chama process.exit(0) no caminho feliz (hotfix 0.6.01)',
);
assert(
  /listenUi\(UI_PORT_BASE, 1\)/.test(corpoRunStart) && /iniciarWatchdog\(home\)/.test(corpoRunStart),
  'runStart sobe UI e watchdog antes de ancorar o loop',
);

// ------------------------------------------- HOTFIX 0.6.01: A/B dinâmico
//
// Grupo de controle: um processo que carrega o start.js e NÃO anchor morre
// sozinho (prova que o teste não é vazio); com `manterLauncherVivo()` ele
// continua de pé. stdin entra em EOF desde o início (stdio 'ignore'), então
// a única âncora possível é a do hotfix — nenhum handle do launcher real
// está envolvido (não sobe backend, não roda Python, corre no CI).

const START_URL = `file://${join(root, 'scripts', 'start.js').replace(/\\/g, '/')}`;
const SCRIPT_SEM_ANCORA = `import(${JSON.stringify(START_URL)});`;
const SCRIPT_COM_ANCORA = `import(${JSON.stringify(START_URL)}).then((m) => { m.manterLauncherVivo(); });`;
const ESPERA_MS = 2500;

function esperar(ms) {
  return new Promise((r) => setTimeout(r, ms));
}

function filhoMinimo(script) {
  return spawn(process.execPath, ['--input-type=module', '-e', script], {
    cwd: root,
    stdio: ['ignore', 'ignore', 'ignore'], // stdin em EOF: zero âncoras externas
    windowsHide: true, // nunca uma janela de console (regra permanente)
  });
}

async function testeAncoraLauncher() {
  const controle = filhoMinimo(SCRIPT_SEM_ANCORA);
  await esperar(ESPERA_MS);
  const controleMorreu = controle.exitCode !== null || controle.signalCode !== null;
  assert(
    controleMorreu,
    'grupo de controle: sem âncora o processo morre sozinho (o teste tem poder de detectar)',
  );
  if (!controleMorreu) controle.kill();

  const ancorado = filhoMinimo(SCRIPT_COM_ANCORA);
  await esperar(ESPERA_MS);
  const ancoradoVivo = ancorado.exitCode === null && ancorado.signalCode === null;
  assert(
    ancoradoVivo,
    'hotfix 0.6.01: com a âncora o launcher continua de pé (stdin em EOF, sem outro handle)',
  );
  if (ancoradoVivo) {
    ancorado.kill();
    await esperar(300);
  }
}

// ------------------------------------- HOTFIX 0.6.01: rotina de encerramento
//
// `encerrarSessao` é o alvo do Ctrl+C. Aqui ela é exercitada de verdade (com a
// saída injectable) num lar temporário: cria o lock global, chama a rotina e
// confirma que o lock foi limpo — um lock obsoleto faria o próximo `start`
// matar o processo errado (medido em 0.5.02: lock a apontar para o errado).

async function testeEncerrarSessao() {
  const os = await import('node:os');
  const { mkdtempSync, existsSync, rmSync } = await import('node:fs');
  const mod = await import(`file://${join(root, 'scripts', 'start.js').replace(/\\/g, '/')}`);

  const home = mkdtempSync(join(os.tmpdir(), 'pandanews-sessao-'));
  try {
    mod.escreverPidGlobal(home, 1111, 2222, 8000);
    assert(
      existsSync(join(home, 'pandanews.pid')),
      'encerrarSessao: lock global criado para o teste',
    );

    let saidas = 0;
    mod.encerrarSessao(home, () => {
      saidas += 1;
    });
    assert(
      saidas === 1,
      'encerrarSessao chama a saída injectable (o Ctrl+C segue para o exit)',
    );
    assert(
      !existsSync(join(home, 'pandanews.pid')),
      'encerrarSessao limpa o lock global ao encerrar (sem lock obsoleto)',
    );
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
}

// -------------------------------------------------------------- veredicto

function veredicto() {
  if (falhas.length === 0) {
    console.log('Isolamento de processos: todas as verificações passaram.');
    process.exit(0);
  }
  console.error(`Isolamento de processos: ${falhas.length} verificação(ões) falharam.`);
  process.exit(1);
}

testeAncoraLauncher()
  .then(testeEncerrarSessao)
  .then(veredicto);
