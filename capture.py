"""One explicit, in-memory Windows screen selection. No network or file I/O."""
import ctypes
import io
import tkinter as tk
from contextlib import contextmanager
from math import ceil
from time import monotonic

import win32api
import win32con
import win32gui
from PIL import Image, ImageGrab, ImageTk

PANEL, BORDER, INK = '#1b1e22', '#43474d', '#141414'
TEXT, MUTED, ORANGE = '#f6f5f2', '#c6cbd0', '#ff784b'
LOCAL = 'Проверить локально'
IDLE_SECONDS = 60


@contextmanager
def _pixels():
    # Keep the capture, Tk client coordinates and virtual desktop in physical pixels.
    set_dpi = ctypes.windll.user32.SetThreadDpiAwarenessContext
    set_dpi.argtypes = [ctypes.c_void_p]
    set_dpi.restype = ctypes.c_void_p
    previous = set_dpi(-4) or set_dpi(-3)  # per-monitor v2, then v1
    if not previous:
        raise ctypes.WinError()
    try:
        yield
    finally:
        set_dpi(previous)


def _monitor(point, origin):
    x, y = point
    ox, oy = origin
    handle = win32api.MonitorFromPoint((x+ox, y+oy), win32con.MONITOR_DEFAULTTONEAREST)
    left, top, right, bottom = win32api.GetMonitorInfo(handle)['Monitor']
    dx, dy = ctypes.c_uint(), ctypes.c_uint()
    hr = ctypes.windll.shcore.GetDpiForMonitor(
        ctypes.c_void_p(int(handle)), 0, ctypes.byref(dx), ctypes.byref(dy))
    scale = dx.value / 96 if hr == 0 and dx.value else 1
    return (left-ox, top-oy, right-ox, bottom-oy), scale


def _place(point, size, bounds, gap):
    """Keep the hint or action panel on the monitor containing the pointer."""
    def axis(p, length, low, high):
        pos = p+gap if p+gap+length <= high else p-gap-length
        return max(low, min(pos, high-length))
    l, t, r, b = bounds
    return axis(point[0], size[0], l, r), axis(point[1], size[1], t, b)


def _panel_position(point, size, bounds, gap, box):
    x, y = _place(point, size, bounds, gap)
    l, t, r, b = box
    w, h = size
    if b+gap+h <= bounds[3]:
        return x, b+gap
    if t-gap-h >= bounds[1]:
        return x, t-gap-h
    if r+gap+w <= bounds[2]:
        return r+gap, y
    if l-gap-w >= bounds[0]:
        return l-gap-w, y
    return x, y


def _box(start, end, size):
    # Inclusive mouse endpoints become PIL's exclusive right and bottom edges.
    def interval(a, b, limit):
        first, last = sorted((a, b))
        return max(0, first), min(limit, last+1)
    l, r = interval(start[0], end[0], size[0])
    t, b = interval(start[1], end[1], size[1])
    return (l,t,r,b) if r-l >= 2 and b-t >= 2 else None


def _encode(screen, box):
    # Only crop pixels, never the UI or the full desktop around the selection.
    with screen.crop(box) as crop:
        crop.info.clear()
        if crop.width * crop.height > 60_000_000:
            crop.thumbnail((7680, 7680), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        crop.save(out, format='JPEG', quality=95, subsampling=0)
        if out.tell() > 48 * 1024 * 1024:
            out = io.BytesIO()
            crop.thumbnail((4096, 4096), Image.Resampling.LANCZOS)
            crop.save(out, format='JPEG', quality=90)
        return out.getvalue()


def _notice(online, ai):
    if not online:
        return 'Выделенная область останется на этом компьютере.'
    text = '«Отследить» отправит выделенную область в Яндекс и Google Lens.'
    if ai:
        text += ' Для анализа ИИ снимок и распознанный текст также получит OpenRouter.'
    return text


class _Picker:
    def __init__(self, root, screen, origin, online, ai):
        self.root, self.origin, self.size = root, origin, screen.size
        self.online, self.ai = online, ai
        self.start = self.box = self.choice = self.panel = None
        self.cancelled = False
        self.canvas = tk.Canvas(root, bg=INK, cursor='crosshair', highlightthickness=0, bd=0)
        self.canvas.pack(fill='both', expand=True)
        self.photo = ImageTk.PhotoImage(screen, master=root)
        self.canvas.create_image(0, 0, anchor='nw', image=self.photo)
        self.canvas.bind('<Motion>', self.motion)
        self.canvas.bind('<ButtonPress-1>', self.press)
        self.canvas.bind('<ButtonRelease-1>', self.release)
        root.bind('<Return>', lambda e: self.confirm(self.online) if self.panel else None)
        root.bind('<Control-Return>', lambda e: self.confirm(False) if self.panel else None)
        root.bind('<Escape>', self.cancel)
        root.bind('<ButtonPress-3>', self.cancel)
        root.protocol('WM_DELETE_WINDOW', self.cancel)
        # The toplevel also receives events over the action panel and its buttons.
        for event in ('<Motion>', '<ButtonPress>', '<ButtonRelease>', '<KeyPress>'):
            root.bind(event, self._activity, add='+')
        self._activity()
        self.timer = root.after(IDLE_SECONDS * 1000, self._check_idle)

    def _activity(self, event=None):
        self.deadline = monotonic() + IDLE_SECONDS

    def _check_idle(self):
        if self.timer is None:
            return
        self.timer = None
        remaining = self.deadline - monotonic()
        if remaining <= 0:
            self.cancel()
        else:
            self.timer = self.root.after(ceil(remaining * 1000), self._check_idle)

    def _quit(self):
        if self.timer is not None:
            self.root.after_cancel(self.timer)
            self.timer = None
        self.root.quit()

    def cancel(self, event=None):
        self.cancelled = True
        self.start = self.box = self.choice = None
        self._quit()

    def confirm(self, online):
        if not self.cancelled and self.box and (not online or self.online):
            self.choice = self.box, online
            self._quit()

    def press(self, event):
        if self.panel is not None:
            self.panel.destroy()
            self.panel = None
        self.start = (event.x, event.y)
        self.box = None
        self.canvas.delete('frame')
        self.motion(event)

    def motion(self, event):
        if self.panel is not None:
            return
        point = event.x, event.y
        bounds, scale = _monitor(point, self.origin)
        hint = f'Выделите область   ·   Esc — отмена\nАвтоотмена через {IDLE_SECONDS} с бездействия'
        c = self.canvas
        if self.start is not None:
            self.box = _box(self.start, point, self.size)
            c.delete('frame')
            if self.box:
                l, t, r, b = self.box
                hint = f'{r-l} × {b-t} пкс'
                c.create_rectangle(l-1, t-1, r, b, outline=INK, width=round(4*scale), tags='frame')
                c.create_rectangle(l-1, t-1, r, b, outline=ORANGE, width=round(2*scale), tags='frame')
        c.delete('hint')
        font = ('Segoe UI', -round(14*scale), 'bold')
        text = c.create_text(0, 0, text=hint, fill=TEXT, font=font, anchor='nw', tags='hint')
        l, t, r, b = c.bbox(text)
        pad = round(10*scale)
        w, h = r-l+3*pad, b-t+2*pad
        x, y = _place(point, (w,h), bounds, round(18*scale))
        c.create_rectangle(x, y, x+w, y+h, fill=PANEL, outline=BORDER, tags='hint')
        c.create_rectangle(x, y, x+round(4*scale), y+h, fill=ORANGE, outline='', tags='hint')
        c.coords(text, x+1.5*pad, y+pad)
        c.tag_raise(text)

    def release(self, event):
        if self.start is None:
            return
        self.motion(event)
        self.start = None
        if not self.box:
            return
        self.canvas.delete('hint')
        point = event.x, event.y
        bounds, scale = _monitor(point, self.origin)
        self._actions(point, bounds, scale)

    def _actions(self, point, bounds, scale):
        def px(n):
            return round(n*scale)

        frame = self.panel = tk.Frame(self.root, bg=PANEL, highlightbackground=BORDER,
                                     highlightthickness=1, padx=px(16), pady=px(14))
        l, t, r, b = self.box
        heading = f'СЛЕД    /    {r-l} × {b-t} пкс'
        tk.Label(frame, text=heading, bg=PANEL, fg=ORANGE,
                 font=('Segoe UI', -px(14), 'bold')).pack(anchor='w')
        tk.Label(frame, text=_notice(self.online, self.ai), wraplength=min(px(370), bounds[2]-bounds[0]-px(40)),
                 justify='left', bg=PANEL, fg=TEXT, font=('Segoe UI', -px(14))).pack(
                     anchor='w', pady=(px(6), px(12)))
        row = tk.Frame(frame, bg=PANEL)
        row.pack(fill='x')
        for online in ([True, False] if self.online else [False]):
            primary = online == self.online
            tk.Button(row, text='Отследить' if online else LOCAL,
                      command=lambda opt=online: self.confirm(opt), cursor='hand2',
                      font=('Segoe UI', -px(14), 'bold'), bd=0, relief='flat',
                      padx=px(12), pady=px(8), bg=ORANGE if primary else BORDER,
                      fg=INK if primary else TEXT, activebackground='#ff996e',
                      activeforeground=INK).pack(side='left', padx=(0, px(6)), expand=True, fill='x')
        keys = 'Enter — продолжить    ·    Ctrl + Enter — локально' if self.online else 'Enter — проверить локально'
        keys += f'\nEsc — отмена    ·    Автоотмена через {IDLE_SECONDS} с бездействия'
        tk.Label(frame, text=keys, wraplength=px(370), justify='left', bg=PANEL,
                 fg=MUTED, font=('Segoe UI', -px(12))).pack(anchor='w', pady=(px(10), 0))
        frame.update_idletasks()
        size = frame.winfo_reqwidth(), frame.winfo_reqheight()
        x, y = _panel_position(point, size, bounds, px(14), self.box)
        frame.place(x=x, y=y)


def _select(screen, origin, online, ai):
    root = tk.Tk()
    try:
        root.withdraw()
        root.title('След · Выделение экрана')
        root.overrideredirect(True)
        root.attributes('-alpha', 0.0)
        root.maxsize(*screen.size)
        root.geometry(f'{screen.width}x{screen.height}+0+0')
        picker = _Picker(root, screen, origin, online, ai)
        root.deiconify()
        root.update()
        if picker.cancelled:
            return None
        # Negative Tk geometry offsets are measured from the opposite edge.
        # SetWindowPos accepts the signed physical origin of the virtual desktop.
        hwnd = win32gui.GetAncestor(root.winfo_id(), win32con.GA_ROOT)
        win32gui.SetWindowPos(hwnd, win32con.HWND_TOPMOST, *origin, *screen.size, win32con.SWP_SHOWWINDOW)
        root.update()
        if picker.cancelled:
            return None
        if (root.winfo_rootx(), root.winfo_rooty()) != origin or (
                root.winfo_width(), root.winfo_height()) != screen.size:
            raise RuntimeError('Не удалось совместить область выделения с экранами.')
        x, y = root.winfo_pointerxy()
        root.attributes('-alpha', 1.0)
        root.focus_force()
        picker.canvas.event_generate('<Motion>', x=x-origin[0], y=y-origin[1])
        root.mainloop()
        return picker.choice
    finally:
        root.destroy()


def pick(online: bool, ai: bool) -> tuple[bytes, bool] | None:
    """Capture only on explicit invocation. Return (JPEG, use_online) or None on cancel."""
    with _pixels():
        origin = tuple(win32api.GetSystemMetrics(i) for i in (
            win32con.SM_XVIRTUALSCREEN, win32con.SM_YVIRTUALSCREEN))
        with ImageGrab.grab(all_screens=True) as screen:
            selection = _select(screen, origin, online, ai)
            if selection is None:
                return None
            box, requested = selection
            return _encode(screen, box), bool(online and requested)
