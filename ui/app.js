// Control panel. Python owns all state; this page renders it and calls
// window.pywebview.api.* for actions (see Panel in steal_a_egg_macro.py).
const BAT_KEYS = ['1', '3', '4', '5', '6', '7', '8', '9', '0'];
const DELAY_MIN = 50, DELAY_MAX = 1000;             // Same limits as Python
const FULL_WIDTH = 520, STRIP_WIDTH = 440;          // Same widths as style.css
const BINDINGS = [
  { id: 'start', label: 'Start fishing', desc: 'Starts or resumes' },
  { id: 'pause', label: 'Pause fishing', desc: 'Keeps your time and loops' },
  { id: 'stop', label: 'Stop fishing', desc: 'Ends the run, the next start counts from zero' },
  { id: 'bat', label: 'Bat switcher', desc: 'Starts or stops switching' },
  { id: 'clicker', label: 'Auto clicker', desc: 'Starts or stops clicking' },
];
const MODE_NAMES = { fish: 'Fishing', bat: 'Bat switcher', clicker: 'Auto clicker' };
const MODE_ACTIVE = { fish: 'Fishing', bat: 'Switching', clicker: 'Clicking' };

const $ = (id) => document.getElementById(id);
let api = null;
let state = null;
let settingsOpen = false;
let listening = null;       // binding id waiting for a new key
let hintError = '';
let mode = '';              // running mode at the last render: 'fish', 'bat', 'clicker' or ''
let stripMode = '';         // mode the small strip shows; '' = full panel
let resizing = false;
let steppingDelay = false;  // a delay button is held down
let delayNote = '', intervalNote = '';   // set when a typed value was out of range

// --- Build the static bits ---------------------------------------------------
const keyButtons = BAT_KEYS.map((key) => {
  const b = document.createElement('button');
  b.type = 'button';
  b.className = 'key';
  b.textContent = key;
  b.setAttribute('aria-label', 'Key ' + key);
  b.addEventListener('click', () => {
    const keys = state.bat.keys.includes(key)
      ? state.bat.keys.filter((k) => k !== key) : [...state.bat.keys, key];
    call('set_bat_keys', keys);
  });
  $('bat-keys').appendChild(b);
  return b;
});
const stripKeys = BAT_KEYS.map((key) => {
  const s = document.createElement('span');
  s.textContent = key;
  $('strip-keys').appendChild(s);
  return s;
});

const bindButtons = {};
for (const b of BINDINGS) {
  const row = document.createElement('div');
  row.className = 'binding';
  row.innerHTML = `<div class="col"><span class="binding-label">${b.label}</span>
    <span class="caption" id="hk-${b.id}">${b.desc}</span></div>
    <button type="button" class="bind-btn" aria-describedby="hk-${b.id}"></button>`;
  const btn = row.querySelector('button');
  btn.addEventListener('click', () => setListening(b.id));
  btn.addEventListener('blur', () => { if (listening === b.id) setListening(null); });
  btn.addEventListener('keydown', (e) => capture(e, b.id));
  $('bindings').appendChild(row);
  bindButtons[b.id] = btn;
}

// --- Actions -----------------------------------------------------------------
async function call(method, ...args) {
  if (!api) return;
  const result = await api[method](...args);
  if (result && typeof result === 'object') { state = result; render(); }
  return result;
}

function setListening(id) {
  listening = id;
  hintError = '';
  if (api) api.set_listening(!!id);   // Python ignores hotkeys while we capture one
  render();
}

function comboFrom(e) {
  const k = e.key === ' ' ? 'Space' : e.key.length === 1 ? e.key.toUpperCase() : e.key;
  if (['Control', 'Shift', 'Alt', 'Meta'].includes(k)) return null;   // wait for the real key
  return [e.ctrlKey && 'Ctrl', e.altKey && 'Alt', e.shiftKey && 'Shift', k].filter(Boolean).join('+');
}

async function capture(e, id) {
  if (listening !== id) return;
  e.preventDefault();
  if (e.key === 'Escape') return setListening(null);
  const combo = comboFrom(e);
  if (!combo) return;
  const error = await api.set_hotkey(id, combo);
  setListening(null);
  hintError = error || '';
  await refresh();
}

// For buttons that change between start and stop. Pressing one takes focus from Roblox,
// which already stops the mode, so the button may have changed by the time the click
// lands: do what it said when it was pressed.
function onToggle(id, action) {
  let pressed = null;
  $(id).addEventListener('pointerdown', () => { pressed = action(); });
  $(id).addEventListener('click', () => { call(...(pressed || action())); pressed = null; });
}

const batAction = () => ['set_bat', !state.bat.on];
const clickerAction = () => [state.clicker.on ? 'clicker_stop' : 'clicker_start'];
$('btn-start').addEventListener('click', () => call('start'));
$('btn-pause').addEventListener('click', () => call('pause'));
$('btn-stop').addEventListener('click', () => call('stop'));
onToggle('bat-toggle', batAction);
onToggle('clicker-toggle', clickerAction);
onToggle('strip-main', () => stripMode === 'bat' ? ['set_bat', true]
  : stripMode === 'clicker' ? ['clicker_start'] : [state.running ? 'pause' : 'start']);
onToggle('strip-stop', () => stripMode === 'bat' ? ['set_bat', false]
  : stripMode === 'clicker' ? ['clicker_stop'] : ['stop']);
$('strip-expand').addEventListener('click', () => { stripMode = ''; render(); $('gear').focus(); });

$('select-all').addEventListener('click', () => call('set_bat_keys', BAT_KEYS));
$('clear-keys').addEventListener('click', () => call('set_bat_keys', []));
$('reset-keys').addEventListener('click', () => {
  setListening(null);
  call(state.can_undo_reset ? 'undo_reset' : 'reset_hotkeys');
});
const toggleSettings = () => { settingsOpen = !settingsOpen; setListening(null); };
$('gear').addEventListener('click', toggleSettings);
$('done').addEventListener('click', () => { toggleSettings(); $('gear').focus(); });
document.querySelectorAll('[data-win]').forEach((b) =>
  b.addEventListener('click', () => call('window_action', b.dataset.win)));

// Delay: type it, click for 10 ms, or hold a button to keep going. Saved on release.
const clampDelay = (ms) => Math.max(DELAY_MIN, Math.min(DELAY_MAX, ms));
function setDelay(ms) {
  delayNote = ms < DELAY_MIN ? `Changed to ${DELAY_MIN} ms, the shortest allowed`
    : ms > DELAY_MAX ? `Changed to ${DELAY_MAX} ms, the longest allowed` : '';
  return call('set_bat_delay', clampDelay(ms));
}
for (const [id, step] of [['delay-down', -10], ['delay-up', 10]]) {
  let timer = 0;
  const move = () => { $('delay').value = clampDelay(Number($('delay').value) + step); };
  const repeat = () => { move(); timer = setTimeout(repeat, 60); };
  const release = () => {
    if (!timer) return;
    clearTimeout(timer);
    timer = 0;
    setDelay(Number($('delay').value)).finally(() => { steppingDelay = false; render(); });
  };
  $(id).addEventListener('pointerdown', (e) => {
    if (e.button !== 0) return;
    $(id).setPointerCapture(e.pointerId);
    steppingDelay = true;
    move();
    timer = setTimeout(repeat, 350);
  });
  $(id).addEventListener('pointerup', release);
  $(id).addEventListener('pointercancel', release);
  // detail 0 = pressed from the keyboard; mouse clicks were handled above.
  $(id).addEventListener('click', (e) => { if (e.detail === 0) setDelay(state.bat.delay + step); });
}
$('delay').addEventListener('change', () => {
  const typed = $('delay').value;
  if (typed === '') return render();       // Left empty: keep the old value
  setDelay(Math.round(Number(typed)));
});

// Auto clicker. Typed values are sent when a field is left or Enter is pressed.
const IV = { h: 3600000, m: 60000, s: 1000, ms: 1 };
for (const unit of Object.keys(IV)) {
  $('iv-' + unit).addEventListener('change', async () => {
    const typed = Object.keys(IV).reduce(
      (t, u) => t + Math.max(0, Number($('iv-' + u).value) || 0) * IV[u], 0);
    await call('set_clicker_interval', typed);
    const saved = state.clicker.interval;
    intervalNote = saved > typed ? `Changed to ${saved} ms, the shortest allowed`
      : saved < Math.round(typed) ? 'Changed to 99 hours, the longest allowed' : '';
    render();
  });
}
for (const id of ['pos-x', 'pos-y']) {
  $(id).addEventListener('change', () => {
    if ($(id).value === '') return render();
    // Negative is fine: that is a screen left of or above the main one.
    call('set_clicker_xy', Number($('pos-x').value) || 0, Number($('pos-y').value) || 0);
  });
}
const POSITIONS = [['pos-cursor', false], ['pos-fixed', true]];
for (const [id, fixed] of POSITIONS) {
  $(id).addEventListener('click', () => call('set_clicker_fixed', fixed));
  $(id).addEventListener('keydown', (e) => {
    if (!e.key.startsWith('Arrow')) return;
    e.preventDefault();
    $(fixed ? 'pos-cursor' : 'pos-fixed').focus();   // Two options: any arrow goes to the other
    call('set_clicker_fixed', !fixed);
  });
}
$('pick').addEventListener('click', () => call('pick_location'));
$('clicker-enabled').addEventListener('click', () => call('set_clicker_enabled', !state.clicker.enabled));
document.querySelectorAll('input.num').forEach((el) =>
  el.addEventListener('keydown', (e) => { if (e.key === 'Enter') el.blur(); }));

// Don't overwrite a field the user is typing in.
const setField = (id, value) => { if (document.activeElement !== $(id)) $(id).value = value; };

// --- Render ------------------------------------------------------------------
const pad = (n) => String(n).padStart(2, '0');
const clock = (t) => pad(Math.floor(t / 3600)) + ':' + pad(Math.floor(t / 60) % 60) + ':' + pad(t % 60);
const count = (n) => n.toLocaleString('en-US');
const plural = (n, word) => count(n) + ' ' + word + (n === 1 ? '' : 's');
// Only touch the text when it changed, or screen readers repeat it on every update.
const setText = (el, text) => { if (el.textContent !== text) el.textContent = text; };
const setCaption = (el, [text, color]) => { setText(el, text); el.className = 'caption' + (color ? ' ' + color : ''); };
const setLabel = (id, label) => { $(id).setAttribute('aria-label', label); $(id).title = label; };

// Status line of each mode: [text, color].
function fishCaption(s, blocker) {
  if (blocker) return ['Stop ' + blocker + ' first', ''];
  if (s.problem) return [s.status, 'red'];
  return [s.status, { idle: '', running: 'live', paused: 'amber' }[s.fish]];
}
function batCaption(bat, blocker) {
  if (blocker) return ['Stop ' + blocker + ' first', ''];
  if (!bat.keys.length) return ['Pick at least one key', 'amber'];
  if (bat.on) return ['Switching between ' + plural(bat.keys.length, 'key'), 'live'];
  if (bat.note) return [bat.note, bat.problem ? 'red' : 'amber'];
  return ['Off, ' + plural(bat.keys.length, 'key') + ' picked', ''];
}
function clickerCaption(ck, blocker, hotkey) {
  if (!ck.enabled) return ['Disabled, so ' + hotkey + ' works normally', ''];
  if (blocker) return ['Stop ' + blocker + ' first', ''];
  if (ck.picking) return ['Click anywhere to set the spot', 'info'];
  if (ck.on && ck.covered) return ['Waiting, this panel is over the click spot', 'amber'];
  if (ck.on) {
    const perSec = 1000 / ck.interval;
    return ['Clicking ' + (perSec >= 1 ? perSec.toFixed(1) + ' times a second' : 'every ' + count(ck.interval / 1000) + ' s'), 'live'];
  }
  if (ck.note) return [ck.note, ck.problem ? 'red' : 'amber'];
  return [ck.fixed ? 'Off, clicks at ' + ck.x + ', ' + ck.y : 'Off, clicks where the cursor is', ''];
}

function renderToggle(id, on, noun, disabled) {
  const b = $(id);
  b.classList.toggle('start', !on);
  b.classList.toggle('stop', on);
  b.disabled = disabled;
  b.querySelector('use').setAttribute('href', on ? '#i-stop' : '#i-play');
  setText(b.querySelector('span'), (on ? 'Stop ' : 'Start ') + noun);
}

function renderStrip(caption, blocked) {
  const s = state, fish = stripMode === 'fish', bat = stripMode === 'bat';
  const on = mode === stripMode, paused = fish && s.fish === 'paused';
  $('strip-dot').className = 'pill-dot' + (on ? ' running' : paused ? ' paused' : '');
  setText($('strip-name'), MODE_NAMES[stripMode]);
  setText($('strip-count'), fish ? clock(s.elapsed) + '  ' + plural(s.loops, 'loop')
    : bat ? count(s.bat.presses) + (s.bat.presses === 1 ? ' press' : ' presses') : plural(s.clicker.clicks, 'click'));
  // The live keys say more than "Switching" does.
  $('strip-keys').hidden = !(bat && on);
  $('strip-status').hidden = bat && on;
  setCaption($('strip-status'), caption);
  stripKeys.forEach((el, i) => {
    el.hidden = !s.bat.keys.includes(BAT_KEYS[i]);
    el.classList.toggle('hot', BAT_KEYS[i] === s.bat.current);
  });

  const key = s.hotkeys[fish ? (on ? 'pause' : 'start') : stripMode];
  $('strip-main').hidden = on && !fish;
  $('strip-main').classList.toggle('pause', on);
  $('strip-main').disabled = !on && blocked;
  $('strip-icon').setAttribute('href', on ? '#i-pause' : '#i-play');
  setLabel('strip-main', (on ? 'Pause' : paused ? 'Resume' : 'Start') + ' (' + key + ')');
  $('strip-stop').hidden = !on && !fish;
  $('strip-stop').disabled = fish && s.fish === 'idle';
  setLabel('strip-stop', 'Stop (' + s.hotkeys[fish ? 'stop' : stripMode] + ')');
}

async function fitWindow() {
  const el = stripMode ? $('strip') : $('root');
  const width = stripMode ? STRIP_WIDTH : FULL_WIDTH, height = el.offsetHeight;
  if (resizing || (Math.abs(innerWidth - width) < 2 && Math.abs(innerHeight - height) < 2)) return;
  resizing = true;
  try { await api.set_size(width, height); } finally { resizing = false; }
}

function render() {
  if (!state) return;
  const s = state, bat = s.bat, ck = s.clicker;
  const running = s.running;
  const nowRunning = running ? 'fish' : bat.on ? 'bat' : ck.on ? 'clicker' : '';
  // Shrink to the strip when a mode starts. It stays until expanded, so pausing or
  // stopping doesn't pop the full panel up over the game.
  if (nowRunning && nowRunning !== mode) { stripMode = nowRunning; settingsOpen = false; }
  mode = nowRunning;
  // Only one mode runs at a time: name of the other running mode, or ''.
  const busy = (m) => mode && mode !== m ? MODE_NAMES[mode] : '';
  const captions = {
    fish: fishCaption(s, busy('fish')),
    bat: batCaption(bat, busy('bat')),
    clicker: clickerCaption(ck, busy('clicker'), s.hotkeys.clicker),
  };
  const blocked = {
    fish: !!busy('fish') || s.broken,
    bat: !!busy('bat') || !bat.keys.length,
    clicker: !!busy('clicker') || !ck.enabled,
  };

  $('strip').hidden = !stripMode;
  $('root').hidden = !!stripMode;
  if (stripMode) renderStrip(captions[stripMode], blocked[stripMode]);

  const paused = !mode && s.fish === 'paused';
  $('pill').className = 'pill' + (mode ? ' running' : paused ? ' paused' : '');
  setText($('pill-label'), mode ? MODE_ACTIVE[mode] : paused ? 'Fishing paused' : 'Idle');
  $('gear').setAttribute('aria-pressed', settingsOpen);
  $('main').hidden = settingsOpen;
  $('settings').hidden = !settingsOpen;
  document.querySelectorAll('[data-key]').forEach((el) => setText(el, s.hotkeys[el.dataset.key]));

  // Fishing card
  $('fish-card').classList.toggle('live', running);
  setCaption($('fish-state'), captions.fish);
  $('fish-count').hidden = !s.elapsed && !s.loops && s.fish === 'idle';
  setText($('elapsed'), clock(s.elapsed));
  setText($('fish-loops'), count(s.loops));
  setText($('start-label'), s.fish === 'paused' ? 'Resume' : 'Start');
  $('btn-start').disabled = running || blocked.fish;
  $('btn-pause').disabled = !running;
  $('btn-stop').disabled = s.fish === 'idle';

  // Bat switcher card
  $('bat-card').classList.toggle('live', bat.on);
  setCaption($('bat-state'), captions.bat);
  $('bat-count').hidden = !bat.presses;
  setText($('presses'), count(bat.presses));
  setText($('loops'), count(bat.loops));
  keyButtons.forEach((b, i) => {
    const on = bat.keys.includes(BAT_KEYS[i]);
    b.classList.toggle('on', on);
    b.setAttribute('aria-pressed', on);
  });
  if (!steppingDelay) {
    setField('delay', bat.delay);
    $('delay-down').disabled = bat.delay <= DELAY_MIN;
    $('delay-up').disabled = bat.delay >= DELAY_MAX;
  }
  setCaption($('delay-hint'), delayNote ? [delayNote, 'amber']
    : ['Delay between keys, about ' + (1000 / bat.delay).toFixed(1) + ' keys a second', '']);
  renderToggle('bat-toggle', bat.on, 'switching', !bat.on && blocked.bat);

  // Auto clicker card
  $('clicker-card').classList.toggle('live', ck.on);
  setCaption($('clicker-state'), captions.clicker);
  $('clicker-count').hidden = !ck.clicks;
  setText($('clicker-clicks'), count(ck.clicks));
  $('clicker-enabled').setAttribute('aria-checked', ck.enabled);
  $('clicker-body').hidden = !ck.enabled;
  setField('iv-h', Math.floor(ck.interval / 3600000));
  setField('iv-m', Math.floor(ck.interval / 60000) % 60);
  setField('iv-s', Math.floor(ck.interval / 1000) % 60);
  setField('iv-ms', ck.interval % 1000);
  setCaption($('iv-hint'), intervalNote ? [intervalNote, 'amber'] : ['Time between clicks, 10 ms or more', '']);
  setField('pos-x', ck.x);
  setField('pos-y', ck.y);
  for (const [id, fixed] of POSITIONS) {
    $(id).setAttribute('aria-checked', ck.fixed === fixed);
    $(id).tabIndex = ck.fixed === fixed ? 0 : -1;
  }
  $('xy').hidden = !ck.fixed;
  setText($('pick'), ck.picking ? 'Cancel' : 'Pick');
  $('pick').classList.toggle('picking', ck.picking);
  renderToggle('clicker-toggle', ck.on, 'clicking', !ck.on && blocked.clicker);

  // Hotkeys
  setCaption($('hint'), hintError ? [hintError, 'red'] : listening ? ['Press a key, or Esc to cancel', 'info']
    : ['Click a key to change it', '']);
  for (const b of BINDINGS) {
    const btn = bindButtons[b.id], on = listening === b.id;
    setText(btn, on ? 'Press a key…' : s.hotkeys[b.id]);
    btn.setAttribute('aria-label', b.label + ' hotkey, ' + (on ? 'press a key' : s.hotkeys[b.id]));
    btn.classList.toggle('listening', on);
    setText($('hk-' + b.id), b.desc + (s.game_only.includes(b.id) ? ', in Roblox only' : ''));
  }
  $('game-only-tip').hidden = !s.game_only.length;
  setText($('reset-keys'), s.can_undo_reset ? 'Undo reset' : 'Reset defaults');
  $('reset-keys').disabled = !s.can_undo_reset && !s.can_reset;

  fitWindow();
}

async function refresh() {
  state = await api.state();
  render();
}

window.addEventListener('pywebviewready', () => {
  api = window.pywebview.api;
  refresh();
  setInterval(refresh, 200);   // ~5 updates a second
});
