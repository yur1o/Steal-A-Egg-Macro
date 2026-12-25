"""Steal A Egg Macro: a Windows macro for Roblox with an HTML control panel (pywebview).

Starting anything focuses the Roblox window first.
"""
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
CONFIG_PATH = ROOT / 'config.json'               # Your settings, made on the first start
DEFAULT_CONFIG_PATH = ROOT / 'config.default.json'

# --- Control panel / bat switcher ----------------------------------------------
DEFAULT_HOTKEYS = {'start': 'F6', 'pause': 'F7', 'stop': 'F8', 'bat': 'F', 'clicker': 'CapsLock'}
BAT_KEYS = ['1', '3', '4', '5', '6', '7', '8', '9', '0']   # Loop order; no 2
BAT_DELAY_MIN, BAT_DELAY_MAX, BAT_DELAY_DEFAULT = 50, 1000, 150
# Auto clicker interval: 10 ms floor so it can't flood the PC, 99 h ceiling.
CLICKER_MIN_MS, CLICKER_MAX_MS, CLICKER_DEFAULT_MS = 10, 99 * 3600 * 1000, 100
HOTKEY_NAMES = {'start': 'Start fishing', 'pause': 'Pause fishing', 'stop': 'Stop fishing',
                'bat': 'Bat switcher', 'clicker': 'Auto clicker'}   # As shown in the panel
PANEL_SIZE = (520, 800)     # At start-up only; the page then asks for the size it needs
PANEL_TITLE = 'Steal A Egg Macro'

# --- Timing (seconds) ---------------------------------------------------------
POLL = .008                 # Main loop / wait granularity
SETTLE = .2                 # Pause after moving the mouse so the game sees the hover
AFTER_CLICK = .1            # Pause after clicking a detected target
CLICK_DOWN = .004           # How long each fast click holds the button
CLICK_BURST = .6            # Fast clicking continues this long after the fish was last seen
CAST_MISSING_GRACE = .8     # Wait this long for "Hold to Cast" before opening the inventory
INVENTORY_DELAY = .5        # Let the inventory open/close animation finish
ROD_SEARCH = 3              # Look for the rod this long before toggling the inventory again
VERIFY_CAST_TIMEOUT = 5     # After equipping, wait this long for "Hold to Cast"
IDLE_RESTART = 30           # No step change and no input this long = stuck, restart cycle

# --- Image matching -----------------------------------------------------------
MATCH_THRESHOLD = .78       # For everything except the fish (that one is in config.json)
EXTRA_SCALES = [.85, .9, .95, 1.05, 1.1, 1.15]
ROD_IMAGE = 'rod_reference.png'
FISH_ICON_BOX = (537, 65, 638, 143)   # (left, top, right, bottom) in fish_reference.png
CLICK_FAST_BOX = (386, 0, 635, 48)    # Fixed words only; skip the counter and animated fish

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
    user32.SetProcessDpiAwarenessContext(C.c_void_p(-4))  # Per-monitor aware v2
except (AttributeError, OSError):
    user32.SetProcessDPIAware()

# Avoid the library's default pause on every one-pixel step.
pydirectinput.PAUSE = 0


# --- Game window ------------------------------------------------------------------
def windows_titled(title):
    """Top-level windows with this title. Explorer keeps leftover "tab proxy" windows that
    copy an app's title, even after it closed, so the title alone isn't enough."""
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
    # Windows only lets the foreground app hand focus away; joining its input
    # thread lets hotkeys pressed in other apps switch to the game too.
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
    """Virtual-key code for a key name from the panel ('F6', 'F', 'Space', '`'), or None."""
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
    return key_down(0x01)   # VK_LBUTTON: the physical left mouse button


def types_text(parsed):
    """True for keys people also type with: anything but F1-F24 without Ctrl or Alt."""
    mods, code = parsed
    return not mods & {'Ctrl', 'Alt'} and not 0x70 <= code <= 0x87


# --- Panel window -------------------------------------------------------------------
class MonitorInfo(C.Structure):
    _fields_ = [('size', W.DWORD), ('monitor', W.RECT), ('work', W.RECT), ('flags', W.DWORD)]


user32.GetMonitorInfoW.argtypes = [W.HMONITOR, C.POINTER(MonitorInfo)]


def find_panel():
    """This process's own panel window, or None."""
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
    """Resize in CSS pixels without taking focus from the game (pywebview's resize takes it,
    which would pause the macro). A growing panel is kept on its screen."""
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
    """Glide one pixel at a time so the game registers the movement."""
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
    """Sleep for `seconds`, bailing out early if the macro stops."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if not active():
            return False
        time.sleep(POLL)
    return active()


# --- Hotkeys --------------------------------------------------------------------
def parse_hotkey(combo):
    """'Ctrl+Shift+F6' -> (frozenset of modifier names, key code), or None."""
    if not combo:
        return None
    parts = combo.split('+')
    if parts[-1] == '':                  # The '+' key itself, e.g. 'Shift++'
        mods, key = [p for p in parts if p], '+'
    else:
        mods, key = parts[:-1], parts[-1]
    if any(m not in MODIFIERS for m in mods):
        return None
    code = key_code(key)
    return (frozenset(mods), code) if code is not None else None


def hotkey_down(parsed):
    # Modifiers must match exactly, so a plain F does not fire on Ctrl+F.
    mods, code = parsed
    return key_down(code) and modifiers_down() == mods


# --- Roblox window --------------------------------------------------------------
def focus_roblox():
    """Bring the Roblox window to the front. Returns (handle, '') or (None, reason)."""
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


def clamp_delay(ms):
    return max(BAT_DELAY_MIN, min(BAT_DELAY_MAX, int(round(ms))))


def clamp_interval(ms):
    return max(CLICKER_MIN_MS, min(CLICKER_MAX_MS, int(round(ms))))


# --- Image detection ----------------------------------------------------------
# OpenCV, NumPy and mss take ~0.35 s to import, so the fishing worker loads them in
# the background while the panel opens (see load_vision), instead of before it.
cv2 = np = mss = None


def load_vision():
    global cv2, np, mss
    import cv2
    import mss
    import numpy as np


def load_gray(name, crop=None, from_color=False):
    # from_color converts like the live frames do; the other templates were tuned
    # with OpenCV's direct grayscale decode, which gives slightly different pixels.
    image = cv2.imread(str(ASSETS / name), cv2.IMREAD_COLOR if from_color else cv2.IMREAD_GRAYSCALE)
    if image is None and name == ROD_IMAGE:   # Not shipped: everyone adds their own
        raise RuntimeError(f'Add a picture of your rod as assets/{name}')
    if image is None:
        raise RuntimeError(f'Put back assets/{name}')
    if crop:
        left, top, right, bottom = crop
        image = image[top:bottom, left:right]
    return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if from_color else image


def scaled(image, scales):
    # Frames are matched at half size, so templates are shrunk to match.
    return [cv2.resize(image, None, fx=s * .5, fy=s * .5) for s in scales]


class Detector:
    def __init__(self, config):
        self.fish_threshold = config['fish_threshold']
        scales = config['fish_scales']
        wide_scales = sorted(set(scales + EXTRA_SCALES))
        self.templates = {
            # Fish appearance can change with the animated glow.
            'fish': scaled(load_gray('fish_reference.png', FISH_ICON_BOX, from_color=True), scales),
            'click_fast': scaled(load_gray('click_fast_reference.png', CLICK_FAST_BOX), wide_scales),
            'rod': scaled(load_gray(ROD_IMAGE), scales),
            # Two looks of the "Hold to Cast" banner: the original and a smaller live one.
            'cast': (scaled(load_gray('cast_reference.png'), scales)
                     + scaled(load_gray('cast_small_reference.png'), wide_scales)),
        }

    @staticmethod
    def prepare(frame):
        return cv2.cvtColor(cv2.resize(frame, None, fx=.5, fy=.5), cv2.COLOR_BGR2GRAY)

    def match(self, gray, name):
        """Best match centre in full-size frame coordinates, or None."""
        best = None
        best_score = self.fish_threshold if name == 'fish' else MATCH_THRESHOLD
        for template in self.templates[name]:
            h, w = template.shape
            if gray.shape[0] < h or gray.shape[1] < w:
                continue
            _, score, _, loc = cv2.minMaxLoc(cv2.matchTemplate(gray, template, cv2.TM_CCOEFF_NORMED))
            if score >= best_score:
                best_score = score
                best = (int((loc[0] + w / 2) * 2), int((loc[1] + h / 2) * 2))
        return best

    def find(self, frame, name='fish'):
        return self.match(self.prepare(frame), name)

    def fish(self, frame):
        gray = self.prepare(frame)
        return self.match(gray, 'click_fast') is not None or self.match(gray, 'fish') is not None


# --- Macro --------------------------------------------------------------------
class Macro:
    def __init__(self, config):
        self.config = config
        self.detector = None         # Built by the worker thread at start-up (load_vision)
        self.vision_error = ''
        self.lock = threading.RLock()
        self.running = False
        self.closed = False
        self.held = False
        self.window = None
        self.generation = 0          # Bumped on every start/pause so stale work stops
        self.click_until = 0         # Fast clicking runs until this monotonic time
        self.click_generation = -1
        self.last_input = 0
        self.status = 'Ready'
        self.problem = False         # The status is an error (shown in red)
        # Fishing timer for the panel: 'idle' (stopped) / 'running' / 'paused'.
        self.fish_state = 'idle'
        self.elapsed_before = 0.0
        self.run_since = None
        self.fish_loops = 0          # Fishing loops finished (fish reeled until it left)
        # Bat switcher: presses the picked keys in order while the game is focused.
        self.bat_on = False
        self.bat_keys = [k for k in BAT_KEYS if k in config.get('bat_keys', BAT_KEYS)]
        self.bat_delay = clamp_delay(config.get('bat_delay_ms', BAT_DELAY_DEFAULT))
        self.bat_presses = self.bat_loops = self.bat_index = 0
        self.bat_current = None
        self.bat_note = ''
        self.bat_problem = False     # The note is an error (shown in red)
        # Auto clicker: left-clicks every interval, at the cursor or at a fixed spot.
        self.clicker_on = False
        self.clicker_interval = clamp_interval(config.get('clicker_interval_ms', CLICKER_DEFAULT_MS))
        self.clicker_fixed = config.get('clicker_mode') == 'fixed'
        self.clicker_x = int(config.get('clicker_x', 0))
        self.clicker_y = int(config.get('clicker_y', 0))
        self.clicker_clicks = 0
        self.clicker_note = ''
        self.clicker_problem = False
        self.clicker_covered = False   # The panel is over the click spot, so clicking waits
        # Disabled = can't start and its hotkey does nothing (so Caps Lock works normally).
        self.clicker_enabled = bool(config.get('clicker_enabled', True))

    # State ---------------------------------------------------------------
    def busy_with_other(self, mode):
        """Name of the other mode that is running, or ''. Only one mode runs at a time."""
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
            if self.vision_error:         # Image references failed to load at start-up
                self.status, self.problem = self.vision_error, True
                return
            if self.busy_with_other('fish'):   # The panel says which mode to stop
                return
        hwnd, error = focus_roblox()   # Outside the lock: it waits for the focus switch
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
            if self.fish_state == 'idle':   # A new run; the last one stayed visible until now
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
        """End the run. Its time and loops stay visible until the next start."""
        with self.lock:
            if self.fish_state != 'idle':
                self.pause('Stopped, showing your last run')
                self.fish_state = 'idle'

    def elapsed(self):
        with self.lock:
            running_for = time.monotonic() - self.run_since if self.run_since is not None else 0
            return self.elapsed_before + running_for

    # Bat switcher -------------------------------------------------------
    def set_bat(self, on, note=''):
        """Turn the bat switcher on/off. Refuses to turn on while another mode runs."""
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
            self.bat_note, self.bat_problem = note, False
            return True

    def bat_worker(self):
        while not self.closed:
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

    # Auto clicker -------------------------------------------------------
    def set_clicker(self, on, note='', problem=False):
        """Turn the auto clicker on/off. Refuses to turn on while another mode runs."""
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
                # Clicking the panel itself would take focus from the game and stop the clicker.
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
                    self.held = True   # So pause/stop/shutdown always release it
                time.sleep(CLICK_DOWN)
                self.release()
                with self.lock:
                    self.clicker_clicks += 1
                next_click = (next_click or now) + interval   # Steady rhythm
                if next_click < now:                             # Fell far behind: restart it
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
        """Move to `position` (window-relative, e.g. a detected target) or to the
        configured click spot, then click. `hold` keeps the button down."""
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
        """Backquote opens/closes the inventory."""
        if not self.active(generation) or not self.focused():
            return False
        press_key('`')
        self.last_input = time.monotonic()
        return True

    # Threads -------------------------------------------------------------
    def click_worker(self):
        """Fast clicking, kept independent of screen capture/template matching."""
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
                    time.sleep(CLICK_DOWN)  # Give the game a detectable down interval.
                    self.release()
                    next_click = now + 1 / self.config['clicks_per_second']
                else:
                    time.sleep(.001 if self.running else .025)
            except Exception as exc:
                self.pause(str(exc), True)
        self.release()

    def worker(self):
        """The fishing cycle, as a state machine.

        move_init -> init -> cast -> wait -> reel -> cooldown -> move_init
        init without "Hold to Cast": equip -> equipped -> move_verify -> verify_cast -> move_init
        """
        cfg = self.config
        try:
            load_vision()
            self.detector = Detector(cfg)
        except Exception as exc:      # E.g. a missing reference image: show it, don't crash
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
                    if generation != self.generation:  # Fresh start or resume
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
                    if not self.active(generation):  # Hotkeys may have stopped this cycle.
                        continue

                    # Steps that look at the screen --------------------------------
                    if phase == 'init':
                        if self.detector.find(frame, 'cast') is not None:
                            self.press(generation, hold=True)
                            phase, started = 'cast', time.monotonic()
                            self.status = f"Holding for {cfg['hold_seconds']:g} seconds"
                        elif now - started >= CAST_MISSING_GRACE:
                            if self.toggle_inventory(generation):
                                phase, started, retried = 'equip', time.monotonic(), False
                                self.status = 'Opened inventory, looking for rod'

                    elif phase == 'equip':
                        if now - started >= INVENTORY_DELAY:
                            rod = self.detector.find(frame, 'rod')
                            if rod is not None:
                                self.press(generation, position=rod)
                                phase, started = 'equipped', time.monotonic()
                            elif now - started > ROD_SEARCH:
                                # Inventory may have been open already, so the toggle closed it.
                                if not retried and self.toggle_inventory(generation):
                                    retried, started = True, time.monotonic()
                                elif retried:
                                    phase, started = 'move_init', now

                    elif phase == 'equipped':
                        if now - started >= INVENTORY_DELAY and self.toggle_inventory(generation):
                            phase, started = 'move_verify', time.monotonic()

                    elif phase == 'verify_cast':
                        if (self.detector.find(frame, 'cast') is not None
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
                        else:
                            self.click_until = 0
                            missing_since = missing_since or now
                            if now - missing_since >= cfg['fish_disappear_seconds']:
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

    def __init__(self, config, macro):
        self._config = config
        self._macro = macro
        self._window = None
        self._listening = False      # Page is capturing a new hotkey; ignore hotkeys
        self._picking = False        # Next left click anywhere sets the auto clicker's spot
        saved = config.get('hotkeys', {})
        config['hotkeys'] = {action: saved[action] if parse_hotkey(saved.get(action, '')) else default
                             for action, default in DEFAULT_HOTKEYS.items()}
        self._hotkeys = {a: parse_hotkey(c) for a, c in config['hotkeys'].items()}
        self._before_reset = None    # Hotkeys to bring back with "Undo reset"

    # Page API --------------------------------------------------------------
    def state(self):
        m = self._macro
        with m.lock:
            return {
                'fish': m.fish_state,
                'loops': m.fish_loops,
                'running': m.running,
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

    # Panel buttons do exactly what their hotkeys do (starting focuses Roblox).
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
        """The next left click anywhere on screen becomes the fixed click spot."""
        # Pressing Pick again cancels
        self._picking = self._macro.clicker_enabled and not self._picking
        return self.state()

    def set_hotkey(self, action, combo):
        """Returns an error message, or '' when the new key was saved."""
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
        """Keys people type with (Q, CapsLock) only count while Roblox is in front."""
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
        CONFIG_PATH.write_text(json.dumps(self._config, indent=2) + '\n')

    def _poll(self):
        was_down = {}
        button_was_down = True       # Pick needs a fresh press, not the click on "Pick"
        hidden = False
        while not self._macro.closed:
            button_down = left_button_down()
            if self._picking and button_down and not button_was_down:
                x, y = cursor_pos()
                if not on_panel(x, y):       # Clicks on the panel itself don't count
                    self.set_clicker_xy(x, y)
                    self._picking = False
            button_was_down = button_down

            # While fishing, screen captures see the game behind the panel, so the panel can't
            # hide "Hold to Cast" or the fish. Otherwise it shows up in screenshots as usual.
            if hidden != self._macro.running:
                hidden = self._macro.running
                user32.SetWindowDisplayAffinity(
                    find_panel(), WDA_EXCLUDEFROMCAPTURE if hidden else WDA_NONE)

            if self._listening:
                # The page is capturing a new key: fire nothing, and count every key as
                # held so the one just bound only fires after it is released and pressed.
                was_down = dict.fromkeys(self._hotkeys, True)
            else:
                down = {action: hotkey_down(parsed) for action, parsed in self._hotkeys.items()}
                for action, is_down in down.items():
                    if is_down and not was_down.get(action) and self._hotkey_allowed(action):
                        self._on_hotkey(action)
                was_down = down
            time.sleep(.02)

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
    # Its own taskbar button and icon instead of being grouped under Python.
    C.windll.shell32.SetCurrentProcessExplicitAppUserModelID('StealAEgg.Macro')
    if not CONFIG_PATH.exists():
        CONFIG_PATH.write_text(DEFAULT_CONFIG_PATH.read_text())
    config = json.loads(CONFIG_PATH.read_text())
    if not 1 <= config['clicks_per_second'] <= 60:
        raise ValueError('clicks_per_second must be between 1 and 60')
    macro = Macro(config)
    panel = Panel(config, macro)
    panel._window = webview.create_window(
        # A file:// URL loads straight from disk; a plain path makes pywebview start
        # a local web server first.
        PANEL_TITLE, (ROOT / 'ui' / 'index.html').as_uri(), js_api=panel,
        width=PANEL_SIZE[0], height=PANEL_SIZE[1], resizable=False,
        min_size=(200, 40), frameless=True, easy_drag=False, on_top=True, background_color='#0e1115')
    panel._window.events.closed += panel._shutdown
    # pywebview sizes the form before removing its border, which then shrinks it to
    # the old inner area; resizing once it is shown gives the real panel size.
    panel._window.events.shown += lambda: resize_panel(*PANEL_SIZE)

    threads = [threading.Thread(target=target, daemon=True)
               for target in (macro.worker, macro.click_worker, macro.bat_worker,
                              macro.clicker_worker)]
    for thread in threads:
        thread.start()
    try:
        # Blocks on the main thread until the window closes. Reusing one browser profile
        # (instead of a fresh private one each launch) lets Edge start faster and cache fonts.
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
    main()
