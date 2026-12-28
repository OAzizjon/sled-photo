"""Console-free entry point for Explorer and drag-and-drop shortcuts."""
import ctypes
import sys

try:
    import sled
except Exception:
    ctypes.windll.user32.MessageBoxW(None, 'Не удалось загрузить «След». Запустите Install.cmd из папки программы.', 'След', 16)
    sys.exit(1)

try:
    if len(sys.argv) > 2 and not (len(sys.argv)==3 and sys.argv[1]=='--local'):
        ctypes.windll.user32.MessageBoxW(None, 'Перетащите один файл за раз.', 'След', 64)
    else:
        sled.main()
except Exception:
    if sys.argv[1:]==['--capture']:
        ctypes.windll.user32.MessageBoxW(None, 'Не удалось выделить область. Используйте Win + Shift + S, откройте «След» через Ctrl + Alt + F и вставьте кадр через Ctrl + V.', 'След', 16)
        sys.exit(1)
    ctypes.windll.user32.MessageBoxW(None, 'Не удалось открыть окно или прочитать файл. Проверьте доступ к снимку.', 'След', 16)
