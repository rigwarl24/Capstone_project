// Connects the arena to the real-time engine (WebSocket). Must be loaded after arena.js.
(() => {
  const arena = window.arena;
  if (!arena) return;

  const requested = new URLSearchParams(location.search).get('game_mode');
  let gameMode = MODES[requested] ? requested : getMode();
  const token = localStorage.getItem('cr_token');
  const socketUrl = `${location.protocol === 'https:' ? 'wss:' : 'ws:'}//${location.hostname || 'localhost'}:8002/ws?token=${encodeURIComponent(token)}`;

  let socket;
  let retryDelay = 1000;
  let matchId = null;
  let running = false;   // the players can write and send code
  let finished = false;  // no reconnection after this
  let waitingForJudge = false;
  let lastPulseAt = 0;

  const setStatus = text => { $('oppStatus').textContent = text; };
  const codeKey = () => `cr_code_${matchId}`;
  const loginLink = { text: 'Log in', href: 'login.html' };

  function updateButtons() {
    $('runBtn').disabled = $('submitBtn').disabled = !running || waitingForJudge;
    $('forfeitBtn').disabled = matchId === null || finished;
  }

  function send(type, data = {}) {
    if (!socket || socket.readyState !== WebSocket.OPEN) {
      arena.log('No connection to the server.', 'err');
      return false;
    }
    socket.send(JSON.stringify({ type, data }));
    return true;
  }

  function findMatch() {
    if (matchId !== null || finished) return;
    if (send('find_match', { game_mode: gameMode })) arena.waiting('Looking for an opponent…', MODES[gameMode].name);
  }

  function openMatch(data) {
    matchId = data.match_id;
    gameMode = MODES[data.game_mode] ? data.game_mode : gameMode;
    $('modeName').textContent = MODES[gameMode].name;
    arena.setOpponent(data.opponent);
    arena.setProblem(data.problem, sessionStorage.getItem(codeKey()));
  }

  function startMatch(seconds) {
    running = true;
    waitingForJudge = false;
    arena.waiting(null);
    arena.setTimer(seconds);
    setStatus('');
    updateButtons();
  }

  function stop() {
    finished = true;
    running = false;
    updateButtons();
  }

  function endText(data, outcome) {
    const won = outcome === 'win';
    if (data.reason === 'forfeit') return won ? 'Your opponent gave up.' : 'You gave up the match.';
    if (data.reason === 'opponent_disconnected') return won ? 'Your opponent left the match.' : 'You lost the connection for too long.';
    if (data.reason === 'error') return 'The match was stopped because of a server error.';
    if (outcome === 'draw') return 'Time is over and nobody solved the problem.';
    if (gameMode === 'optimization') return won ? 'Your solution was the most efficient.' : 'Your opponent had a more efficient solution.';
    return won ? 'All tests passed. Well played.' : 'Your opponent finished first.';
  }

  const ERRORS = {
    'too many submissions': 'Please wait two seconds before the next run.',
    'match not running': 'The match is not running.',
    'invalid code': 'The code is empty or too long.',
  };

  const handlers = {
    connected(data) {
      if (data.in_match) return; // 'reconnected' comes next
      if (matchId === null) return findMatch();
      stop(); // the match ended while this player was away
      arena.waiting('The match is over', 'It ended while you were disconnected.', { canCancel: false, link: { text: 'View profile', href: 'profile.html' } });
    },
    match_found(data) {
      openMatch(data);
      arena.setTimer(data.duration_seconds);
      arena.waiting(`Opponent found: ${data.opponent.username}`, 'Get ready…', { canCancel: false });
      updateButtons();
    },
    countdown(data) {
      if (matchId !== null) arena.waiting(`Starting in ${data.seconds}…`, MODES[gameMode].name, { canCancel: false });
    },
    match_start(data) { startMatch(data.duration_seconds); },
    tick(data) { arena.setTimer(data.remaining); },
    reconnected(data) {
      if (matchId === null) openMatch(data); // the page was reloaded
      arena.log('Connection restored.');
      if (data.started) startMatch(data.remaining);
      updateButtons();
    },
    opponent_progress(data) { setStatus(`typing… (${data.chars} characters)`); },
    opponent_result(data) {
      setStatus('sent a solution');
      arena.onOpponentUpdate(data.passed, data.total);
    },
    opponent_connection_lost(data) {
      setStatus('disconnected');
      arena.log(`Your opponent lost the connection and has ${data.seconds} seconds to return.`);
    },
    opponent_reconnected() {
      setStatus('is back');
      arena.log('Your opponent is back.');
    },
    run_result(data) {
      waitingForJudge = false;
      arena.onTestResult(data, 'visible');
      updateButtons();
    },
    submit_result(data) {
      waitingForJudge = false;
      arena.onTestResult(data, 'all');
      if (gameMode === 'optimization' && data.verdict === 'accepted') arena.log('Your opponent is still working. You can submit a faster solution.', 'ok');
      updateButtons();
    },
    match_end(data) {
      stop();
      sessionStorage.removeItem(codeKey());
      const outcome = !data.winner ? 'draw' : data.winner === me.username ? 'win' : 'loss';
      arena.onMatchEnd(outcome, endText(data, outcome));
    },
    rating_update(data) { arena.onRating(data); },
    error(data) {
      const reason = String(data.reason || 'unknown error');
      if (reason === 'authentication failed') return; // the server closes the connection next
      if (reason === 'already in match' && matchId === null) return void setTimeout(findMatch, 1000); // the last match is being saved
      if (reason === 'already in queue') return;
      if (reason.startsWith('match creation failed')) {
        stop();
        return arena.waiting('The match could not start', reason, { canCancel: false, link: { text: 'Back to home', href: 'index.html' } });
      }
      waitingForJudge = false;
      updateButtons();
      arena.log(ERRORS[reason] || `Server error: ${reason}`, 'err');
    },
  };

  function connect() {
    socket = new WebSocket(socketUrl);
    socket.onmessage = event => {
      const message = JSON.parse(event.data);
      retryDelay = 1000;
      if (handlers[message.type]) handlers[message.type](message.data || {});
    };
    socket.onclose = event => {
      if (finished) return;
      running = false;
      waitingForJudge = false;
      if (event.code === 4401) {
        stop();
        clearSession();
        return arena.waiting('Please log in again', 'Your session has expired.', { canCancel: false, link: loginLink });
      }
      if (event.code === 4409) {
        stop();
        return arena.waiting('Opened in another tab', 'The arena can be open only in one tab.', { canCancel: false, link: { text: 'Back to home', href: 'index.html' } });
      }
      updateButtons();
      arena.waiting('Connecting to the server…', matchId === null ? '' : 'You have 10 seconds to return to the match.', { canCancel: matchId === null });
      setTimeout(connect, retryDelay);
      retryDelay = Math.min(retryDelay * 2, matchId === null ? 10000 : 2000);
    };
  }

  // The opponent sees only the number of characters, never the code.
  arena.onTyping = code => {
    if (matchId !== null && !finished) sessionStorage.setItem(codeKey(), code);
    const now = Date.now();
    if (!running || now - lastPulseAt < 500 || socket.readyState !== WebSocket.OPEN) return;
    lastPulseAt = now;
    send('code_pulse', { chars: Math.min(code.length, 100000) });
  };

  function sendCode(type, message) {
    if (!running || waitingForJudge) return;
    const code = arena.getCode();
    if (!code.trim()) return arena.log('The editor is empty.', 'err');
    if (!send(type, { code })) return;
    waitingForJudge = true;
    updateButtons();
    arena.log(message);
  }
  $('runBtn').onclick = () => sendCode('run_tests', 'Running the visible tests…');
  $('submitBtn').onclick = () => sendCode('submit', 'Checking the solution with all tests…');
  $('okF').onclick = () => {
    $('confirm').classList.replace('flex', 'hidden');
    send('forfeit');
  };
  $('wCancel').onclick = () => {
    finished = true;
    if (socket && socket.readyState === WebSocket.OPEN) send('cancel_queue');
    location.href = 'index.html';
  };
  $('playAgain').onclick = () => { location.href = arenaUrl(gameMode); };

  $('modeName').textContent = MODES[gameMode].name;
  updateButtons();
  arena.waiting('Connecting to the server…');
  connect();
})();
