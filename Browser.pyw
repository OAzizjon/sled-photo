"""Help the user load the unpacked Chrome or Edge extension, on demand."""
import ctypes
import os
from pathlib import Path
import subprocess
import winreg

BASE = Path(__file__).resolve().parent
BROWSER = BASE/'Browser'
CHOICES = {
    'Chrome': ('chrome.exe', 'Google/Chrome/Application', 'chrome://extensions/'),
    'Edge': ('msedge.exe', 'Microsoft/Edge/Application', 'edge://extensions/'),
}


def executable(name):
    exe, relative, _ = CHOICES[name]
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            path = winreg.QueryValue(root, r'Software\Microsoft\Windows\CurrentVersion\App Paths'+'\\'+exe)
            candidate = Path(path.strip('"'))
            if candidate.is_absolute() and candidate.is_file():
                return candidate
        except OSError:
            pass
    for folder in ('PROGRAMFILES', 'PROGRAMFILES(X86)', 'LOCALAPPDATA'):
        if folder in os.environ:
            candidate = Path(os.environ[folder])/relative/exe
            if candidate.is_file():
                return candidate
    raise FileNotFoundError(exe)


def show():
    import tkinter as tk
    from tkinter import ttk
    root = tk.Tk()
    root.title('След · Расширение для браузера')
    if (BASE/'sled.ico').is_file():
        root.iconbitmap(str(BASE/'sled.ico'))
    root.resizable(False, False)
    panel = ttk.Frame(root, padding=22)
    panel.grid()
    note = tk.StringVar(value='Нажмите правой кнопкой на фото на сайте и выберите «Отследить фото».')

    def copy():
        root.clipboard_clear()
        root.clipboard_append(str(BROWSER))
        note.set('Путь скопирован. Вставьте его в поле выбора папки сочетанием Ctrl+V.')

    def launch(name):
        address = CHOICES[name][2]
        try:
            subprocess.Popen([str(executable(name)), address])
            note.set('Если вкладка не открылась, введите в адресной строке '+address)
        except OSError:
            note.set('Откройте вручную в '+name+' страницу '+address)

    def label(text, row):
        ttk.Label(panel, text=text, font=('Segoe UI', 11), justify='left').grid(
            row=row, column=0, columnspan=2, sticky='w', pady=(10, 6))

    label('1. Откройте страницу расширений', 0)
    for i, name in enumerate(CHOICES):
        ttk.Button(panel, text=name, command=lambda n=name: launch(n)).grid(
            row=1, column=i, sticky='ew', padx=(0, 6))
    label('2. Включите «Режим разработчика» и нажмите\n    «Загрузить распакованное расширение».', 2)
    label('3. Выберите папку Browser по этому пути', 3)
    location = tk.StringVar(master=root, value=str(BROWSER))
    ttk.Entry(panel, textvariable=location, state='readonly',
              width=68).grid(row=4, columnspan=2, sticky='ew', pady=(0, 6))
    ttk.Button(panel, text='Скопировать путь', command=copy).grid(row=5, column=0, sticky='ew', padx=(0, 6))
    ttk.Button(panel, text='Открыть папку', command=lambda: os.startfile(BROWSER)).grid(
        row=5, column=1, sticky='ew', padx=(0, 6))
    ttk.Label(panel, textvariable=note, wraplength=445).grid(
        row=6, columnspan=2, sticky='w', pady=(14, 0))
    root.mainloop()


if __name__ == '__main__':
    if not (BROWSER/'manifest.json').is_file():
        ctypes.windll.user32.MessageBoxW(None, 'Сначала запустите Install.cmd.', 'След', 64)
    else:
        try:
            show()
        except Exception:
            ctypes.windll.user32.MessageBoxW(None,
                'Откройте chrome://extensions/ или edge://extensions/ и включите режим разработчика. '
                'Нажмите «Загрузить распакованное расширение» и выберите папку\n'+str(BROWSER), 'След', 64)
