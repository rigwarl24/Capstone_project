// ===== Config =====
// Local start: the site is on port 5500, the API on 8000 and the real-time engine on 8002.
// Online demo: everything has the same address (see online/gateway.py).
const LOCAL = location.port === '5500';
const API_URL = LOCAL ? `${location.protocol}//${location.hostname}:8000` : location.origin;
const WS_URL = (LOCAL ? `${location.protocol}//${location.hostname}:8002` : location.origin).replace(/^http/, 'ws') + '/ws';

// ===== Ranks =====
const RANKS = [
  { name: 'Bronze', min: 0, cls: 'bg-orange-500/10 text-orange-600 ring-orange-500/20 dark:text-orange-400' },
  { name: 'Silver', min: 1200, cls: 'bg-slate-500/10 text-slate-600 ring-slate-500/20 dark:text-slate-300' },
  { name: 'Gold', min: 1500, cls: 'bg-yellow-500/10 text-yellow-700 ring-yellow-500/20 dark:text-yellow-400' },
  { name: 'Diamond', min: 1800, cls: 'bg-cyan-500/10 text-cyan-700 ring-cyan-500/20 dark:text-cyan-400' },
];
const rankInfo = e => [...RANKS].reverse().find(r => e >= r.min);
const rankOf = e => rankInfo(e).name;
const rankBadge = e => { const r = rankInfo(e); return `<span class="inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ring-inset ${r.cls}">${r.name}</span>`; };

// ===== Session =====
// Only a user with a token is logged in.
const getUser = () => localStorage.getItem('cr_token') ? JSON.parse(localStorage.getItem('cr_user') || 'null') : null;
function saveUser(account) {
  const user = { ...account, elo: account.elo_rating };
  localStorage.setItem('cr_user', JSON.stringify(user));
  return user;
}
function clearSession() {
  localStorage.removeItem('cr_user');
  localStorage.removeItem('cr_token');
}

// ===== Game modes =====
const MODES = {
  speed_duel: { name: 'Speed Duel', hint: 'Write the solution first.' },
  bug_hunt: { name: 'Bug Hunt', hint: 'Find and fix the bug first.' },
  optimization: { name: 'Optimization Battle', hint: 'Write the fastest correct code.' },
};
const getMode = () => { const m = localStorage.getItem('cr_mode'); return MODES[m] ? m : 'speed_duel'; };
const arenaUrl = mode => `arena.html?game_mode=${mode}`;
const goToMatch = (mode = getMode()) => { location.href = getUser() ? arenaUrl(mode) : 'login.html'; };

// Draws the mode buttons inside every element with the data-mode-picker attribute.
function renderModePickers() {
  document.querySelectorAll('[data-mode-picker]').forEach(box => {
    box.setAttribute('role', 'radiogroup');
    box.setAttribute('aria-label', 'Game mode');
    box.innerHTML = Object.entries(MODES).map(([id, m]) => {
      const on = id === getMode();
      const look = on ? 'border-indigo-500 bg-indigo-500/10 text-indigo-600 dark:text-indigo-300'
        : 'border-slate-300 text-slate-600 hover:border-indigo-400 dark:border-slate-700 dark:text-slate-300';
      return `<button type="button" role="radio" aria-checked="${on}" data-mode="${id}" title="${m.hint}"
        class="rounded-lg border px-4 py-2 text-sm font-semibold transition focus:outline-none focus:ring-2 focus:ring-indigo-500/40 ${look}">${m.name}</button>`;
    }).join('');
    box.querySelectorAll('button').forEach(b => b.onclick = () => {
      localStorage.setItem('cr_mode', b.dataset.mode);
      renderModePickers();
    });
  });
}
document.addEventListener('DOMContentLoaded', renderModePickers);

const isDark = () => document.documentElement.classList.contains('dark');

function applyTheme(t) {
  document.documentElement.classList.toggle('dark', t === 'dark');
  localStorage.setItem('cr_theme', t);
  window.dispatchEvent(new Event('themechange'));
}
applyTheme(localStorage.getItem('cr_theme') || 'dark');

// ===== API =====
async function http(path, opts = {}) {
  const token = localStorage.getItem('cr_token');
  let r;
  try {
    r = await fetch(API_URL + path, { ...opts, headers: { ...(token && { Authorization: 'Bearer ' + token }), ...opts.headers } });
  } catch {
    throw new Error('The server is not available. Please try again later.');
  }
  const body = await r.json().catch(() => ({}));
  if (!r.ok) {
    // FastAPI sends a list of problems when a form field is not valid
    const detail = Array.isArray(body.detail) ? body.detail.map(d => d.msg).join('. ') : body.detail;
    throw Object.assign(new Error(detail || 'Server error'), { status: r.status });
  }
  return body;
}

const api = {
  async register(username, email, password) {
    await http('/api/auth/register', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, email, password }),
    });
    return api.login(username, password);
  },
  async login(username, password) {
    const { access_token } = await http('/api/auth/login', { method: 'POST', body: new URLSearchParams({ username, password }) });
    localStorage.setItem('cr_token', access_token);
    return api.me();
  },
  // Fresh account data. An expired token ends the session.
  async me() {
    try {
      return saveUser(await http('/api/auth/me'));
    } catch (e) {
      if (e.status === 401) clearSession();
      throw e;
    }
  },
  leaderboard: () => http('/api/leaderboard?limit=100'),
  history: username => http(`/api/users/${encodeURIComponent(username)}/matches`),
};

// ===== Shared navigation bar and footer =====
document.addEventListener('DOMContentLoaded', () => {
  const nav = document.getElementById('nav');
  if (nav) {
    const u = getUser();
    const link = 'text-sm font-medium text-slate-600 hover:text-slate-900 dark:text-slate-300 dark:hover:text-white';
    nav.className = 'sticky top-0 z-40 border-b border-slate-200 bg-white/80 backdrop-blur dark:border-slate-800 dark:bg-slate-950/80';
    nav.innerHTML = `
    <div class="mx-auto flex max-w-7xl items-center justify-between gap-3 px-4 py-3 sm:px-6">
      <a href="index.html" aria-label="CodeRace" class="flex shrink-0 items-center gap-2 text-lg font-bold tracking-tight">
        <span class="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-600 font-mono text-sm text-white">&lt;/&gt;</span><span class="hidden sm:inline">CodeRace</span>
      </a>
      <nav class="flex min-w-0 items-center gap-3 sm:gap-5">
        <a href="leaderboard.html" class="${link}">Leaderboard</a>
        ${u ? `<a href="profile.html" class="${link} truncate">${u.username}</a>
               <button id="logout" class="${link} shrink-0">Log out</button>`
            : `<a href="login.html" class="${link}">Log in</a>
               <a href="register.html" class="btn-primary !py-1.5">Sign up</a>`}
        <button id="themeBtn" aria-label="Toggle theme" class="shrink-0 rounded-lg border border-slate-300 p-2 text-slate-600 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800">
          <svg class="h-4 w-4" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg>
        </button>
      </nav>
    </div>`;
    document.getElementById('themeBtn').onclick = () => applyTheme(isDark() ? 'light' : 'dark');
    const lo = document.getElementById('logout');
    if (lo) lo.onclick = () => { clearSession(); location.href = 'index.html'; };
  }
  const f = document.getElementById('footer');
  if (f) {
    f.className = 'mt-24 border-t border-slate-200 dark:border-slate-800';
    f.innerHTML = `<div class="mx-auto flex max-w-7xl flex-col items-center justify-between gap-2 px-4 py-8 text-sm text-slate-500 sm:flex-row sm:px-6">
      <span>© 2026 CodeRace · Capstone Project, Fall 2026–2027</span>
      <span>Real-time coding duels</span></div>`;
  }
});
