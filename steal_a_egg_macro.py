"""Steal A Egg Macro: fishing, bat switcher and auto clicker for Roblox."""
import ctypes as C
from ctypes import wintypes as W
import json
import os
from pathlib import Path
import re
import threading
import time

import pydirectinput
import webview


ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / 'assets'
CONFIG_PATH = ROOT / 'config.json'               # Your settings
DEFAULT_CONFIG_PATH = ROOT / 'config.default.json'
DAMAGED_CONFIG_PATH = ROOT / 'config.damaged.json'

# --- Control panel / bat switcher ----------------------------------------------
DEFAULT_HOTKEYS = {'start': 'F6', 'pause': 'F7', 'stop': 'F8', 'bat': 'F', 'clicker': 'CapsLock'}
BAT_KEYS = ['1', '3', '4', '5', '6', '7', '8', '9', '0']   # No 2
BAT_DELAY_MIN, BAT_DELAY_MAX, BAT_DELAY_DEFAULT = 50, 1000, 150
# 10 ms to 99 hours between clicks
CLICKER_MIN_MS, CLICKER_MAX_MS, CLICKER_DEFAULT_MS = 10, 99 * 3600 * 1000, 100
HOTKEY_NAMES = {'start': 'Start fishing', 'pause': 'Pause fishing', 'stop': 'Stop fishing',
                'bat': 'Bat switcher', 'clicker': 'Auto clicker'}   # Names shown in the panel
PANEL_SIZE = (520, 800)     # First size only; the page then sets it
PANEL_TITLE = 'Steal A Egg Macro'

# --- Timing (seconds) ---------------------------------------------------------
POLL = .008                 # Wait between checks
SETTLE = .2                 # Wait after moving the mouse
AFTER_CLICK = .1            # Wait after a click
CLICK_DOWN = .004           # How long each fast click is held
CLICK_BURST = .6            # Keep clicking this long after the fish was last seen
CAST_MISSING_GRACE = .8     # Wait for "Hold to Cast" before opening the inventory
INVENTORY_DELAY = .5        # Wait for the inventory to open or close
ROD_SEARCH = 3              # Look for the rod this long
VERIFY_CAST_TIMEOUT = 5     # Wait for "Hold to Cast" after equipping
IDLE_RESTART = 30           # Nothing happened for this long: start over

# --- Image matching -----------------------------------------------------------
FULL_SEARCH_EVERY = 1       # How often to check every size
NEARBY = 20                 # How far around the last match to look
MATCH_THRESHOLD = .78       # The fish has its own in config.json
EXTRA_SCALES = [.85, .9, .95, 1.05, 1.1, 1.15]
ROD_IMAGE = 'rod_reference.png'
FISH_ICON_BOX = (537, 65, 638, 143)   # Where the fish is in fish_reference.png
CLICK_FAST_BOX = (386, 0, 635, 48)    # Only the words "Click Fast!"

LOST_FOCUS = 'Game lost focus, paused'


# --- Windows: game window, mouse, keyboard --------------------------------------
GAME_TITLE = 'Roblox'

MOUSEEVENTF_LEFTUP = 0x0004
SW_RESTORE = 9
SWP_NOZORDER, SWP_NOACTIVATE = 0x0004, 0x0010
MONITOR_NEAREST = 2
WDA_NONE, WDA_EXCLUDEFROMCAPTURE = 0x00, 0x11
MODIFIERS = {'Ctrl': 0x11, 'Alt': 0x12, 'Shift': 0x10}
VK_NAMED = {
    'Space': 0x20, 'Enter': 0x0D, 'Tab': 0x09, 'Backspace': 0x08, 'CapsLock': 0x14,
    'Insert': 0x2D, 'Delete': 0x2E, 'Home': 0x24, 'End': 0x23, 'PageUp': 0x21, 'PageDown': 0x22,
    'ArrowLeft': 0x25, 'ArrowUp': 0x26, 'ArrowRight': 0x27, 'ArrowDown': 0x28,
}

user32 = C.WinDLL('user32', use_last_error=True)
user32.GetForegroundWindow.restype = W.HWND
user32.GetWindowRect.argtypes = [W.HWND, C.POINTER(W.RECT)]
user32.IsIconic.argtypes = [W.HWND]
user32.ClientToScreen.argtypes = [W.HWND, C.POINTER(W.POINT)]
user32.GetCursorPos.argtypes = [C.POINTER(W.POINT)]
user32.VkKeyScanW.argtypes = [W.WCHAR]
user32.VkKeyScanW.restype = C.c_short
user32.FindWindowExW.argtypes = [W.HWND, W.HWND, W.LPCWSTR, W.LPCWSTR]
user32.FindWindowExW.restype = W.HWND
user32.GetClassNameW.argtypes = [W.HWND, W.LPWSTR, C.c_int]
user32.IsWindowVisible.argtypes = [W.HWND]
user32.ShowWindow.argtypes = [W.HWND, C.c_int]
user32.BringWindowToTop.argtypes = [W.HWND]
user32.SetForegroundWindow.argtypes = [W.HWND]
user32.GetWindowThreadProcessId.argtypes = [W.HWND, C.POINTER(W.DWORD)]
user32.AttachThreadInput.argtypes = [W.DWORD, W.DWORD, W.BOOL]
user32.SetWindowPos.argtypes = [W.HWND, W.HWND, C.c_int, C.c_int, C.c_int, C.c_int, W.UINT]
user32.GetDpiForWindow.argtypes = [W.HWND]
user32.MonitorFromWindow.argtypes = [W.HWND, W.DWORD]
user32.MonitorFromWindow.restype = W.HMONITOR
user32.SetWindowDisplayAffinity.argtypes = [W.HWND, W.DWORD]
kernel32 = C.WinDLL('kernel32')
try:
    user32.SetProcessDpiAwarenessContext(C.c_void_p(-4))  # Correct size on scaled screens
except (AttributeError, OSError):
    user32.SetProcessDPIAware()

# No extra wait after each mouse step
pydirectinput.PAUSE = 0
# Keep working when the mouse is in the top-left corner
pydirectinput.FAILSAFE = False


# --- Game window ------------------------------------------------------------------
def windows_titled(title):
    """Windows with this title, skipping Explorer's hidden copies."""
    hwnd = None
    while hwnd := user32.FindWindowExW(None, hwnd, None, title):
        name = C.create_unicode_buffer(64)
        user32.GetClassNameW(hwnd, name, 64)
        if not name.value.endswith('TabProxyWindow'):
            yield hwnd


def find_game():
    return next((hwnd for hwnd in windows_titled(GAME_TITLE) if user32.IsWindowVisible(hwnd)), None)


def focus_game(hwnd):
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    # Lets hotkeys pressed in other apps switch to the game
    current = kernel32.GetCurrentThreadId()
    foreground = user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), None)
    attached = foreground != current and user32.AttachThreadInput(current, foreground, True)
    try:
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        if attached:
            user32.AttachThreadInput(current, foreground, False)


def is_focused(hwnd):
    return user32.GetForegroundWindow() == hwnd


def is_minimized(hwnd):
    return bool(user32.IsIconic(hwnd))


def window_bounds(hwnd):
    rect = W.RECT()
    if not user32.GetWindowRect(hwnd, C.byref(rect)):
        return None
    return dict(left=rect.left, top=rect.top,
                width=rect.right - rect.left, height=rect.bottom - rect.top)


def client_origin(hwnd):
    origin = W.POINT(0, 0)
    user32.ClientToScreen(hwnd, C.byref(origin))
    return origin.x, origin.y


# --- Mouse and keyboard -------------------------------------------------------------
def cursor_pos():
    point = W.POINT()
    user32.GetCursorPos(C.byref(point))
    return point.x, point.y


def move_mouse(x, y):
    pydirectinput.moveTo(x, y)


def mouse_down():
    pydirectinput.mouseDown()


def mouse_up():
    user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)


def press_key(key):
    pydirectinput.press(key)


# --- Hotkey state -------------------------------------------------------------------
def key_code(key):
    """The key's Windows code, or None."""
    if match := re.fullmatch(r'F([1-9]|1\d|2[0-4])', key):
        return 0x6F + int(match[1])
    if len(key) == 1 and key.isascii() and key.isalnum():
        return ord(key.upper())
    if key in VK_NAMED:
        return VK_NAMED[key]
    if len(key) == 1:
        scan = user32.VkKeyScanW(key)
        return scan & 0xFF if scan != -1 else None
    return None


def key_down(code):
    return bool(user32.GetAsyncKeyState(code) & 0x8000)


def modifiers_down():
    return frozenset(name for name, code in MODIFIERS.items() if key_down(code))


def left_button_down():
    return key_down(0x01)   # Left mouse button


def types_text(parsed):
    """True for keys you also type with (not F-keys or Ctrl/Alt combos)."""
    mods, code = parsed
    return not mods & {'Ctrl', 'Alt'} and not 0x70 <= code <= 0x87


# --- Panel window -------------------------------------------------------------------
class MonitorInfo(C.Structure):
    _fields_ = [('size', W.DWORD), ('monitor', W.RECT), ('work', W.RECT), ('flags', W.DWORD)]


user32.GetMonitorInfoW.argtypes = [W.HMONITOR, C.POINTER(MonitorInfo)]


def find_panel():
    """This macro's own window, or None."""
    for hwnd in windows_titled(PANEL_TITLE):
        owner = W.DWORD()
        user32.GetWindowThreadProcessId(hwnd, C.byref(owner))
        if owner.value == os.getpid():
            return hwnd
    return None


def on_panel(x, y):
    panel = window_bounds(find_panel())
    return bool(panel and panel['left'] <= x < panel['left'] + panel['width']
                and panel['top'] <= y < panel['top'] + panel['height'])


def resize_panel(width, height):
    """Resize the panel without taking focus from the game."""
    hwnd = find_panel()
    if not hwnd or is_minimized(hwnd):
        return
    now, scale = window_bounds(hwnd), user32.GetDpiForWindow(hwnd) / 96
    x, y, width, height = now['left'], now['top'], round(width * scale), round(height * scale)
    info = MonitorInfo(size=C.sizeof(MonitorInfo))
    if ((width > now['width'] or height > now['height'])
            and user32.GetMonitorInfoW(user32.MonitorFromWindow(hwnd, MONITOR_NEAREST), C.byref(info))):
        x = max(info.work.left, min(x, info.work.right - width))
        y = max(info.work.top, min(y, info.work.bottom - height))
    user32.SetWindowPos(hwnd, None, x, y, width, height, SWP_NOZORDER | SWP_NOACTIVATE)


# --- Mouse helpers ------------------------------------------------------------
def move_to(target_x, target_y, active=lambda: True):
    """Move the mouse in small steps so the game notices."""
    x, y = cursor_pos()
    target_x, target_y = int(target_x), int(target_y)
    while (x, y) != (target_x, target_y):
        if not active():
            return False
        x += (target_x > x) - (target_x < x)
        y += (target_y > y) - (target_y < y)
        move_mouse(x, y)
    return active()


def wait_active(seconds, active):
    """Wait, but stop early if the macro stops."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if not active():
            return False
        time.sleep(POLL)
    return active()


# --- Hotkeys --------------------------------------------------------------------
def parse_hotkey(combo):
    """Turn 'Ctrl+F6' into (modifiers, key code), or None."""
    if not combo:
        return None
    parts = combo.split('+')
    if parts[-1] == '':                  # The + key itself
        mods, key = [p for p in parts if p], '+'
    else:
        mods, key = parts[:-1], parts[-1]
    if any(m not in MODIFIERS for m in mods):
        return None
    code = key_code(key)
    return (frozenset(mods), code) if code is not None else None


def hotkey_down(parsed):
    # Plain F must not fire on Ctrl+F
    mods, code = parsed
    return key_down(code) and modifiers_down() == mods


# --- Roblox window --------------------------------------------------------------
def focus_roblox():
    """Bring Roblox to the front. Returns (window, '') or (None, reason)."""
    handle = find_game()
    if not handle:
        return None, 'Roblox window not found, open the game first'
    focus_game(handle)
    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline:
        if is_focused(handle):
            return handle, ''
        time.sleep(.02)
    return None, "Couldn't focus Roblox, click it and try again"


# --- Settings -------------------------------------------------------------------
def retry(action):
    """Try again if another program has the file open."""
    for _ in range(4):
        try:
            return action()
        except PermissionError:
            time.sleep(.05)
    return action()


def load_config():
    """Returns (settings, message). A damaged file is set aside."""
    defaults = json.loads(DEFAULT_CONFIG_PATH.read_text())
    if not CONFIG_PATH.exists():
        save_config(defaults)
        return defaults, ''
    # If this fails, stop: using defaults could overwrite good settings
    text = retry(CONFIG_PATH.read_bytes)
    try:
        config = {**defaults, **json.loads(text)}
        for key, default in defaults.items():
            kind = (int, float) if isinstance(default, (int, float)) else type(default)
            if not isinstance(config[key], kind):
                raise ValueError(f'{key} has the wrong type')
        if not 1 <= config['clicks_per_second'] <= 60:
            raise ValueError('clicks_per_second must be between 1 and 60')
        Panel(config, Macro(config))         # Checks the rest
        return config, ''
    except Exception:
        retry(lambda: os.replace(CONFIG_PATH, DAMAGED_CONFIG_PATH))
        save_config(defaults)
        return defaults, ('Your settings file was damaged, so the defaults are back. '
                          f'The old one is {DAMAGED_CONFIG_PATH.name}')


def save_config(config):
    """Save to a new file, then swap it in, so a crash can't break it."""
    new = CONFIG_PATH.with_name(CONFIG_PATH.name + '.tmp')
    with open(new, 'w') as file:
        file.write(json.dumps(config, indent=2) + '\n')
        file.flush()
        os.fsync(file.fileno())
    retry(lambda: os.replace(new, CONFIG_PATH))


def clamp_delay(ms):
    return max(BAT_DELAY_MIN, min(BAT_DELAY_MAX, int(round(ms))))


def clamp_interval(ms):
    return max(CLICKER_MIN_MS, min(CLICKER_MAX_MS, int(round(ms))))


# --- Image detection ----------------------------------------------------------
# Slow to import, so loaded while the panel opens
cv2 = np = mss = None


def load_vision():
    global cv2, np, mss
    import cv2
    import mss
    import numpy as np


def load_gray(name, crop=None, from_color=False):
    # Two ways to make it gray; each picture works best with its own
    image = cv2.imread(str(ASSETS / name), cv2.IMREAD_COLOR if from_color else cv2.IMREAD_GRAYSCALE)
    if image is None and name == ROD_IMAGE:   # Everyone adds their own
        raise RuntimeError(f'Add a picture of your rod as assets/{name}')
    if image is None:
        raise RuntimeError(f'Put back assets/{name}')
    if crop:
        left, top, right, bottom = crop
        image = image[top:bottom, left:right]
    return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if from_color else image


def scaled(image, scales):
    # Matching runs at half size to be faster
    return [cv2.resize(image, None, fx=s * .5, fy=s * .5) for s in scales]


class Detector:
    def __init__(self, config):
        self.fish_threshold = config['fish_threshold']
        scales = config['fish_scales']
        wide_scales = sorted(set(scales + EXTRA_SCALES))
        self.templates = {
            'fish': scaled(load_gray('fish_reference.png', FISH_ICON_BOX, from_color=True), scales),
            'click_fast': scaled(load_gray('click_fast_reference.png', CLICK_FAST_BOX), wide_scales),
            'rod': scaled(load_gray(ROD_IMAGE), scales),
            # Two versions of "Hold to Cast"
            'cast': (scaled(load_gray('cast_reference.png'), scales)
                     + scaled(load_gray('cast_small_reference.png'), wide_scales)),
        }
        # Remember the last match and check there first (much faster)
        self.known = {}              # Last match of each picture
        self.last_full = 0           # Last time every size was checked

    @staticmethod
    def prepare(frame):
        return cv2.cvtColor(cv2.resize(frame, None, fx=.5, fy=.5), cv2.COLOR_BGR2GRAY)

    def threshold(self, name):
        return self.fish_threshold if name == 'fish' else MATCH_THRESHOLD

    def match_known(self, gray, name):
        """True if it is still there in the same size."""
        if name not in self.known:
            return False
        template, x, y = self.known[name]
        h, w = template.shape
        left, top = max(0, x - NEARBY), max(0, y - NEARBY)
        nearby = gray[top:y + h + NEARBY, left:x + w + NEARBY]
        for area, dx, dy in ((nearby, left, top), (gray, 0, 0)):
            if area.shape[0] < h or area.shape[1] < w:
                continue
            _, score, _, loc = cv2.minMaxLoc(cv2.matchTemplate(area, template, cv2.TM_CCOEFF_NORMED))
            if score >= self.threshold(name):
                self.known[name] = template, loc[0] + dx, loc[1] + dy
                return True
        return False

    def match(self, gray, name):
        """Try every size. Returns the middle of the best match, or None."""
        best = None
        best_score = self.threshold(name)
        for template in self.templates[name]:
            h, w = template.shape
            if gray.shape[0] < h or gray.shape[1] < w:
                continue
            _, score, _, loc = cv2.minMaxLoc(cv2.matchTemplate(gray, template, cv2.TM_CCOEFF_NORMED))
            if score >= best_score:
                best_score = score
                best = (int((loc[0] + w / 2) * 2), int((loc[1] + h / 2) * 2))
                self.known[name] = template, *loc
        return best

    def rod(self, frame):
        """Where to click the rod, or None."""
        return self.match(self.prepare(frame), 'rod')

    def cast(self, frame):
        gray = self.prepare(frame)
        return self.match_known(gray, 'cast') or self.match(gray, 'cast') is not None

    def fish(self, frame):
        gray = self.prepare(frame)
        names = 'click_fast', 'fish'
        if any(self.match_known(gray, name) for name in names):
            return True
        now = time.monotonic()
        if any(name in self.known for name in names) and now - self.last_full < FULL_SEARCH_EVERY:
            return False
        self.last_full = now
        return any(self.match(gray, name) is not None for name in names)


# --- Macro --------------------------------------------------------------------
class Macro:
    def __init__(self, config):
        self.config = config
        self.detector = None         # Set once the pictures load
        self.vision_error = ''
        self.lock = threading.RLock()
        self.running = False
        self.closed = False
        self.held = False
        self.window = None
        self.generation = 0          # Goes up on every start and pause
        self.click_until = 0         # Click fast until this time
        self.click_generation = -1
        self.last_input = 0
        self.status = 'Ready'
        self.problem = False         # Show the status in red
        # 'idle', 'running' or 'paused'
        self.fish_state = 'idle'
        self.elapsed_before = 0.0
        self.run_since = None
        self.fish_loops = 0          # Fish caught
        # Bat switcher
        self.bat_on = False
        self.bat_keys = [k for k in BAT_KEYS if k in config.get('bat_keys', BAT_KEYS)]
        self.bat_delay = clamp_delay(config.get('bat_delay_ms', BAT_DELAY_DEFAULT))
        self.bat_presses = self.bat_loops = self.bat_index = 0
        self.bat_current = None
        self.bat_note = ''
        self.bat_problem = False     # Show the note in red
        # Auto clicker
        self.clicker_on = False
        self.clicker_interval = clamp_interval(config.get('clicker_interval_ms', CLICKER_DEFAULT_MS))
        self.clicker_fixed = config.get('clicker_mode') == 'fixed'
        self.clicker_x = int(config.get('clicker_x', 0))
        self.clicker_y = int(config.get('clicker_y', 0))
        self.clicker_clicks = 0
        self.clicker_note = ''
        self.clicker_problem = False
        self.clicker_covered = False   # The panel is over the click spot
        # When off, its hotkey does nothing
        self.clicker_enabled = bool(config.get('clicker_enabled', True))

    # State ---------------------------------------------------------------
    def busy_with_other(self, mode):
        """Name of the other running mode, or ''."""
        if mode != 'fish' and self.running:
            return 'Fishing'
        if mode != 'bat' and self.bat_on:
            return 'Bat switcher'
        if mode != 'clicker' and self.clicker_on:
            return 'Auto clicker'
        return ''

    def focused(self):
        return is_focused(self.window)

    def active(self, generation):
        return self.running and generation == self.generation and not self.closed

    def start(self):
        with self.lock:
            if self.running:
                return
            if self.vision_error:         # Pictures failed to load
                self.status, self.problem = self.vision_error, True
                return
            if self.busy_with_other('fish'):   # Another mode is running
                return
        hwnd, error = focus_roblox()   # Can take a moment
        if not hwnd:
            self.status, self.problem = error, True
            return
        with self.lock:
            if self.running or self.busy_with_other('fish'):
                return
            self.window = hwnd
            self.last_input = time.monotonic()
            self.generation += 1
            self.running = True
            self.status, self.problem = 'Starting…', False
            if self.fish_state == 'idle':   # New run: reset the numbers
                self.elapsed_before, self.fish_loops = 0.0, 0
            self.fish_state, self.run_since = 'running', time.monotonic()

    def pause(self, status='Paused', problem=False):
        with self.lock:
            if self.run_since is not None:
                self.elapsed_before += time.monotonic() - self.run_since
                self.run_since = None
            if self.fish_state == 'running':
                self.fish_state = 'paused'
            self.running = False
            self.click_until = 0
            self.generation += 1
            self.release()
            self.status, self.problem = status, problem

    def stop(self):
        """Stop, but keep showing the time and loops."""
        with self.lock:
            if self.fish_state != 'idle':
                self.pause('Stopped, showing your last run')
                self.fish_state = 'idle'

    def elapsed(self):
        with self.lock:
            running_for = time.monotonic() - self.run_since if self.run_since is not None else 0
            return self.elapsed_before + running_for

    # Bat switcher -------------------------------------------------------
    def set_bat(self, on, note='', problem=False):
        """Turn the bat switcher on or off."""
        turning_on = on and not self.bat_on
        if turning_on:
            if self.busy_with_other('bat') or not self.bat_keys:
                return False
            hwnd, error = focus_roblox()
            if not hwnd:
                self.bat_note, self.bat_problem = error, True
                return False
        with self.lock:
            if on and self.busy_with_other('bat'):
                return False
            if turning_on:
                self.window = hwnd
                self.bat_index, self.bat_presses, self.bat_loops = 0, 0, 0
            self.bat_on = on
            self.bat_current = None
            self.bat_note, self.bat_problem = note, problem
            return True

    def bat_worker(self):
        while not self.closed:
            try:
                with self.lock:
                    keys = [k for k in BAT_KEYS if k in self.bat_keys]
                    ready = self.bat_on and bool(keys)
                    if ready and not self.focused():
                        self.set_bat(False, 'Game lost focus, turned off')
                        ready = False
                    if ready:
                        key = keys[self.bat_index % len(keys)]
                        self.bat_current = key
                if not ready:
                    time.sleep(.02)
                    continue
                press_key(key)
                with self.lock:
                    self.bat_index += 1
                    self.bat_presses += 1
                    if self.bat_index % len(keys) == 0:
                        self.bat_loops += 1
                deadline = time.monotonic() + self.bat_delay / 1000
                while self.bat_on and not self.closed and time.monotonic() < deadline:
                    time.sleep(.005)
            except Exception as exc:
                self.set_bat(False, str(exc), True)

    # Auto clicker -------------------------------------------------------
    def set_clicker(self, on, note='', problem=False):
        """Turn the auto clicker on or off."""
        turning_on = on and not self.clicker_on
        if turning_on:
            if not self.clicker_enabled or self.busy_with_other('clicker'):
                return False
            hwnd, error = focus_roblox()
            if not hwnd:
                self.clicker_note, self.clicker_problem = error, True
                return False
        with self.lock:
            if on and self.busy_with_other('clicker'):
                return False
            if turning_on:
                self.window = hwnd
                self.clicker_clicks = 0
            self.clicker_on = on
            self.clicker_note, self.clicker_problem = note, problem
            self.clicker_covered = False
            if not on:
                self.release()
            return True

    def clicker_worker(self):
        next_click = 0
        while not self.closed:
            try:
                with self.lock:
                    ready = self.clicker_on
                    if ready and not self.focused():
                        self.set_clicker(False, 'Game lost focus, turned off')
                        ready = False
                    target = (self.clicker_x, self.clicker_y) if self.clicker_fixed else None
                    interval = self.clicker_interval / 1000
                if not ready:
                    next_click = 0
                    time.sleep(.02)
                    continue
                now = time.monotonic()
                if now < next_click:
                    time.sleep(min(.005, next_click - now))
                    continue
                # Don't click our own panel
                self.clicker_covered = on_panel(*(target or cursor_pos()))
                if self.clicker_covered:
                    time.sleep(.02)
                    continue
                if target:
                    move_mouse(*target)
                with self.lock:
                    if not self.clicker_on:
                        continue
                    mouse_down()
                    self.held = True   # So it always gets released
                time.sleep(CLICK_DOWN)
                self.release()
                with self.lock:
                    self.clicker_clicks += 1
                next_click = (next_click or now) + interval   # Keep a steady speed
                if next_click < now:                             # Too far behind: start fresh
                    next_click = now + interval
            except Exception as exc:
                self.set_clicker(False, str(exc), True)

    def bounds(self):
        bounds = window_bounds(self.window)
        if not bounds:
            raise RuntimeError('Cannot read game window bounds')
        return bounds

    # Input ---------------------------------------------------------------
    def release(self):
        with self.lock:
            if self.held:
                mouse_up()
                self.held = False
                self.last_input = time.monotonic()

    def press(self, generation, hold=False, position=None, move_only=False):
        """Move to a spot and click. `hold` keeps the button down."""
        def active():
            if not self.active(generation):
                return False
            if not self.focused():
                self.pause(LOST_FOCUS)
                return False
            return True

        if not active():
            return
        bounds = self.bounds()
        if position is not None:
            x, y = position[0] + bounds['left'], position[1] + bounds['top']
        else:
            x, y = self.config['click_position']
            if self.config['coordinate_origin'] == 'client':
                origin_x, origin_y = client_origin(self.window)
                x, y = x + origin_x, y + origin_y
            else:
                x, y = x + bounds['left'], y + bounds['top']
        if not (bounds['left'] <= x < bounds['left'] + bounds['width'] and
                bounds['top'] <= y < bounds['top'] + bounds['height']):
            raise RuntimeError('Click position is outside game window; edit config.json')

        def click():
            with self.lock:
                if not active():
                    return
                mouse_down()
                self.held = True
                if not hold:
                    self.release()

        if move_only:
            return move_to(x, y, active)
        if not move_to(x, y, active):
            return
        if position is None:
            click()
        elif wait_active(SETTLE, active):
            click()
            wait_active(AFTER_CLICK, active)

    def toggle_inventory(self, generation):
        """Open or close the inventory with `."""
        if not self.active(generation) or not self.focused():
            return False
        press_key('`')
        self.last_input = time.monotonic()
        return True

    # Threads -------------------------------------------------------------
    def click_worker(self):
        """Clicks fast while a fish is on."""
        next_click = 0
        while not self.closed:
            try:
                now = time.monotonic()
                with self.lock:
                    ready = self.active(self.click_generation) and now < self.click_until
                    if ready and not self.focused():
                        self.pause(LOST_FOCUS)
                        ready = False
                    ready = ready and now >= next_click
                    if ready:
                        mouse_down()
                        self.held = True
                if ready:
                    time.sleep(CLICK_DOWN)  # Hold long enough for the game to notice
                    self.release()
                    next_click = now + 1 / self.config['clicks_per_second']
                else:
                    time.sleep(.001 if self.running else .025)
            except Exception as exc:
                self.pause(str(exc), True)
        self.release()

    def worker(self):
        """The fishing loop: cast, wait, reel, repeat. Equips the rod if needed."""
        cfg = self.config
        try:
            load_vision()
            self.detector = Detector(cfg)
        except Exception as exc:      # Show the error
            self.vision_error = f'Fishing unavailable: {exc}, then reopen the macro'
            self.pause(self.vision_error, True)
            return
        with mss.MSS() as capture:
            generation = -1
            phase = last_phase = 'move_init'
            started = phase_since = time.monotonic()
            missing_since = None
            retried = False
            while not self.closed:
                if not self.running:
                    time.sleep(.025)
                    continue
                try:
                    if not self.focused() or is_minimized(self.window):
                        self.pause(LOST_FOCUS)
                        continue
                    if generation != self.generation:  # Just started or resumed
                        generation = self.generation
                        phase, started = 'move_init', time.monotonic()
                        missing_since = None
                    if phase != last_phase:
                        last_phase, phase_since = phase, time.monotonic()
                    if time.monotonic() - max(phase_since, self.last_input) > IDLE_RESTART:
                        self.click_until = 0
                        self.release()
                        phase, started = 'move_init', time.monotonic()
                        phase_since = started
                        self.status = f'Stuck for {IDLE_RESTART}s, restarting'
                        continue

                    # Steps that don't need a screenshot ---------------------------
                    if phase in ('move_init', 'move_verify'):
                        next_phase = 'init' if phase == 'move_init' else 'verify_cast'
                        if self.press(generation, move_only=True):
                            phase, started = 'settle_' + next_phase, time.monotonic()
                        continue
                    if phase.startswith('settle_'):
                        if time.monotonic() - started < SETTLE:
                            time.sleep(POLL)
                            continue
                        phase, started = phase.removeprefix('settle_'), time.monotonic()
                    if phase == 'cast':
                        if time.monotonic() - started >= cfg['hold_seconds']:
                            self.release()
                            phase, started = 'wait', time.monotonic()
                            self.status = 'Released, waiting for fish'
                        else:
                            time.sleep(POLL)
                        continue

                    bounds = self.bounds()
                    frame = np.array(capture.grab(bounds))[:, :, :3]
                    now = time.monotonic()
                    if not self.active(generation):  # Stopped in the meantime
                        continue

                    # Steps that look at the screen --------------------------------
                    if phase == 'init':
                        if self.detector.cast(frame):
                            self.press(generation, hold=True)
                            phase, started = 'cast', time.monotonic()
                            self.status = f"Holding for {cfg['hold_seconds']:g} seconds"
                        elif now - started >= CAST_MISSING_GRACE:
                            if self.toggle_inventory(generation):
                                phase, started, retried = 'equip', time.monotonic(), False
                                self.status = 'Opened inventory, looking for rod'

                    elif phase == 'equip':
                        if now - started >= INVENTORY_DELAY:
                            rod = self.detector.rod(frame)
                            if rod is not None:
                                self.press(generation, position=rod)
                                phase, started = 'equipped', time.monotonic()
                            elif now - started > ROD_SEARCH:
                                # It may have been open already, so press again
                                if not retried and self.toggle_inventory(generation):
                                    retried, started = True, time.monotonic()
                                elif retried:
                                    phase, started = 'move_init', now

                    elif phase == 'equipped':
                        if now - started >= INVENTORY_DELAY and self.toggle_inventory(generation):
                            phase, started = 'move_verify', time.monotonic()

                    elif phase == 'verify_cast':
                        if (self.detector.cast(frame)
                                or now - started > VERIFY_CAST_TIMEOUT):
                            phase, started = 'move_init', now

                    elif phase == 'wait':
                        if self.detector.fish(frame):
                            phase, started = 'reel', now
                            missing_since = None
                        elif now - started > cfg['fish_wait_timeout_seconds']:
                            phase, started = 'move_init', now
                            self.status = 'Fish timeout, recasting'

                    elif phase == 'reel':
                        self.status = 'Fish detected, clicking fast'
                        if now - started > cfg['reel_timeout_seconds']:
                            self.click_until = 0
                            phase, started = 'move_init', now
                        elif self.detector.fish(frame):
                            missing_since = None
                            with self.lock:
                                if self.active(generation):
                                    self.click_generation = generation
                                    self.click_until = time.monotonic() + CLICK_BURST
                        else:             # May come back, so keep clicking
                            missing_since = missing_since or now
                            if now - missing_since >= cfg['fish_disappear_seconds']:
                                self.click_until = 0
                                phase, started = 'cooldown', now
                                self.fish_loops += 1
                                self.status = 'Fish gone, preparing next cast'

                    elif phase == 'cooldown':
                        if now - started >= cfg['repeat_delay_seconds']:
                            phase, started = 'move_init', now

                    time.sleep(POLL)
                except Exception as exc:
                    self.pause(str(exc), True)
                    time.sleep(.1)
        self.release()


# --- UI: control panel window and hotkeys ---------------------------------------
class Panel:

    def __init__(self, config, macro, notice=''):
        self._config = config
        self._macro = macro
        self._notice = notice        # Message shown at the top
        self._save_lock = threading.Lock()   # Only one save at a time
        self._window = None
        self._listening = False      # Setting a new hotkey
        self._picking = False        # Waiting for a click to set the spot
        saved = config.get('hotkeys', {})
        config['hotkeys'] = {action: saved[action] if parse_hotkey(saved.get(action, '')) else default
                             for action, default in DEFAULT_HOTKEYS.items()}
        self._hotkeys = {a: parse_hotkey(c) for a, c in config['hotkeys'].items()}
        self._before_reset = None    # For "Undo reset"

    # Page API --------------------------------------------------------------
    def state(self):
        m = self._macro
        with m.lock:
            return {
                'fish': m.fish_state,
                'loops': m.fish_loops,
                'running': m.running,
                'notice': self._notice,
                'status': m.status,
                'problem': m.problem,
                'broken': bool(m.vision_error),
                'elapsed': int(m.elapsed()),
                'bat': {'on': m.bat_on, 'keys': list(m.bat_keys), 'delay': m.bat_delay,
                        'presses': m.bat_presses, 'loops': m.bat_loops,
                        'current': m.bat_current, 'note': m.bat_note, 'problem': m.bat_problem},
                'clicker': {'on': m.clicker_on, 'interval': m.clicker_interval,
                            'fixed': m.clicker_fixed, 'x': m.clicker_x, 'y': m.clicker_y,
                            'clicks': m.clicker_clicks, 'note': m.clicker_note,
                            'problem': m.clicker_problem, 'covered': m.clicker_covered,
                            'picking': self._picking, 'enabled': m.clicker_enabled},
                'hotkeys': dict(self._config['hotkeys']),
                'game_only': [a for a, parsed in self._hotkeys.items() if types_text(parsed)],
                'can_reset': self._config['hotkeys'] != DEFAULT_HOTKEYS,
                'can_undo_reset': self._before_reset is not None,
            }

    # Buttons do the same as their hotkeys
    def start(self):
        self._on_hotkey('start')
        return self.state()

    def pause(self):
        self._on_hotkey('pause')
        return self.state()

    def stop(self):
        self._on_hotkey('stop')
        return self.state()

    def set_bat(self, on):
        self._macro.set_bat(bool(on))
        return self.state()

    def set_bat_keys(self, keys):
        m = self._macro
        m.bat_keys = [k for k in BAT_KEYS if k in keys]
        if m.bat_on and not m.bat_keys:
            m.set_bat(False)
        self._save()
        return self.state()

    def set_bat_delay(self, ms):
        self._macro.bat_delay = clamp_delay(ms)
        self._save()
        return self.state()

    def clicker_start(self):
        self._macro.set_clicker(True)
        return self.state()

    def clicker_stop(self):
        self._macro.set_clicker(False)
        return self.state()

    def set_clicker_enabled(self, enabled):
        m = self._macro
        m.clicker_enabled = bool(enabled)
        if not enabled:
            m.set_clicker(False)
            self._picking = False
        self._save()
        return self.state()

    def set_clicker_interval(self, ms):
        self._macro.clicker_interval = clamp_interval(float(ms))
        self._save()
        return self.state()

    def set_clicker_fixed(self, fixed):
        self._macro.clicker_fixed = bool(fixed)
        self._save()
        return self.state()

    def set_clicker_xy(self, x, y):
        self._macro.clicker_x, self._macro.clicker_y = int(float(x)), int(float(y))
        self._macro.clicker_fixed = True
        self._save()
        return self.state()

    def pick_location(self):
        """The next click anywhere sets the click spot."""
        # Press again to cancel
        self._picking = self._macro.clicker_enabled and not self._picking
        return self.state()

    def set_hotkey(self, action, combo):
        """Returns an error message, or '' if saved."""
        parsed = parse_hotkey(combo)
        if action not in DEFAULT_HOTKEYS or not parsed:
            return f"{combo} can't be used as a hotkey"
        for other, existing in self._config['hotkeys'].items():
            if other != action and parse_hotkey(existing) == parsed:
                return f'{combo} is already used by {HOTKEY_NAMES[other]}'
        self._config['hotkeys'][action] = combo
        self._hotkeys[action] = parsed
        self._before_reset = None
        self._save()
        return ''

    def _replace_hotkeys(self, hotkeys):
        self._config['hotkeys'] = dict(hotkeys)
        self._hotkeys = {a: parse_hotkey(c) for a, c in hotkeys.items()}
        self._save()

    def reset_hotkeys(self):
        self._before_reset = self._config['hotkeys']
        self._replace_hotkeys(DEFAULT_HOTKEYS)
        return self.state()

    def undo_reset(self):
        if self._before_reset:
            self._replace_hotkeys(self._before_reset)
            self._before_reset = None
        return self.state()

    def set_listening(self, on):
        self._listening = bool(on)

    def window_action(self, action):
        if action == 'close':
            self._shutdown()
            return None
        elif action == 'min':
            self._window.minimize()
        return self.state()

    def set_size(self, width, height):
        resize_panel(width, height)

    # Internal --------------------------------------------------------------
    def _hotkey_allowed(self, action):
        """Keys you type with only work while Roblox is in front."""
        game = find_game()
        return not types_text(self._hotkeys[action]) or bool(game and is_focused(game))

    def _on_hotkey(self, action):
        m = self._macro
        if action == 'start':
            m.start()
        elif action == 'pause':
            if m.running:
                m.pause()
        elif action == 'stop':
            m.stop()
        elif action == 'bat':
            m.set_bat(not m.bat_on)
        elif action == 'clicker':
            m.set_clicker(not m.clicker_on)

    def _save(self):
        m = self._macro
        self._config['bat_keys'] = list(m.bat_keys)
        self._config['bat_delay_ms'] = m.bat_delay
        self._config['clicker_interval_ms'] = m.clicker_interval
        self._config['clicker_mode'] = 'fixed' if m.clicker_fixed else 'cursor'
        self._config['clicker_x'], self._config['clicker_y'] = m.clicker_x, m.clicker_y
        self._config['clicker_enabled'] = m.clicker_enabled
        try:
            with self._save_lock:
                save_config(self._config)
            self._notice = ''
        except OSError as exc:       # Keep running anyway
            self._notice = f"Couldn't save your settings ({exc.strerror})"

    def _poll(self):
        was_down = {}
        button_was_down = True       # Ignore the click on "Pick" itself
        hidden = False
        while not self._macro.closed:
            time.sleep(.02)
            try:
                button_down = left_button_down()
                picked = self._picking and button_down and not button_was_down
                button_was_down = button_down
                if picked:
                    x, y = cursor_pos()
                    if not on_panel(x, y):   # Ignore clicks on the panel
                        self._picking = False
                        self.set_clicker_xy(x, y)

                # Hide the panel from captures while fishing, so it can't cover the fish
                if hidden != self._macro.running:
                    hidden = self._macro.running
                    user32.SetWindowDisplayAffinity(
                        find_panel(), WDA_EXCLUDEFROMCAPTURE if hidden else WDA_NONE)

                if self._listening:
                    # Setting a new hotkey: don't fire anything
                    was_down = dict.fromkeys(self._hotkeys, True)
                    continue
                down = {action: hotkey_down(parsed) for action, parsed in self._hotkeys.items()}
                pressed = [action for action, is_down in down.items()
                           if is_down and not was_down.get(action)]
                was_down = down
                for action in pressed:
                    if self._hotkey_allowed(action):
                        self._on_hotkey(action)
            except Exception as exc:         # Keep the hotkeys working
                self._notice = f'Hotkey problem: {exc}'

    def _shutdown(self):
        m = self._macro
        if m.closed:
            return
        m.pause('Exiting')
        m.set_bat(False)
        m.set_clicker(False)
        m.closed = True
        self._window.destroy()


def main():
    # Use our own taskbar icon, not Python's
    C.windll.shell32.SetCurrentProcessExplicitAppUserModelID('StealAEgg.Macro')
    config, notice = load_config()
    macro = Macro(config)
    panel = Panel(config, macro, notice)
    panel._window = webview.create_window(
        # Load the page straight from disk (faster)
        PANEL_TITLE, (ROOT / 'ui' / 'index.html').as_uri(), js_api=panel,
        width=PANEL_SIZE[0], height=PANEL_SIZE[1], resizable=False,
        min_size=(200, 40), frameless=True, easy_drag=False, on_top=True, background_color='#0e0d12')
    panel._window.events.closed += panel._shutdown
    # Fix the size once the window shows
    panel._window.events.shown += lambda: resize_panel(*PANEL_SIZE)

    threads = [threading.Thread(target=target, daemon=True)
               for target in (macro.worker, macro.click_worker, macro.bat_worker,
                              macro.clicker_worker)]
    for thread in threads:
        thread.start()
    try:
        # Runs until the window closes. Reusing the profile starts faster
        webview.start(panel._poll, private_mode=False, storage_path=str(ROOT / '.webview'),
                      icon=str(ROOT / 'ui' / 'icon.ico'))
    finally:
        macro.closed = True
        macro.pause('Exiting')
        macro.set_bat(False)
        macro.set_clicker(False)
        for thread in threads:
            thread.join(timeout=2)


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:     # Show why it did not open
        user32.MessageBoxW(None, f"The macro couldn't open.\n\n{exc}", PANEL_TITLE, 0x10)
        raise
