const BEATS = 4;
// Matches tuning.LH_PREP_TIME_BEFORE_PICK. The measure is sent this early so a
// fret change finishes as the downbeat clicks.
const PREP_S = 0.45;
const MIN_BEAT_S = 0.7;
const LOOKAHEAD_S = 0.15;

const chordEl = document.getElementById('chord');
const rootEl = document.getElementById('root');
const statusEl = document.getElementById('status');
const warnEl = document.getElementById('warn');
const bpmEl = document.getElementById('bpm');
const startBtn = document.getElementById('btn-start');
const stopBtn = document.getElementById('btn-stop');
const beatEls = [...document.querySelectorAll('.beat')];

let audio = null;
let nextBeatTime = 0;
let nextPluckTime = 0;
let beatIndex = 0;
let running = false;
let scheduler = null;
let pinned = false;

function bpm() {
  const value = Number(bpmEl.value);
  if (!Number.isFinite(value)) return 60;
  return Math.min(300, Math.max(20, value));
}

function updateWarning() {
  warnEl.hidden = (60 / bpm()) >= MIN_BEAT_S;
}

function setStatus(text, pin) {
  statusEl.textContent = text;
  pinned = !!pin;
}

function showBeat(index) {
  beatEls.forEach((el, i) => el.classList.toggle('on', i === index));
}

function clearBeats() {
  beatEls.forEach(el => el.classList.remove('on'));
}

function clickAt(time, downbeat) {
  const osc = audio.createOscillator();
  const gain = audio.createGain();
  osc.type = 'square';
  osc.frequency.value = downbeat ? 1760 : 880;
  gain.gain.setValueAtTime(0.0001, time);
  gain.gain.exponentialRampToValueAtTime(downbeat ? 0.2 : 0.08, time + 0.004);
  gain.gain.exponentialRampToValueAtTime(0.0001, time + 0.05);
  osc.connect(gain);
  gain.connect(audio.destination);
  osc.start(time);
  osc.stop(time + 0.06);
}

function postMeasure() {
  fetch('/api/pluck', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({bpm: bpm()}),
  })
    .then(response => response.json().then(body => ({status: response.status, body})))
    .then(({status, body}) => {
      if (body.ok) setStatus(`measure ${body.root_name}`, true);
      else if (status === 409) setStatus('robot is busy — skipped', true);
      else setStatus(body.error || 'pluck failed', true);
    })
    .catch(() => setStatus('pluck failed', true));
}

function schedule() {
  if (!running) return;
  const step = 60 / bpm();
  const horizon = audio.currentTime + LOOKAHEAD_S;
  while (nextBeatTime < horizon) {
    const index = beatIndex;
    const when = nextBeatTime;
    clickAt(when, index === 0);
    const delay = Math.max(0, (when - audio.currentTime) * 1000);
    setTimeout(() => {
      if (running) showBeat(index);
    }, delay);
    nextBeatTime += step;
    beatIndex = (index + 1) % BEATS;
  }
  // One request per measure, a prep-window before the downbeat.
  while (nextPluckTime < horizon) {
    postMeasure();
    nextPluckTime += step * BEATS;
  }
}

function start() {
  pinned = false;
  audio = audio || new AudioContext();
  audio.resume();
  running = true;
  beatIndex = 0;
  nextBeatTime = audio.currentTime + PREP_S + 0.05;
  nextPluckTime = nextBeatTime - PREP_S;
  startBtn.disabled = true;
  stopBtn.disabled = false;
  if (scheduler) clearInterval(scheduler);
  schedule();
  scheduler = setInterval(schedule, 25);
}

function stop() {
  running = false;
  if (scheduler) clearInterval(scheduler);
  scheduler = null;
  startBtn.disabled = false;
  stopBtn.disabled = true;
  clearBeats();
  setStatus('stopped', true);
}

function resetBot() {
  fetch('/reset', {method: 'POST'})
    .then(response => response.json().then(body => ({status: response.status, body})))
    .then(({status, body}) => {
      if (body.ok) setStatus('resetting', true);
      else if (status === 409) setStatus('robot is busy — skipped', true);
      else setStatus(body.error || 'reset failed', true);
    })
    .catch(() => setStatus('reset failed', true));
}

function applyState(state) {
  chordEl.textContent = state.chord || '—';
  rootEl.textContent = state.root_name ? `plays ${state.root_name}` : '';
  if (state.error) {
    setStatus(state.error);
    return;
  }
  if (pinned) return;
  if (!state.chord) setStatus(state.listening ? 'listening — no chord yet' : 'starting');
  else if (state.playing) setStatus('robot is busy');
  else setStatus('listening');
}

function poll() {
  fetch('/api/state')
    .then(response => response.json())
    .then(applyState)
    .catch(() => {
      if (!pinned) setStatus('no server');
    });
}

startBtn.addEventListener('click', start);
stopBtn.addEventListener('click', stop);
document.getElementById('btn-reset').addEventListener('click', resetBot);
bpmEl.addEventListener('input', updateWarning);

updateWarning();
poll();
setInterval(poll, 250);
