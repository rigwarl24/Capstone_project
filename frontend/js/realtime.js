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
      log('Real-time connection is unavailable.');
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
    document.querySelectorAll('main > section h2').forEach(h => {
      if (!/^(Example|Constraints)$/.test(h.textContent.trim())) return;
      h.style.display = 'none';
      if (h.nextElementSibling) h.nextElementSibling.style.display = 'none';
    });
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
          passed: TOTAL_TESTS,
          scope: 'all', wait: true,
          message: message || 'Solution accepted. Waiting for the duel to end.',
        });
      } else {
        window.arena.onTestResult({
          passed: TOTAL_TESTS,
          scope: 'all',
          message: message || 'Solution accepted.',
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
      message: message || 'The solution was not accepted.',
    });
  }

  function handleMessage(message) {
    if (!message || typeof message.type !== 'string' || !message.data || typeof message.data !== 'object') return;
    const data = message.data;

    switch (message.type) {
      case 'connected':
        setStatus('Connected');
        retryDelay = 1000;
        if (matchId === null) send('find_match', { game_mode: gameMode });
        break;
      case 'queued':
        setStatus('Looking for an opponent...');
        log('Searching for an opponent.');
        break;
      case 'queue_cancelled':
        setStatus('Search cancelled');
        break;
      case 'match_found':
        matchId = data.match_id;
        matchEnded = false;
        matchStarted = false;
        showOpponent(data.opponent || {});
        pendingProblem = data.problem;
        applyProblem();
        if (submitButton) submitButton.disabled = true;
        setStatus('Opponent found');
        log('Match found. Get ready.');
        break;
      case 'countdown':
        setStatus(`Starting in ${data.seconds}...`);
        setTimer(data.seconds);
        break;
      case 'match_start':
        matchStarted = true;
        if (submitButton) submitButton.disabled = false;
        setStatus('In match');
        if (Number.isFinite(data.duration_seconds)) setTimer(data.duration_seconds);
        break;
      case 'tick':
        setTimer(data.remaining);
        break;
      case 'opponent_progress':
        setStatus(`Writing code... (${data.chars} characters)`);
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
        const resultText = document.getElementById('mText');
        if (resultText && hasWinner) {
          const reason = String(data.reason);
          if (reason.includes('forfeit')) resultText.textContent = won ? 'Your opponent forfeited.' : 'You forfeited the match.';
          else if (reason.includes('disconnect')) resultText.textContent = won ? 'Your opponent disconnected.' : 'You were disconnected.';
          else if (gameMode === 'optimization') resultText.textContent = won ? 'Your solution was the most efficient.' : 'Your opponent had a more efficient solution.';
        }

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
          if (text) text.textContent = 'No winner.';
        }
        break;
      }
      case 'opponent_connection_lost':
        setStatus('Opponent disconnected');
        log('The opponent connection was lost.');
        break;
      case 'opponent_reconnected':
        setStatus('Opponent reconnected');
        log('The opponent is back.');
        break;
      case 'reconnected':
        setStatus(matchId === null ? 'Connected' : 'Connection restored');
        log('Real-time connection restored.');
        break;
      case 'error':
        log(`Server error: ${data.reason || 'unknown'}`);
        if (data.reason === 'authentication failed') matchEnded = true;
        break;
      default:
        break;
    }
  }

  function connect() {
    if (matchEnded) return;
    setStatus(matchId === null ? 'Connecting...' : 'Reconnecting...');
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
        setStatus('Authentication refused');
        log('Invalid or expired token. Please log in again.');
        return;
      }
      if (matchEnded) return;
      setStatus('Connection lost. Reconnecting...');
      retryTimer = window.setTimeout(connect, retryDelay);
      retryDelay = Math.min(retryDelay * 2, 10000);
    });
    socket.addEventListener('error', () => setStatus('Connection error'));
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
        log('Code cannot be empty.');
        return;
      }
      send('submit', { code });
      log('Code sent to the test engine.');
    };
  }

  if (runButton) {
    runButton.onclick = () => log('Running visible tests separately is not supported.');
  }

  const confirmButton = document.getElementById('okF');
  const confirmDialog = document.getElementById('confirm');
  if (confirmButton) {
    confirmButton.onclick = () => {
      if (confirmDialog) confirmDialog.classList.replace('flex', 'hidden');
      if (send('forfeit', {})) log('Forfeit sent.');
    };
  }

  // Le chronomètre et la simulation locaux sont remplacés par les événements serveur.
  if (typeof tick !== 'undefined') clearInterval(tick);
  if (typeof sim !== 'undefined') clearInterval(sim);

  if (typeof USE_REAL_AUTH !== 'undefined' && !USE_REAL_AUTH) {
    setStatus('Real authentication disabled');
    log('Enable USE_REAL_AUTH in common.js to use the engine.');
  } else if (!token) {
    setStatus('Missing token');
    log('Please log in again to get a token.');
  } else {
    connect();
  }

  window.addEventListener('beforeunload', () => {
    if (retryTimer) clearTimeout(retryTimer);
    if (socket && socket.readyState < WebSocket.CLOSING) socket.close();
  });
})();
