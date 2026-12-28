"""Mock-only tests. Do not create windows, register keys or start the helper."""
from contextlib import ExitStack
from pathlib import Path
import runpy
import sys
from unittest import TestCase, main
from unittest.mock import call, patch
from pywintypes import error as WinError

import shortcuts as sc


class ShortcutTests(TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.gui = stack.enter_context(patch.object(sc, 'gui'))
        self.gui.error = WinError
        self.gui.RegisterHotKey.return_value = None
        self.event = stack.enter_context(patch.object(sc, 'win32event'))
        self.event.WAIT_TIMEOUT = 258
        self.api = stack.enter_context(patch.object(sc, 'win32api'))
        self.process = stack.enter_context(patch.object(sc.subprocess, 'Popen'))
        self.tray = sc.Tray()
        self.tray.hwnd = 10

    def test_no_initial_launch(self):
        window = self.gui.CreateWindow.return_value = 72
        self.event.WaitForSingleObject.return_value = 0
        sc.run()
        self.process.assert_not_called()
        self.gui.RegisterHotKey.assert_has_calls([
            call(window, sc.CAPTURE, sc.MODS | sc.wc.MOD_NOREPEAT, ord('S')),
            call(window, sc.OPEN, sc.MODS | sc.wc.MOD_NOREPEAT, ord('F'))])
        self.assertEqual(self.gui.RegisterHotKey.call_count, 2)
        self.gui.DestroyWindow.assert_called_once_with(window)
        self.event.ReleaseMutex.assert_called_once()
        self.event.CreateMutex.return_value.Close.assert_called_once()

    def test_valid_hotkeys_and_arguments(self):
        self.tray.register()
        self.tray.on_hotkey(10, 0, sc.CAPTURE, ord('S') << 16)  # no modifiers
        self.tray.on_hotkey(10, 0, sc.CAPTURE, (ord('F') << 16) | sc.MODS)
        self.tray.on_hotkey(10, 0, 90, (ord('P') << 16) | sc.MODS)
        self.process.assert_not_called()
        for code, key, extra in [(sc.CAPTURE, 'S', ['--capture']), (sc.OPEN, 'F', [])]:
            self.tray.on_hotkey(10, 0, code, (ord(key) << 16) | sc.MODS)
            expected = [str(Path(sys.executable).with_name('pythonw.exe')), '-B', str(sc.BASE/'Start.pyw')]
            self.process.assert_called_with(expected + extra, cwd=str(sc.BASE), close_fds=True)
        self.assertEqual(self.process.call_count, 2)

    def test_conflict_and_retry(self):
        self.gui.RegisterHotKey.side_effect = [
            self.gui.error(1409, 'RegisterHotKey', 'busy'), None, None, None]
        self.tray.register()
        alternate = sc.CAPTURE | sc.BACKUP
        self.assertEqual(self.tray.active, {sc.OPEN, alternate})
        self.gui.RegisterHotKey.assert_any_call(10, alternate,
            sc.MODS | sc.wc.MOD_NOREPEAT | sc.wc.MOD_SHIFT, ord('S'))
        self.assertIn('занято', self.tray.status(sc.CAPTURE))
        self.assertIn('Ctrl+Shift+Alt+S', self.tray.status(sc.CAPTURE))
        self.tray.notify()
        self.assertIn('Ctrl+Alt+S · занято', self.gui.Shell_NotifyIcon.call_args.args[1][6])
        self.tray.on_hotkey(10, 0, sc.CAPTURE, (ord('S') << 16) | sc.MODS)
        self.tray.on_hotkey(10, 0, alternate, (ord('S') << 16) | sc.MODS)
        self.process.assert_not_called()
        self.tray.on_hotkey(10, 0, alternate, (ord('S') << 16) | sc.MODS | sc.wc.MOD_SHIFT)
        self.process.assert_called_once()
        self.assertEqual(self.process.call_args.args[0][-1], '--capture')
        self.process.reset_mock()
        self.tray.action(sc.RETRY)
        self.process.assert_not_called()
        self.gui.UnregisterHotKey.assert_called_once_with(10, alternate)
        self.assertEqual(self.gui.RegisterHotKey.call_count, 4)
        self.assertFalse(self.tray.failures)
        self.assertEqual(self.tray.active, {sc.OPEN, sc.CAPTURE})

    def get_report(self):
        self.gui.FindWindow.return_value = 10
        def receive(hwnd, msg, action, data, flags, timeout):
            self.assertEqual(msg, sc.QUERY_STATUS)
            self.assertLessEqual(timeout, 800)
            return 1, self.tray.query_status(hwnd, msg, action, data)
        self.gui.SendMessageTimeout.side_effect = receive
        return sc.get_status()

    def test_busy_both_and_system_error(self):
        self.gui.RegisterHotKey.side_effect = [
            OSError(1409, 'busy'), WinError(1409, 'RegisterHotKey', 'busy'),
            WinError(5, 'RegisterHotKey', 'denied')]
        self.tray.register()
        self.assertFalse(self.tray.active)
        status = self.get_report()
        self.assertEqual(status['S'], dict(shortcut=None,error=1409,fallback_error=1409))
        self.assertEqual(status['F'], dict(shortcut=None,error=5,fallback_error=0))
        self.assertIn('Ctrl+Shift+Alt+S · занято', sc.status_text(status))
        self.assertIn('Ctrl+Alt+F · ошибка 5', sc.status_text(status))
        self.assertEqual(self.gui.RegisterHotKey.call_count, 3)
        self.process.assert_not_called()

    def test_false_result_is_not_success(self):
        self.gui.RegisterHotKey.side_effect = [None, False, True]
        self.api.GetLastError.return_value = 1409
        self.tray.register()
        status = self.get_report()
        self.assertEqual(status['S'], dict(shortcut='Ctrl+Alt+S',error=0,fallback_error=0))
        self.assertEqual(status['F'], dict(shortcut='Ctrl+Shift+Alt+F',error=1409,fallback_error=0))
        self.assertIn('Ctrl+Shift+Alt+F · активно', sc.status_text(status))
        self.tray.destroy(10, 0, 0, 0)
        self.gui.UnregisterHotKey.assert_any_call(10, sc.OPEN | sc.BACKUP)
        self.assertEqual(self.gui.UnregisterHotKey.call_count, 2)
        self.process.assert_not_called()

    def test_report_not_ready(self):
        self.assertIsNone(self.get_report())
        self.assertIn('Нет ответа', sc.status_text(None))
        self.gui.FindWindow.return_value = 0
        self.assertIsNone(sc.get_status())
        self.gui.FindWindow.return_value = 10
        self.gui.SendMessageTimeout.side_effect = WinError(1460,'SendMessageTimeout','timeout')
        self.assertIsNone(sc.get_status())
        self.gui.SendMessageTimeout.side_effect = [(1, 0)]
        self.assertIsNone(sc.get_status())
        self.process.assert_not_called()

    def test_tray_controls(self):
        self.gui.GetCursorPos.return_value = (-20, 100)
        self.gui.TrackPopupMenu.side_effect = [0, sc.OPEN, sc.EXIT]
        self.tray.on_tray(10, 0, 1, sc.wc.WM_RBUTTONUP)
        self.process.assert_not_called()
        self.tray.on_tray(10, 0, 1, sc.wc.WM_LBUTTONUP)
        self.assertEqual(self.process.call_args.args[0][-1], '--capture')
        self.tray.on_tray(10, 0, 1, sc.wc.WM_RBUTTONUP)
        self.assertNotIn('--capture', self.process.call_args.args[0])
        self.tray.on_tray(10, 0, 1, sc.wc.WM_RBUTTONUP)
        self.gui.PostMessage.assert_called_with(10, sc.wc.WM_CLOSE, 0, 0)
        self.assertEqual(self.gui.DestroyMenu.call_count, 3)
        self.assertEqual(self.process.call_count, 2)

    def test_release_only_registered(self):
        self.tray.active.add(sc.OPEN)
        self.tray.destroy(10, 0, 0, 0)
        self.gui.UnregisterHotKey.assert_called_once_with(10, sc.OPEN)
        self.gui.Shell_NotifyIcon.assert_called_once_with(self.gui.NIM_DELETE, (10,1))
        self.gui.PostQuitMessage.assert_called_once_with(0)
        self.process.assert_not_called()

    def test_duplicate_only_notifies(self):
        self.event.WaitForSingleObject.return_value = self.event.WAIT_TIMEOUT
        self.gui.FindWindow.return_value = 53
        sc.run()
        self.gui.PostMessage.assert_called_once_with(53, sc.SHOW_STATUS, 0, 0)
        self.gui.CreateWindow.assert_not_called()
        self.process.assert_not_called()
        self.event.ReleaseMutex.assert_not_called()
        self.event.CreateMutex.return_value.Close.assert_called_once()

    def test_stop(self):
        self.gui.FindWindow.side_effect = [0, 53, 0, 53, 53]
        self.assertTrue(sc.stop())
        self.gui.PostMessage.assert_not_called()
        self.assertTrue(sc.stop())
        self.gui.PostMessage.assert_called_once_with(53, sc.wc.WM_CLOSE, 0, 0)
        self.assertFalse(sc.stop(timeout=0))
        self.process.assert_not_called()

    def test_cli(self):
        entry = runpy.run_path(str(sc.BASE/'Quick.pyw'))['main']
        with patch.object(sc, 'run') as run, patch.object(sc, 'stop', return_value=True) as stop:
            for args, result in [([],0), (['--stop'],0), (['--capture'],2)]:
                with patch.object(sys, 'argv', ['Quick.pyw', *args]):
                    self.assertEqual(entry(), result)
            run.assert_called_once()
            stop.assert_called_once()


if __name__ == '__main__':
    main(verbosity=2)
