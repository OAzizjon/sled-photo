"""Explicit start or stop of the current user's optional tray helper."""
import ctypes
import sys


def main():
    import shortcuts
    if sys.argv[1:] == ['--stop']:
        return 0 if shortcuts.stop() else 1
    if sys.argv[1:]:
        return 2
    shortcuts.run()
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception:
        ctypes.windll.user32.MessageBoxW(None,
            'Не удалось запустить быстрые команды. Проверьте установку «След» и компонента pywin32.',
            'След · Быстрый запуск', 16)
        sys.exit(1)
