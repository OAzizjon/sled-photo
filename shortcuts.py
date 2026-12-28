"""Optional tray process. Register two system hotkeys, adding Shift only on conflict."""
from contextlib import suppress
from pathlib import Path
import subprocess
import sys
import time

import win32api
import win32con as wc
import win32event
import win32gui as gui
import winerror

BASE = Path(__file__).resolve().parent
WINDOW = 'SledPhoto.Quick.2'
TITLE = 'След · Быстрый запуск'
MUTEX = 'Local\\' + WINDOW
CALLBACK = wc.WM_APP + 1
SHOW_STATUS = wc.WM_APP + 2
QUERY_STATUS = wc.WM_APP + 3
CAPTURE, OPEN, RETRY, EXIT = 1, 2, 3, 4
KEYS = {CAPTURE: 'S', OPEN: 'F'}
MODS = wc.MOD_CONTROL | wc.MOD_ALT
BACKUP = 0x100
BUSY = winerror.ERROR_HOTKEY_ALREADY_REGISTERED
# One positive 31-bit window reply per action. A zero reply is an old tray.
READY = 1 << 30
UNKNOWN = (1 << 15) - 1


def _code(code):
    return code if isinstance(code, int) and 0 < code < UNKNOWN else UNKNOWN


def _record(key, error, fallback_error):
    if not error:
        shortcut = 'Ctrl+Alt+' + key
    elif error == BUSY and not fallback_error:
        shortcut = 'Ctrl+Shift+Alt+' + key
    else:
        shortcut = None
    return dict(shortcut=shortcut, error=error, fallback_error=fallback_error)


def get_status(timeout_ms=800):
    """Return S/F registration reports, or None for a missing, old or unresponsive tray."""
    hwnd = _window()
    if not hwnd:
        return None
    records = {}
    deadline = time.monotonic() + timeout_ms / 1000
    for action, key in KEYS.items():
        try:
            remaining = max(1, int((deadline - time.monotonic()) * 1000))
            ok, reply = gui.SendMessageTimeout(hwnd, QUERY_STATUS, action, 0,
                                               wc.SMTO_BLOCK | wc.SMTO_ABORTIFHUNG, remaining)
        except (gui.error, OSError):
            return None
        if not ok or not isinstance(reply, int) or not READY <= reply < 2 * READY:
            return None
        records[key] = _record(key, reply & UNKNOWN, (reply >> 15) & UNKNOWN)
    return records


def _line(key, record):
    def reason(code):
        if code == BUSY:
            return 'занято'
        return 'ошибка регистрации' if code == UNKNOWN else f'ошибка {code}'

    primary = 'Ctrl+Alt+' + key
    error = record['error']
    if not error:
        return primary + ' · активно'
    text = primary + ' · ' + reason(error)
    if error == BUSY:
        if record['shortcut']:
            return text + ' → ' + record['shortcut'] + ' · активно'
        return text + ' · Ctrl+Shift+Alt+' + key + ' · ' + reason(record['fallback_error'])
    return text


def status_text(status):
    if not status:
        return 'Нет ответа от значка «След». Перезапустите быстрые команды.'
    return ('Выделить на экране — ' + _line('S', status['S']) + '\n'
            'Открыть «След» — ' + _line('F', status['F']))


def launch(action):
    if action not in KEYS:
        return
    args = [str(Path(sys.executable).with_name('pythonw.exe')), '-B', str(BASE/'Start.pyw')]
    if action == CAPTURE:
        args.append('--capture')
    subprocess.Popen(args, cwd=str(BASE), close_fds=True)


def _window():
    return gui.FindWindow(WINDOW, TITLE)


def is_running():
    return bool(_window())


def stop(timeout=2.0):
    """Ask only the existing tray window to exit. An absent window is success."""
    hwnd = _window()
    if not hwnd:
        return True
    with suppress(gui.error, OSError):
        gui.PostMessage(hwnd, wc.WM_CLOSE, 0, 0)
    deadline = time.monotonic() + timeout
    while _window() == hwnd:
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.05)
    return True


class Tray:
    def __init__(self):
        self.hwnd = self.icon = 0
        self.owned_icon = False
        self.active = set()
        self.failures = {}

    def register(self):
        for action, key in KEYS.items():
            if action in self.active:
                continue
            backup = action | BACKUP
            if backup in self.active:
                try:
                    gui.UnregisterHotKey(self.hwnd, backup)
                except (gui.error, OSError):
                    continue  # retain the existing binding if Windows refused to release it
                self.active.remove(backup)
            self.failures.pop(backup, None)
            self._register_one(action, key, MODS)
            if self.failures.get(action) == BUSY:
                self._register_one(backup, key, MODS | wc.MOD_SHIFT)

    def _register_one(self, identifier, key, mods):
        try:
            result = gui.RegisterHotKey(self.hwnd, identifier, mods | wc.MOD_NOREPEAT, ord(key))
        except (gui.error, OSError) as error:
            code = getattr(error, 'winerror', None) or (error.args[0] if error.args else None)
            self.failures[identifier] = _code(code)
            return
        # BOOLAPI returns None on success. Explicit FALSE is not success.
        if result is not None and not result:
            self.failures[identifier] = _code(win32api.GetLastError())
            return
        self.active.add(identifier)
        self.failures.pop(identifier, None)

    def _codes(self, action):
        if action in self.active:
            return 0, 0
        primary = self.failures.get(action, UNKNOWN)
        backup = action | BACKUP
        if primary != BUSY or backup in self.active:
            return primary, 0
        return primary, self.failures.get(backup, UNKNOWN)

    def query_status(self, hwnd, msg, action, data):
        if action not in KEYS or (action not in self.active and action not in self.failures):
            return 0
        primary, backup = self._codes(action)
        return READY | primary | (backup << 15)

    def status(self, action):
        key = KEYS[action]
        return _line(key, _record(key, *self._codes(action)))

    def install_icon(self):
        tip = '\n'.join((TITLE, self.status(CAPTURE), self.status(OPEN)))[:127]
        gui.Shell_NotifyIcon(gui.NIM_ADD, (self.hwnd, 1, gui.NIF_ICON | gui.NIF_MESSAGE | gui.NIF_TIP,
                                          CALLBACK, self.icon, tip))

    def notify(self, problem=None):
        lines = [self.status(CAPTURE), self.status(OPEN)]
        if problem:
            message = problem
        elif self.failures:
            message = '\n'.join(lines + ['Команды также доступны в меню значка.'])
        else:
            message = 'Ctrl+Alt+S — выделить на экране\nCtrl+Alt+F — открыть «След»'
        kind = gui.NIIF_WARNING if problem or self.failures else gui.NIIF_INFO
        tip = '\n'.join([TITLE] + lines)[:127]
        with suppress(gui.error):
            gui.Shell_NotifyIcon(gui.NIM_MODIFY, (self.hwnd, 1, gui.NIF_INFO | gui.NIF_TIP, CALLBACK,
                                                  self.icon, tip, message, 8000, TITLE, kind))

    def action(self, command):
        if command in KEYS:
            try:
                launch(command)
            except OSError:
                self.notify('Не удалось открыть «След». Проверьте установку приложения.')
        elif command == RETRY:
            self.register()
            self.notify()
        elif command == EXIT:
            gui.PostMessage(self.hwnd, wc.WM_CLOSE, 0, 0)

    def menu(self):
        menu = gui.CreatePopupMenu()
        try:
            gui.AppendMenu(menu, wc.MF_GRAYED, 0, TITLE)
            gui.AppendMenu(menu, wc.MF_SEPARATOR, 0, '')
            gui.AppendMenu(menu, wc.MF_STRING, CAPTURE, 'Выделить на экране\t' + self.status(CAPTURE))
            gui.AppendMenu(menu, wc.MF_STRING, OPEN, 'Открыть «След»\t' + self.status(OPEN))
            if self.failures:
                gui.AppendMenu(menu, wc.MF_STRING, RETRY, 'Повторить регистрацию сочетаний')
            gui.AppendMenu(menu, wc.MF_SEPARATOR, 0, '')
            gui.AppendMenu(menu, wc.MF_STRING, EXIT, 'Выход')
            x, y = gui.GetCursorPos()
            with suppress(gui.error):
                gui.SetForegroundWindow(self.hwnd)
            flags = wc.TPM_RIGHTBUTTON | wc.TPM_RETURNCMD | wc.TPM_NONOTIFY
            command = gui.TrackPopupMenu(menu, flags, x, y, 0, self.hwnd, None)
            gui.PostMessage(self.hwnd, wc.WM_NULL, 0, 0)
        finally:
            gui.DestroyMenu(menu)
        self.action(command)

    def on_hotkey(self, hwnd, msg, identifier, data):
        action = identifier & ~BACKUP
        mods = MODS | (wc.MOD_SHIFT if identifier & BACKUP else 0)
        if (identifier in self.active and action in KEYS and (data >> 16) == ord(KEYS[action])
                and (data & 0xffff & ~wc.MOD_NOREPEAT) == mods):
            self.action(action)
        return 0

    def on_tray(self, hwnd, msg, icon_id, event):
        if icon_id == 1:
            if event == wc.WM_LBUTTONUP:
                self.action(CAPTURE)
            elif event == wc.WM_RBUTTONUP:
                self.menu()
        return 0

    def restore(self, hwnd, msg, wp, lp):
        # Explorer recreates the notification area on restart.
        self.install_icon()
        return 0

    def show_status(self, hwnd, msg, wp, lp):
        self.notify()
        return 0

    def destroy(self, hwnd, msg, wp, lp):
        for action in self.active:
            with suppress(gui.error, OSError):
                gui.UnregisterHotKey(hwnd, action)
        self.active.clear()
        with suppress(gui.error):
            gui.Shell_NotifyIcon(gui.NIM_DELETE, (hwnd, 1))
        self.hwnd = 0
        gui.PostQuitMessage(0)
        return 0

    def run(self):
        cls = gui.WNDCLASS()
        cls.hInstance = win32api.GetModuleHandle(None)
        cls.lpszClassName = WINDOW
        cls.lpfnWndProc = {
            wc.WM_HOTKEY: self.on_hotkey, CALLBACK: self.on_tray, SHOW_STATUS: self.show_status,
            QUERY_STATUS: self.query_status,
            gui.RegisterWindowMessage('TaskbarCreated'): self.restore, wc.WM_DESTROY: self.destroy,
        }
        gui.RegisterClass(cls)
        try:
            # An invisible top-level window receives TaskbarCreated and WM_CLOSE.
            self.hwnd = gui.CreateWindow(WINDOW, TITLE, 0, 0, 0, 0, 0, 0, 0, cls.hInstance, None)
            try:
                self.icon = gui.LoadImage(0, str(BASE/'sled.ico'), wc.IMAGE_ICON,
                                          win32api.GetSystemMetrics(wc.SM_CXSMICON),
                                          win32api.GetSystemMetrics(wc.SM_CYSMICON), wc.LR_LOADFROMFILE)
                self.owned_icon = True
            except gui.error:
                self.icon = gui.LoadIcon(0, wc.IDI_APPLICATION)
            self.register()
            self.install_icon()
            self.notify()
            gui.PumpMessages()
        finally:
            if self.hwnd:
                gui.DestroyWindow(self.hwnd)
            if self.owned_icon:
                gui.DestroyIcon(self.icon)
            gui.UnregisterClass(WINDOW, cls.hInstance)


def run():
    """Block while the tray is present. A second invocation only shows the status."""
    mutex = win32event.CreateMutex(None, False, MUTEX)
    try:
        result = win32event.WaitForSingleObject(mutex, 0)
        if result == win32event.WAIT_TIMEOUT:
            hwnd = _window()
            if hwnd:
                with suppress(gui.error):
                    gui.PostMessage(hwnd, SHOW_STATUS, 0, 0)
            return
        try:
            Tray().run()
        finally:
            win32event.ReleaseMutex(mutex)
    finally:
        mutex.Close()
