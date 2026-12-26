// Arena page: editor, problem, tests and result window.
// The match itself is controlled by the server; realtime.js calls the functions in window.arena.
const $ = id => document.getElementById(id);

const me = getUser();
if (!me) {
  location.replace('login.html');
  throw new Error('Not logged in');
}
$('me').textContent = me.username;
$('meElo').textContent = me.elo + ' Elo';
$('meAv').textContent = me.username[0].toUpperCase();

let editor;
let ended = false;
let tests = []; // one item per test: { hidden, state: 'pending' | 'pass' | 'fail' }

// ----- Monaco editor -----
let editorReady;
const whenEditorReady = new Promise(resolve => { editorReady = resolve; });
require.config({ paths: { vs: 'https://cdn.jsdelivr.net/npm/monaco-editor@0.45.0/min/vs' } });
require(['vs/editor/editor.main'], () => {
  editor = monaco.editor.create($('editor'), {
    value: '', language: 'python', theme: isDark() ? 'vs-dark' : 'vs',
    automaticLayout: true, fontSize: 14, fontFamily: 'JetBrains Mono, monospace', tabSize: 4, insertSpaces: true,
    lineNumbers: 'on', autoIndent: 'full', minimap: { enabled: false }, scrollBeyondLastLine: false, padding: { top: 12 },
  });
  editor.onDidChangeModelContent(() => window.arena.onTyping && window.arena.onTyping(editor.getValue()));
  editorReady();
});
window.addEventListener('themechange', () => window.monaco && monaco.editor.setTheme(isDark() ? 'vs-dark' : 'vs'));
$('fontSize').onchange = e => editor && editor.updateOptions({ fontSize: +e.target.value });

// ----- Helpers -----
// Shows a JSON value the way Python writes it.
function py(value) {
  if (value === null || value === undefined) return 'None';
  if (value === true) return 'True';
  if (value === false) return 'False';
  if (Array.isArray(value)) return '[' + value.map(py).join(', ') + ']';
  if (typeof value === 'object') return '{' + Object.entries(value).map(([k, v]) => `${py(k)}: ${py(v)}`).join(', ') + '}';
  return JSON.stringify(value);
}
const callText = (name, input) => `${name}(${(input || []).map(py).join(', ')})`;

function log(text, type = 'info') {
  const line = document.createElement('div');
  line.className = 'whitespace-pre-wrap break-words ' + { ok: 'text-green-400', err: 'text-red-400', info: 'text-slate-300' }[type];
  line.textContent = '$ ' + text;
  $('console').appendChild(line);
  $('console').parentElement.scrollTop = $('console').parentElement.scrollHeight;
}

function renderTests() {
  const icon = {
    pass: '<svg aria-label="Passed" class="h-4 w-4 text-green-500" fill="none" stroke="currentColor" stroke-width="2.5" viewBox="0 0 24 24"><path d="M5 13l4 4L19 7"/></svg>',
    fail: '<svg aria-label="Failed" class="h-4 w-4 text-red-500" fill="none" stroke="currentColor" stroke-width="2.5" viewBox="0 0 24 24"><path d="M6 6l12 12M18 6 6 18"/></svg>',
    pending: '<span class="block h-2 w-2 rounded-full bg-slate-300 dark:bg-slate-600"></span>',
  };
  $('tests').innerHTML = tests.map((t, i) => `<li class="flex items-center justify-between rounded-lg border border-slate-200 px-3 py-2 dark:border-slate-800">
    <span>Test ${i + 1} <span class="ml-1 text-xs text-slate-500">${t.hidden ? 'Hidden' : 'Visible'}</span></span>${icon[t.state]}</li>`).join('');
}

function setBar(who, passed, total = tests.length) {
  $(who + 'Bar').style.width = (total ? passed / total * 100 : 0) + '%';
  $(who + 'Txt').textContent = `${passed} / ${total}`;
}

// Problem texts mark code with `backticks`.
function setText(element, text) {
  element.replaceChildren(...text.split('`').map((part, i) => {
    if (i % 2 === 0) return document.createTextNode(part);
    const code = document.createElement('code');
    code.className = 'rounded bg-slate-100 px-1 font-mono text-xs dark:bg-slate-800';
    code.textContent = part;
    return code;
  }));
}

const LEVELS = {
  Easy: 'bg-green-500/10 text-green-600 ring-green-500/20 dark:text-green-400',
  Medium: 'bg-yellow-500/10 text-yellow-700 ring-yellow-500/20 dark:text-yellow-400',
  Hard: 'bg-red-500/10 text-red-600 ring-red-500/20 dark:text-red-400',
};

let functionName = 'solution';

// ----- Functions used by realtime.js -----
window.arena = {
  log,
  getCode: () => editor ? editor.getValue() : '',
  onTyping: null, // called with the code after every change

  setProblem(problem, savedCode) {
    functionName = problem.function_name;
    $('pTitle').textContent = problem.title;
    $('pLevel').textContent = problem.difficulty;
    $('pLevel').className = 'rounded-full px-2 py-0.5 text-xs font-semibold ring-1 ring-inset ' + (LEVELS[problem.difficulty] || '');
    setText($('pText'), problem.description);
    const visible = problem.visible_tests || [];
    $('pExamples').textContent = visible.map(t => `${callText(functionName, t.input)}\n# returns ${py(t.expected)}`).join('\n\n');
    $('pLimits').textContent = `Time limit: ${(problem.time_limit_ms / 1000).toFixed(1)} s · Memory: ${problem.memory_limit_mb} MB`;
    tests = Array.from({ length: problem.total_tests || visible.length }, (_, i) => ({ hidden: i >= visible.length, state: 'pending' }));
    renderTests(); setBar('my', 0); setBar('opp', 0);
    whenEditorReady.then(() => editor.setValue(savedCode ?? problem.starter_code));
  },

  setOpponent(opponent) {
    $('opp').textContent = opponent.username;
    $('oppAv').textContent = opponent.username[0].toUpperCase();
    $('oppElo').textContent = Number.isFinite(opponent.elo) ? opponent.elo + ' Elo' : '';
  },

  setTimer(seconds) {
    const left = Math.max(0, Math.ceil(seconds));
    $('timer').textContent = String(Math.floor(left / 60)).padStart(2, '0') + ':' + String(left % 60).padStart(2, '0');
    $('timer').classList.toggle('text-red-500', left <= 60);
  },

  // The window over the arena before a match. waiting(null) closes it.
  waiting(title, text = '', { canCancel = true, link = null } = {}) {
    $('waiting').classList.toggle('hidden', title === null);
    $('waiting').classList.toggle('flex', title !== null);
    if (title === null) return;
    $('wTitle').textContent = title;
    $('wText').textContent = text;
    $('wCancel').classList.toggle('hidden', !canCancel);
    $('wLink').classList.toggle('hidden', !link);
    if (link) { $('wLink').textContent = link.text; $('wLink').href = link.href; }
  },

  // result comes from the sandbox: { verdict, message, passed, total, error, results }
  onTestResult(result, scope) {
    (result.results || []).forEach((r, i) => {
      if (tests[i]) tests[i].state = r.status === 'accepted' ? 'pass' : r.status === 'not_run' ? 'pending' : 'fail';
    });
    renderTests();
    if (scope === 'all' && result.total) setBar('my', result.passed);
    const count = result.total ? ` (${result.passed} / ${result.total} ${scope === 'visible' ? 'visible ' : ''}tests passed)` : '';
    log(result.message + count, result.verdict === 'accepted' ? 'ok' : 'err');
    if (result.error) log(`${result.error.line ? `Line ${result.error.line}: ` : ''}${result.error.type}: ${result.error.message || ''}`, 'err');
    (result.results || []).forEach((r, i) => {
      if (r.stdout) log(`Test ${i + 1} printed:\n${r.stdout.trimEnd()}`);
      if (r.hidden || r.status === 'accepted' || r.status === 'not_run') return;
      const got = r.error ? `${r.error.line ? `line ${r.error.line}, ` : ''}${r.error.type}: ${r.error.message || ''}` : 'output' in r ? py(r.output) : r.status.replaceAll('_', ' ');
      log(`Test ${i + 1}: ${callText(functionName, r.input)}\n  expected ${py(r.expected)}\n  got      ${got}`, 'err');
    });
  },

  onOpponentUpdate(passed, total) { setBar('opp', passed, total || tests.length); },

  // outcome: 'win' | 'loss' | 'draw'
  onMatchEnd(outcome, text) {
    if (ended) return;
    ended = true;
    const [title, color] = { win: ['Victory', 'text-green-500'], loss: ['Defeat', 'text-red-500'], draw: ['Draw', 'text-slate-400'] }[outcome];
    $('mTitle').textContent = title;
    $('mTitle').className = 'text-3xl font-extrabold tracking-tight ' + color;
    $('mText').textContent = text;
    $('confirm').classList.replace('flex', 'hidden');
    $('modal').classList.replace('hidden', 'flex');
  },

  onRating({ elo_before: before, elo_change: change, elo }) {
    $('mElo').textContent = `${before} → ${elo}  (${change > 0 ? '+' : ''}${change})`;
    $('meElo').textContent = elo + ' Elo';
  },
};

$('forfeitBtn').onclick = () => $('confirm').classList.replace('hidden', 'flex');
$('cancelF').onclick = () => $('confirm').classList.replace('flex', 'hidden');
