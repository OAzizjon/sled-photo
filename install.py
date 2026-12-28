"""Per-user Windows integration. Never requires elevation."""
import argparse
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import winreg

BASE = Path(__file__).resolve().parent
BROWSERS = [r'Software\Google\Chrome', r'Software\Microsoft\Edge']
HOST = 'local.sled.photo'
EXT = 'cpgegmnjhadgpalohbhafgjomdnfdpni'
TYPES = 'jpeg jpg jpe png avif bmp webp tif tiff gif jp2 heic heif jfif'.split()
EXE = Path(sys.executable)
WIN = EXE.with_name('pythonw.exe')
HK = winreg.HKEY_CURRENT_USER
NATIVE = BASE/'native.json'
TITLE = 'След · Отследить фото'
CAPTURE_TITLE = 'След · Выделить на экране'
CAPTURE_KEY = (0x06 << 8) | ord('S')
LOCAL_TITLE = 'След · без сети'
DESCRIPTION = 'След · открыть снимок для анализа (SledPhoto)'
HOTKEY = (0x06 << 8) | ord('F')  # HOTKEYF_CONTROL | HOTKEYF_ALT
KEY_BACKUP = Path.home()/'AppData/Local/SledPhoto/shortcut-hotkeys.json'


def register(path, values):
    with winreg.CreateKey(HK, path) as key:
        for name, value in values.items():
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, str(value))


def remove(path):
    try:
        winreg.DeleteKey(HK, path)
    except FileNotFoundError:
        pass


def prepare():
    import sled, sources
    from PIL import Image, ImageDraw
    if not WIN.is_file():
        raise FileNotFoundError(WIN)
    (BASE/'python.path').write_bytes(str(WIN).encode('utf-16-le'))
    logo = Image.new('RGBA', (128, 128))
    pen = ImageDraw.Draw(logo)
    pen.rounded_rectangle((0,0,127,127), radius=30, fill='#ff784b')
    pen.ellipse((23,23,105,105), outline='#141414', width=10)
    pen.ellipse((48,48,80,80), fill='#141414')
    pen.line((64,64,111,17), fill='#141414', width=10)
    logo.save(BASE/'sled.ico')
    ext = BASE/'Browser'
    ext.mkdir(exist_ok=True)
    logo.save(ext/'logo.png')
    for filename in ('manifest.json', 'worker.js'):
        (ext/filename).write_bytes((BASE/filename).read_bytes())
    exe = str(EXE).replace('%', '%%')
    (BASE/'host.cmd').write_text(
        '@echo off\nsetlocal DisableDelayedExpansion\nchcp 65001 >nul\n'
        f'"{exe}" -B "%~dp0sled.py" --browser\n', encoding='utf-8')
    NATIVE.write_text(json.dumps(dict(name=HOST, description='Sled Photo', path=str(BASE/'host.cmd'),
                      type='stdio', allowed_origins=['chrome-extension://'+EXT+'/'])), encoding='utf-8')


def menu():
    for suffix in TYPES:
        for verb, title, option in [('SledPhoto', 'Отследить фото', ''),
                                    ('SledPhotoLocal', 'Проверить локально', ' --local')]:
            path = rf'Software\Classes\SystemFileAssociations\.{suffix}\shell\{verb}'
            yield path, {'':title, 'Icon':str(BASE/'sled.ico'), 'MultiSelectModel':'Single'}
            yield path+r'\command', {'':f'"{WIN}" -B "{BASE / "sled.py"}"{option} "%1"'}
    for browser in BROWSERS:
        yield browser+'\\NativeMessagingHosts\\'+HOST, {'':str(NATIVE)}


def check_registry(entries):
    """Report what this process can read, separately for Explorer and native hosts."""
    groups = {'Классическое меню Проводника': [], 'Связь с браузером': []}
    for path, values in entries:
        group = 'Связь с браузером' if '\\NativeMessagingHosts\\' in path else 'Классическое меню Проводника'
        groups[group].append((path, values))
    complete = True
    for label, items in groups.items():
        if not items:
            continue
        problems = {}
        matched = 0
        for path, values in items:
            target = path
            try:
                with winreg.OpenKey(HK, path, 0, winreg.KEY_QUERY_VALUE) as key:
                    for name, expected in values.items():
                        target = path + ' · ' + (name or '(по умолчанию)')
                        value, kind = winreg.QueryValueEx(key, name)
                        if kind != winreg.REG_SZ or value != expected:
                            raise ValueError('Отличается значение или тип')
                matched += 1
                continue
            except FileNotFoundError:
                reason = 'Раздел не найден' if target == path else 'Параметр не найден'
            except PermissionError:
                reason = 'Доступ запрещён'
            except OSError as exc:
                reason = f'Ошибка чтения Windows {getattr(exc, "winerror", None) or exc.errno}'
            except ValueError as exc:
                reason = str(exc)
            problems.setdefault(reason, []).append(target)
        print(f'{label} · HKCU · совпало {matched} из {len(items)}')
        for reason, paths in problems.items():
            complete = False
            print(f'  {reason} · {len(paths)} · {paths[0]}')
    if not complete:
        raise OSError('Часть записей не подтверждена в реестре текущего процесса.')


def registry(uninstall=False, check=False):
    entries = list(menu())
    if check:
        return check_registry(entries)
    if uninstall:
        entries.reverse()  # command subkeys first
        entries.append((r'Software\SledPhoto', {}))
    failed = []
    for path, values in entries:
        try:
            if uninstall:
                remove(path)
            else:
                register(path, values)
        except (ValueError, OSError) as exc:
            failed.append(f'{path} — {exc}')
    ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)
    if failed:
        raise OSError(f'Ошибок при обращении к реестру: {len(failed)}. {failed[0]}')


def setup(uninstall=False):
    if not uninstall:
        prepare()
    registry(uninstall)


def tray_link():
    from win32com.shell import shell,shellcon
    return Path(shell.SHGetFolderPath(0,shellcon.CSIDL_STARTUP,None,0))/'След · Быстрый запуск.lnk'


def tray_autostart(enable=None):
    """Read, install or remove only this installation's optional Startup shortcut."""
    import pythoncom
    from win32com.shell import shell
    path=tray_link()
    link=pythoncom.CoCreateInstance(shell.CLSID_ShellLink,None,pythoncom.CLSCTX_INPROC_SERVER,shell.IID_IShellLink)
    file=link.QueryInterface(pythoncom.IID_IPersistFile)
    args=f'-B "{BASE / "Quick.pyw"}"'
    if os.path.lexists(path):
        if path.is_symlink():
            if enable: raise OSError('Уже существует другой ярлык с таким именем.')
            return False
        file.Load(str(path))
        if link.GetArguments()!=args or link.GetDescription()!=DESCRIPTION:
            if enable: raise OSError('Уже существует другой ярлык с таким именем.')
            return False
        if enable is False:
            path.unlink()
            return False
        if enable is None:
            return True
    if enable:
        link.SetPath(str(WIN))
        link.SetArguments(args)
        link.SetDescription(DESCRIPTION)
        link.SetIconLocation(str(BASE/'sled.ico'),0)
        link.SetWorkingDirectory(str(BASE))
        file.Save(str(path),1)
        return True
    return False


def shortcut_locations():
    from win32com.shell import shell, shellcon
    yield BASE, TITLE, 0
    for folder, name, hotkey in [(shellcon.CSIDL_PROGRAMS, TITLE, HOTKEY),
                                 (shellcon.CSIDL_PROGRAMS, CAPTURE_TITLE, CAPTURE_KEY),
                                 (shellcon.CSIDL_SENDTO, 'Отследить фото', 0),
                                 (shellcon.CSIDL_SENDTO, LOCAL_TITLE, 0)]:
        yield Path(shell.SHGetFolderPath(0, folder, None, 0)), name, hotkey


def shortcut(folder, name, hotkey, uninstall=False, check=False, *, read=False):
    import pythoncom
    from win32com.shell import shell, shellcon
    option = {LOCAL_TITLE:' --local', CAPTURE_TITLE:' --capture'}.get(name,'')
    arguments = f'-B "{BASE / "Start.pyw"}"{option}'
    paths = [folder/(name+ending+'.lnk') for ending in ('', ' (SledPhoto)')]
    # Prefer an existing Sled shortcut even if its original name later became free.
    for path in sorted(paths, key=lambda candidate: not os.path.lexists(candidate)):
        link = pythoncom.CoCreateInstance(shell.CLSID_ShellLink, None,
                   pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink)
        file = link.QueryInterface(pythoncom.IID_IPersistFile)
        exists = os.path.lexists(path)
        if exists:
            if path.is_symlink():
                continue
            try:
                file.Load(str(path))
                if (link.GetDescription() != DESCRIPTION or
                        Path(link.GetPath(0)[0]).name.lower() != 'pythonw.exe' or
                        not link.GetArguments().endswith('\\Start.pyw"'+option)):
                    continue
            except pythoncom.com_error:
                continue
        if uninstall:
            if exists and link.GetArguments() == arguments:
                path.unlink()
                shell.SHChangeNotify(shellcon.SHCNE_DELETE, shellcon.SHCNF_PATHW, str(path), None)
            continue
        if (check or read) and not exists:
            continue
        if read:
            return link.GetHotkey()
        if not check:
            link.SetPath(str(WIN))
            link.SetArguments(arguments)
            link.SetWorkingDirectory(str(BASE))
            link.SetDescription(DESCRIPTION)
            link.SetIconLocation(str(BASE/'sled.ico'), 0)
            link.SetHotkey(hotkey)
            file.Save(str(path), 1)
            event = shellcon.SHCNE_UPDATEITEM if exists else shellcon.SHCNE_CREATE
            shell.SHChangeNotify(event, shellcon.SHCNF_PATHW, str(path), None)
        file.Load(str(path))
        if (Path(link.GetPath(0)[0]) != WIN or link.GetArguments() != arguments
                or link.GetHotkey() != hotkey):
            raise ValueError(f'Проверьте свойства ярлыка «{path}»')
        print(path)
        return
    if not (uninstall or read):
        raise OSError(f'Не найден свободный или установленный ярлык «{name}» в {folder}')


def _saved_keys():
    try:
        keys = json.loads(KEY_BACKUP.read_text(encoding='utf8'))
    except FileNotFoundError:
        return {}
    if (not isinstance(keys, dict) or
            any(name not in (TITLE, CAPTURE_TITLE) or type(key) is not int or not 0 <= key <= 65535
                for name, key in keys.items())):
        raise ValueError('Повреждена копия сочетаний ярлыков в ' + str(KEY_BACKUP))
    return keys


def _remember_keys(keys):
    if not keys:
        KEY_BACKUP.unlink(missing_ok=True)
        return
    KEY_BACKUP.parent.mkdir(parents=True, exist_ok=True)
    stream = tempfile.NamedTemporaryFile(dir=KEY_BACKUP.parent, delete=False)
    tmp = Path(stream.name)
    try:
        with stream:
            stream.write(json.dumps(keys).encode('utf8'))
        tmp.replace(KEY_BACKUP)
    finally:
        tmp.unlink(missing_ok=True)


def hotkey_name(value):
    if not value:
        return 'не назначено'
    vk = value & 0xff
    modifiers = [name for flag, name in [(2,'Ctrl'), (1,'Shift'), (4,'Alt')] if (value >> 8) & flag]
    if 0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5a:
        key = chr(vk)
    elif 0x70 <= vk <= 0x87:
        key = f'F{vk-0x6f}'
    else:
        key = f'VK 0x{vk:02X}'
    return '+'.join([*modifiers, key])


class StartLinks:
    """Keep Explorer's exact WORD assignments, including a deliberate zero."""
    def __init__(self, was_tray, *, capture_only=False):
        self.links = [(folder, name, default) for folder, name, default in shortcut_locations()
                      if default and (not capture_only or name == CAPTURE_TITLE)]
        self.saved = _saved_keys() if was_tray else {}
        self.original = {}
        self.keys = dict(self.saved)
        self.changed = []
        self.backed_up = False
        for folder, name, default in self.links:
            value = shortcut(folder, name, default, read=True)
            self.original[name] = value
            # Tray mode deliberately clears the links. A nonzero value entered
            # afterwards is a newer user preference and supersedes the backup.
            if value is None or (was_tray and value == 0):
                value = self.saved.get(name, default)
            self.keys[name] = value

    def apply(self, tray, *, check=False):
        if tray and not check and self.keys != self.saved:
            _remember_keys(self.keys)
            self.backed_up = True
        for folder, name, default in self.links:
            if not check:
                self.changed.append((folder, name))
            shortcut(folder, name, 0 if tray else self.keys[name], check=check)

    def summary(self):
        return '\n'.join(f'{name} — {hotkey_name(self.keys[name])}' for _, name, _ in self.links)

    def restore(self):
        errors = []
        for folder, name in self.changed:
            old = self.original[name]
            try:
                shortcut(folder, name, old or 0, uninstall=old is None)
            except Exception as exc:
                errors.append(str(exc))
        if errors:
            raise OSError('\n'.join(errors))
        if self.backed_up:
            _remember_keys(self.saved)


def main():
    if sys.stdout is not None and hasattr(sys.stdout, 'reconfigure') and not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--remove', action='store_true')
    mode.add_argument('--shortcuts-only', action='store_true')
    mode.add_argument('--quick-only', action='store_true')
    mode.add_argument('--check', action='store_true')
    parser.add_argument('--open', action='store_true')
    args = parser.parse_args()
    errors = []

    def attempt(label, operation, *params):
        try:
            return operation(*params)
        except Exception as exc:
            errors.append(f'{label} — {exc}')

    if not (args.remove or args.check):
        prepare()
    if args.remove:
        import shortcuts
        if attempt('Значок в трее', shortcuts.stop) is False:
            errors.append('Не удалось остановить значок «След». Закройте его через меню рядом с часами.')
        attempt('Запуск при входе',tray_autostart,False)
        from menu_setup import remove_menu
        attempt('Основное меню Windows 11', remove_menu)
        prefs = Path.home()/'AppData/Local/SledPhoto'
        for name in ('settings.json', 'api.dpapi', KEY_BACKUP.name):
            attempt(name, (prefs/name).unlink, True)
    if args.check:
        tray_mode = attempt('Ярлык автозапуска', tray_autostart)
        locations = attempt('Папки ярлыков', lambda: list(shortcut_locations())) or []
    else:
        tray_mode = not args.remove and tray_autostart()
        locations = shortcut_locations()
    links = None
    if not args.remove and tray_mode is not None:
        def start_menu():
            plan = StartLinks(tray_mode, capture_only=args.quick_only)
            try:
                plan.apply(tray_mode, check=args.check)
                return plan
            except Exception:
                if not args.check:
                    plan.restore()
                raise
        links = attempt('Ярлыки «Пуска»', start_menu)
    for folder, name, hotkey in locations:
        if args.quick_only or (hotkey and not args.remove):
            continue
        attempt(str(folder/name), shortcut, folder, name, hotkey, args.remove, args.check)
    if not (args.shortcuts_only or args.quick_only):
        attempt('Меню Проводника и связь с браузером', registry, args.remove, args.check)
    if args.open and not (args.remove or args.check):
        if not (args.shortcuts_only or args.quick_only) and sys.getwindowsversion().build >= 22000:
            result = attempt('Основное меню Windows 11', subprocess.run, [str(WIN),'-B',str(BASE/'Menu.pyw')])
            if result is not None and result.returncode:
                errors.append('Установка основного меню Windows 11 не завершена. Для повтора откройте Menu.cmd.')
        subprocess.Popen([str(WIN), '-B', str(BASE/'Start.pyw')])
    if args.check:
        if tray_mode:
            import shortcuts
            print(shortcuts.status_text(attempt('Сочетания клавиш', shortcuts.get_status)))
        elif links:
            print('Назначения ярлыков в меню «Пуск»')
            print(links.summary())
        print('Регистрация основного меню Windows 11 и состояние расширения браузера не проверялись.')
        if errors:
            print(*errors, sep='\n')
            print('В изолированной среде могут быть видны не все записи. '
                  'Повторите проверку в обычном сеансе Windows командой python -B install.py --check.')
            return 1
        print('Ярлыки и записи HKCU проверены.')
        return 0
    if errors:
        print(*errors, sep='\n')
        if not args.remove:
            print('Для запуска используйте Start.pyw. Повторите Install.cmd в обычном профиле Windows.')
        return 1
    if args.remove:
        print('Интеграция «След» удалена. Расширение удаляется отдельно в браузере.')
    else:
        if tray_mode:
            import shortcuts
            print(shortcuts.status_text(shortcuts.get_status()))
        else:
            print('Назначения ярлыков в меню «Пуск»')
            print(links.summary())
            print('Для регистрации системных сочетаний откройте Hotkeys.cmd.')
        if args.shortcuts_only or args.quick_only:
            print('Реестр не изменялся.')
        else:
            print('Классическое меню установлено. Настройка расширения — Browser.pyw.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
