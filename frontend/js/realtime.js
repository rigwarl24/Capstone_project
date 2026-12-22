// Connexion à l'arène temps réel après l'initialisation des hooks de arena.js.
(() => {
  if (!window.arena) {
    console.error('realtime.js doit être chargé après arena.js.');
    return;
  }

  const TOTAL_TESTS = 10;
  const VISIBLE_TESTS = 5;
  const token = localStorage.getItem('cr_token');
  const requestedMode = new URLSearchParams(location.search).get('game_mode');
  const modes = ['speed_duel', 'bug_hunt', 'optimization'];
  const gameMode = modes.includes(requestedMode) ? requestedMode : 'speed_duel';
  const me = typeof getUser === 'function' ? getUser() : null;
  const socketUrl = `${location.protocol === 'https:' ? 'wss:' : 'ws:'}//${location.hostname}:8002/ws?token=${encodeURIComponent(token || '')}`;

  let socket;
  let retryTimer;
  let retryDelay = 1000;
  let matchId = null;
  let matchEnded = false;
  let matchStarted = false;
  let lastPulseAt = 0;
  let pendingProblem;

  const status = document.getElementById('oppStatus');
  const timer = document.getElementById('timer');
  const submitButton = document.getElementById('submitBtn');
  const runButton = document.getElementById('runBtn');

  function log(message) {
    const consoleBox = document.getElementById('console');
    if (!consoleBox) return;
    const line = document.createElement('div');
    line.className = 'text-slate-300';
    line.textContent = `$ ${message}`;
    consoleBox.appendChild(line);
    consoleBox.parentElement.scrollTop = consoleBox.parentElement.scrollHeight;
  }

  function setStatus(message) {
    if (status) status.textContent = message;
  }

  function setTimer(seconds) {
    if (!timer || !Number.isFinite(seconds)) return;
    const remaining = Math.max(0, Math.ceil(seconds));
    timer.textContent = `${String(Math.floor(remaining / 60)).padStart(2, '0')}:${String(remaining % 60).padStart(2, '0')}`;
  }

  function send(type, data) {
    if (!socket || socket.readyState !== WebSocket.OPEN) {
      log('La connexion temps réel est indisponible.');
      return false;
    }
    socket.send(JSON.stringify({ type, data }));
    return true;
  }

  function applyProblem() {
    if (!pendingProblem) return;
    if (typeof editor === 'undefined' || !editor) {
      window.setTimeout(applyProblem, 100);
      return;
    }

    const problem = pendingProblem;
    pendingProblem = null;
    if (typeof problem.starter_code === 'string') editor.setValue(problem.starter_code);

    const title = document.querySelector('main > section h1');
    const description = document.querySelector('main > section > p');
    if (title && typeof problem.title === 'string') title.textContent = problem.title;
    if (description && typeof problem.description === 'string') description.textContent = problem.description;
  }

  function showOpponent(data) {
    const name = document.getElementById('opp');
    const elo = document.getElementById('oppElo');
    if (name && typeof data.username === 'string') name.textContent = data.username;
    if (elo && Number.isFinite(data.elo)) elo.textContent = `${data.elo} Elo`;
    const avatar = document.querySelector('header + div [class*="bg-rose-600"]');
    if (avatar && typeof data.username === 'string') avatar.textContent = data.username[0].toUpperCase();
  }

  function formatResult(data) {
    const message = typeof data.message === 'string' ? data.message : data.verdict;
    if (data.verdict === 'accepted') {
      if (gameMode === 'optimization') {
        window.arena.onTestResult({
          passed: VISIBLE_TESTS,
          scope: 'visible',
          message: message || 'Solution acceptée. En attente de la fin du duel.',
        });
      } else {
        window.arena.onTestResult({
          passed: TOTAL_TESTS,
          scope: 'all',
          message: message || 'Solution acceptée.',
        });
      }
      return;
    }

    const total = Number.isFinite(data.total) && data.total > 0 ? data.total : TOTAL_TESTS;
    const passed = Number.isFinite(data.passed)
      ? Math.max(0, Math.min(TOTAL_TESTS, Math.floor(data.passed * TOTAL_TESTS / total)))
      : 0;
    window.arena.onTestResult({
      passed,
      scope: 'all',
      message: message || 'La solution n’a pas été acceptée.',
    });
  }

  function handleMessage(message) {
    if (!message || typeof message.type !== 'string' || !message.data || typeof message.data !== 'object') return;
    const data = message.data;

    switch (message.type) {
      case 'connected':
        setStatus('Connecté');
        retryDelay = 1000;
        if (matchId === null) send('find_match', { game_mode: gameMode });
        break;
      case 'queued':
        setStatus('Recherche d’un adversaire…');
        log('Recherche d’un adversaire en cours.');
        break;
      case 'queue_cancelled':
        setStatus('Recherche annulée');
        break;
      case 'match_found':
        matchId = data.match_id;
        matchEnded = false;
        matchStarted = false;
        showOpponent(data.opponent || {});
        pendingProblem = data.problem;
        applyProblem();
        if (submitButton) submitButton.disabled = true;
        setStatus('Adversaire trouvé');
        log('Match trouvé. Préparez-vous.');
        break;
      case 'countdown':
        setStatus(`Début dans ${data.seconds}…`);
        setTimer(data.seconds);
        break;
      case 'match_start':
        matchStarted = true;
        if (submitButton) submitButton.disabled = false;
        setStatus('En match');
        if (Number.isFinite(data.duration_seconds)) setTimer(data.duration_seconds);
        break;
      case 'tick':
        setTimer(data.remaining);
        break;
      case 'opponent_progress':
        setStatus(`Rédige son code… (${data.chars} caractères)`);
        break;
      case 'submit_result':
        formatResult(data);
        break;
      case 'opponent_result': {
        const total = data.total > 0 ? data.total : TOTAL_TESTS;
        const passed = Math.max(0, Math.min(TOTAL_TESTS, Math.floor((data.passed || 0) * TOTAL_TESTS / total)));
        if (passed < TOTAL_TESTS) {
          window.arena.onOpponentUpdate(passed);
        } else {
          document.getElementById('oppTxt').textContent = `${passed} / ${TOTAL_TESTS}`;
          document.getElementById('oppBar').style.width = '100%';
        }
        break;
      }
      case 'match_end': {
        matchEnded = true;
        matchStarted = false;
        if (submitButton) submitButton.disabled = true;
        const hasWinner = typeof data.winner === 'string';
        const won = hasWinner && typeof me?.username === 'string' && data.winner === me.username;
        window.arena.onMatchEnd(won);

        const elo = document.getElementById('mElo');
        if (elo) {
          elo.textContent = '';
          elo.classList.add('hidden');
        }
        if (!hasWinner) {
          const title = document.getElementById('mTitle');
          const text = document.getElementById('mText');
          if (title) {
            title.textContent = 'Draw';
            title.className = 'text-3xl font-extrabold tracking-tight text-slate-400';
          }
          if (text) text.textContent = 'Match nul.';
        }
        break;
      }
      case 'opponent_connection_lost':
        setStatus('Adversaire déconnecté');
        log('La connexion de l’adversaire a été interrompue.');
        break;
      case 'opponent_reconnected':
        setStatus('Adversaire reconnecté');
        log('L’adversaire est de retour.');
        break;
      case 'reconnected':
        setStatus(matchId === null ? 'Connecté' : 'Connexion rétablie');
        log('Connexion temps réel rétablie.');
        break;
      case 'error':
        log(`Erreur du serveur : ${data.reason || 'inconnue'}`);
        if (data.reason === 'authentication failed') matchEnded = true;
        break;
      default:
        break;
    }
  }

  function connect() {
    if (matchEnded) return;
    setStatus(matchId === null ? 'Connexion…' : 'Reconnexion…');
    socket = new WebSocket(socketUrl);
    socket.addEventListener('open', () => { retryDelay = 1000; });
    socket.addEventListener('message', event => {
      try {
        handleMessage(JSON.parse(event.data));
      } catch (error) {
        console.error('Message WebSocket invalide.', error);
      }
    });
    socket.addEventListener('close', event => {
      if (event.code === 4401) {
        matchEnded = true;
        setStatus('Authentification refusée');
        log('Jeton invalide ou expiré. Reconnectez-vous.');
        return;
      }
      if (matchEnded) return;
      setStatus('Connexion perdue. Reconnexion…');
      retryTimer = window.setTimeout(connect, retryDelay);
      retryDelay = Math.min(retryDelay * 2, 10000);
    });
    socket.addEventListener('error', () => setStatus('Erreur de connexion'));
  }

  // Les hooks transmettent les événements du serveur sans exposer le code adverse.
  window.arena.onTyping = code => {
    const now = Date.now();
    if (!matchStarted || now - lastPulseAt < 500) return;
    lastPulseAt = now;
    send('code_pulse', { chars: code.length });
  };

  if (submitButton) {
    submitButton.disabled = true;
    submitButton.onclick = () => {
      if (!matchStarted || matchEnded) return;
      const code = typeof editor !== 'undefined' && editor ? editor.getValue() : '';
      if (!code.trim()) {
        log('Le code ne peut pas être vide.');
        return;
      }
      send('submit', { code });
      log('Code envoyé au moteur de tests.');
    };
  }

  if (runButton) {
    runButton.onclick = () => log('Le moteur ne propose pas de lancement des tests visibles séparément.');
  }

  const confirmButton = document.getElementById('okF');
  const confirmDialog = document.getElementById('confirm');
  if (confirmButton) {
    confirmButton.onclick = () => {
      if (confirmDialog) confirmDialog.classList.replace('flex', 'hidden');
      if (send('forfeit', {})) log('Abandon envoyé.');
    };
  }

  // Le chronomètre et la simulation locaux sont remplacés par les événements serveur.
  if (typeof tick !== 'undefined') clearInterval(tick);
  if (typeof sim !== 'undefined') clearInterval(sim);

  if (typeof USE_REAL_AUTH !== 'undefined' && !USE_REAL_AUTH) {
    setStatus('Authentification réelle désactivée');
    log('Activez USE_REAL_AUTH dans common.js pour utiliser le moteur.');
  } else if (!token) {
    setStatus('Jeton manquant');
    log('Reconnectez-vous pour obtenir un jeton.');
  } else {
    connect();
  }

  window.addEventListener('beforeunload', () => {
    if (retryTimer) clearTimeout(retryTimer);
    if (socket && socket.readyState < WebSocket.CLOSING) socket.close();
  });
})();
