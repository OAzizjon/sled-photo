"""Opt-in tray with a visible control for switching back to shell shortcuts."""
import ctypes
import subprocess
import time
import install
import shortcuts

TITLE='След · Быстрый запуск'


def _stop():
    if not shortcuts.stop():
        raise OSError('Закройте «След» через меню значка в трее и повторите.')


def _start(verify=True):
    """Wait for the new window's status rather than trusting process creation."""
    args = [str(install.WIN), '-B', str(install.BASE/'Quick.pyw')]
    # The previous process can still own its mutex briefly after WM_CLOSE.
    for attempt in range(2):
        process = subprocess.Popen(args, cwd=install.BASE)
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline:
            if shortcuts.is_running():
                if not verify:
                    return
                status = shortcuts.get_status(timeout_ms=300)
                if status and all(key in status for key in ('S', 'F')):
                    return status
            code = process.poll()
            if code is not None:
                if not attempt and code == 0 and not shortcuts.is_running():
                    time.sleep(.2)
                    break
                raise OSError('Быстрые команды завершились до проверки сочетаний.')
            time.sleep(.1)
        else:
            raise OSError('Нет ответа от «След». Не удалось проверить регистрацию сочетаний.')


def _enabled_message(status):
    available = sum(bool(status[key]['shortcut']) for key in ('S', 'F'))
    details = shortcuts.status_text(status)
    if not available:
        raise OSError('Windows не зарегистрировала ни одного сочетания.\n\n' + details)
    headline = ('Обе команды зарегистрированы в Windows.' if available == 2 else
                'Доступно одно сочетание. Обе команды можно вызвать через значок.')
    text = (headline + '\n\n' + details + '\n\nЗначок «След» находится рядом с часами или в скрытых значках. '
            'Левый клик открывает выделение экрана, правый — меню.')
    if any(status[key]['error'] == shortcuts.BUSY for key in ('S', 'F')):
        text += '\n\nПосле освобождения занятой клавиши выберите «Повторить регистрацию сочетаний» в меню значка.'
    return text


def configure(enable):
    old = install.tray_autostart()
    running = shortcuts.is_running()
    links = install.StartLinks(old)
    # An older helper can have an identical window title but no status protocol.
    # Also retry earlier conflicts when the user explicitly applies the settings.
    status = shortcuts.get_status() if running and enable else None
    reuse = status and all(status.get(key, {}).get('shortcut') == 'Ctrl+Alt+' + key for key in ('S','F'))
    stopped = started = changed_links = changed_startup = False
    try:
        if running and not reuse:
            _stop()
            stopped = True
        changed_links = True
        links.apply(enable)
        if enable:
            if not reuse:
                time.sleep(.45)  # allow Explorer to release shortcut assignments
                started = True
                status = _start()
            else:
                status = shortcuts.get_status()
                if not status:
                    raise OSError(shortcuts.status_text(None))
            message = _enabled_message(status)
        else:
            message = 'Значок отключён. Назначения ярлыков в меню «Пуск»\n\n' + links.summary()
        if old != enable:
            changed_startup = True
            install.tray_autostart(enable)
            if install.tray_autostart() != enable:
                raise OSError('Не удалось проверить ярлык запуска при входе в Windows.')
        return message
    except Exception as original:
        problems = []

        def restore(label, action, *args):
            try:
                action(*args)
            except Exception as error:
                problems.append(f'{label} — {error}')

        if started:
            restore('Новый процесс', _stop)
        if changed_startup:
            restore('Автозапуск', install.tray_autostart, old)
        if changed_links:
            restore('Ярлыки', links.restore)
        if stopped:
            restore('Прежний значок', _start, False)
        if problems:
            raise OSError(str(original) + '\n\nНе всё удалось восстановить.\n' +
                          '\n'.join(problems)) from original
        raise


def main():
    prompt=('Включить значок «След» рядом с часами и запускать его при входе в Windows?\n\n'
            'Да — назначить Ctrl+Alt+S для выделения экрана и Ctrl+Alt+F для открытия «След». '
            'Если сочетание занято, к нему добавится Shift. Захват экрана начинается только по вашей команде.\n\n'
            'Нет — отключить значок и вернуть сочетания ярлыкам «Пуска».\n'
            'Отмена — оставить всё как есть.')
    message=ctypes.windll.user32.MessageBoxW
    response=message(None,prompt,TITLE,0x23)
    if response not in (6,7): return
    try:
        result=configure(response==6)
        message(None,result,TITLE,64)
    except Exception as exc:
        message(None,'Не удалось завершить настройку.\n\n'+str(exc)[:900],TITLE,16)


if __name__=='__main__':
    main()
