"""Isolated setup tests. No real helpers, shortcuts, dialogs or keyboard input."""
from contextlib import ExitStack
import io
from pathlib import Path
import sys
import tempfile
from unittest import TestCase, main
from unittest.mock import Mock, patch

import hotkey_setup as setup
import install
import shortcuts


def report(s=0, f=0, backup=1409):
    return {key: shortcuts._record(key, error, backup if error == 1409 else 0)
            for key, error in [('S', s), ('F', f)]}


class HotkeySetup(TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.startup = False
        self.running = False
        self.status = report()
        self.config = stack.enter_context(patch.object(setup.install, 'tray_autostart',
                                                       side_effect=self.autostart))
        self.plan = stack.enter_context(patch.object(install, 'StartLinks')).return_value
        self.plan.summary.return_value = 'Ctrl+Alt+F'
        self.links = self.plan.apply
        self.start = stack.enter_context(patch.object(setup.subprocess, 'Popen',
                                                       side_effect=self.spawn))
        stack.enter_context(patch.object(setup.time, 'sleep'))
        stack.enter_context(patch.object(shortcuts, 'is_running', side_effect=lambda: self.running))
        self.stop = stack.enter_context(patch.object(shortcuts, 'stop', side_effect=self.close))
        self.query = stack.enter_context(patch.object(shortcuts, 'get_status',
                                                      side_effect=lambda **kw: self.status))

    def autostart(self, enable=None):
        if enable is not None:
            self.startup = enable
        return self.startup

    def spawn(self, *args, **kwargs):
        self.running = True
        return Mock(poll=Mock(return_value=None))

    def close(self):
        self.running = False
        return True

    def test_normal(self):
        message = setup.configure(True)
        self.assertIn('Ctrl+Alt+F · активно', message)
        self.assertIn('Ctrl+Alt+S · активно', message)
        self.assertTrue(self.startup and self.running)
        self.assertEqual(self.start.call_args.args[0],
                         [str(setup.install.WIN), '-B', str(setup.install.BASE/'Quick.pyw')])
        self.links.assert_called_once_with(True)
        self.query.assert_called_once()

    def test_active_helper_stays_running(self):
        self.running = self.startup = True
        setup.configure(True)
        self.stop.assert_not_called()
        self.start.assert_not_called()
        self.assertEqual(self.query.call_count, 2)

    def test_old_helper_replaced(self):
        self.running = self.startup = True
        self.query.side_effect = [None, report(1409, 0, 0)]
        message = setup.configure(True)
        self.assertIn('Ctrl+Shift+Alt+S · активно', message)
        self.assertIn('Ctrl+Alt+F · активно', message)
        self.stop.assert_called_once()
        self.start.assert_called_once()
        self.assertTrue(self.running and self.startup)

    def test_old_helper_releases_mutex_late(self):
        self.running = self.startup = True
        self.query.side_effect = [None, report()]
        def delayed_spawn(*args, **kwargs):
            if self.start.call_count == 1:
                return Mock(poll=Mock(return_value=0))
            return self.spawn(*args, **kwargs)
        self.start.side_effect = delayed_spawn
        self.assertIn('Обе команды', setup.configure(True))
        self.assertEqual(self.start.call_count, 2)
        self.assertTrue(self.running and self.startup)

    def test_enabled_but_previously_exited(self):
        self.startup = True
        self.status = report(5, 5)
        with self.assertRaisesRegex(OSError, 'ни одного'):
            setup.configure(True)
        self.assertFalse(self.running)
        self.assertTrue(self.startup)
        self.start.assert_called_once()
        self.plan.restore.assert_called_once()

    def test_partial_success(self):
        self.status = report(5, 0)
        message = setup.configure(True)
        self.assertIn('одно сочетание', message)
        self.assertIn('Ctrl+Alt+S · ошибка 5', message)
        self.assertIn('Ctrl+Alt+F · активно', message)
        self.assertTrue(self.startup and self.running)

    def test_both_unavailable_no_install(self):
        self.status = report(1409, 1409)
        with self.assertRaisesRegex(OSError, 'ни одного'):
            setup.configure(True)
        self.assertFalse(self.running or self.startup)
        self.links.assert_called_once_with(True)
        self.plan.restore.assert_called_once()
        self.config.assert_called_once_with()

    def test_failure_restores_old_running_state_independently(self):
        self.running = True
        self.query.side_effect = [None, report(1409, 5)]
        with self.assertRaisesRegex(OSError, 'ни одного'):
            setup.configure(True)
        self.assertFalse(self.startup)
        self.assertTrue(self.running)
        self.assertEqual(self.start.call_count, 2)
        self.assertEqual(self.stop.call_count, 2)
        self.plan.restore.assert_called_once()

    def test_failed_autostart_write(self):
        self.config.side_effect = [False, PermissionError('blocked'), False]
        with self.assertRaisesRegex(PermissionError, 'blocked'):
            setup.configure(True)
        self.assertFalse(self.running)
        self.config.assert_called_with(False)
        self.plan.restore.assert_called_once()

    def test_refused_stop_preserves_state(self):
        self.running = self.startup = True
        self.stop.side_effect = None
        self.stop.return_value = False
        with self.assertRaisesRegex(OSError, 'Закройте'):
            setup.configure(False)
        self.assertTrue(self.running and self.startup)
        self.links.assert_not_called()
        self.start.assert_not_called()

    def test_disabled(self):
        self.startup = self.running = True
        self.assertIn('отключён', setup.configure(False))
        self.assertFalse(self.running or self.startup)
        self.links.assert_called_once_with(False)
        self.start.assert_not_called()

    def test_no_status_timeout(self):
        self.status = None
        with patch.object(setup.time, 'monotonic', side_effect=[0,1,7]):
            with self.assertRaisesRegex(OSError, 'Нет ответа'):
                setup.configure(True)
        self.assertFalse(self.running or self.startup)
        self.plan.restore.assert_called_once()

    def test_restoration_error_does_not_skip_restart(self):
        self.running = self.startup = True
        self.links.side_effect = OSError('write denied')
        self.plan.restore.side_effect = OSError('rollback denied')
        with self.assertRaisesRegex(OSError, 'rollback denied'):
            setup.configure(False)
        self.assertTrue(self.startup and self.running)

    def test_cancel(self):
        with patch.object(setup.ctypes.windll.user32, 'MessageBoxW', return_value=2):
            setup.main()
        self.config.assert_not_called()
        self.links.assert_not_called()
        self.start.assert_not_called()


class UserAssignments(TestCase):
    """Real .lnk files in a temporary folder, no Explorer notifications or HKCU."""
    def setUp(self):
        from win32com.shell import shell
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.folder = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.backup = self.folder/'backup.json'
        stack.enter_context(patch.object(install, 'KEY_BACKUP', self.backup))
        stack.enter_context(patch.object(shell, 'SHChangeNotify'))
        stack.enter_context(patch.object(install, 'shortcut_locations', return_value=[
            (self.folder, install.TITLE, install.HOTKEY),
            (self.folder, install.CAPTURE_TITLE, install.CAPTURE_KEY)]))
        stack.enter_context(patch.object(install, 'prepare'))
        self.registry = stack.enter_context(patch.object(install, 'registry'))
        self.tray = stack.enter_context(patch.object(install, 'tray_autostart', return_value=False))
        self.query = stack.enter_context(patch.object(shortcuts, 'get_status', return_value=None))
        self.output = stack.enter_context(patch.object(sys, 'stdout', io.StringIO()))
        self.custom = (0x074b, 0)  # Ctrl+Alt+Shift+K, user deliberately removed the other hotkey
        self.write(*self.custom)

    def write(self, first, second):
        for name, key in zip((install.TITLE, install.CAPTURE_TITLE), (first, second)):
            install.shortcut(self.folder, name, key)

    def read(self):
        return tuple(install.shortcut(self.folder, name, 0, read=True)
                     for name in (install.TITLE, install.CAPTURE_TITLE))

    def run_installer(self, *args):
        self.output.seek(0)
        self.output.truncate()
        with patch.object(sys, 'argv', ['install.py', *args]):
            self.assertEqual(install.main(), 0, self.output.getvalue())
        return self.output.getvalue()

    def test_shell_reinstall_and_check(self):
        output = self.run_installer('--shortcuts-only')
        self.assertNotIn('Ctrl+Alt+F', output)
        self.assertIn('Ctrl+Shift+Alt+K', output)
        self.assertIn('не назначено', output)
        self.assertEqual(self.read(), self.custom)
        before = {f: f.read_bytes() for f in self.folder.iterdir()}
        self.run_installer('--check')
        self.registry.assert_called_once_with(False, True)
        self.assertEqual(before, {f: f.read_bytes() for f in self.folder.iterdir()})

    def test_roundtrip_with_tray_reinstall(self):
        install.StartLinks(False).apply(True)
        self.assertEqual(self.read(), (0,0))
        self.assertEqual(install._saved_keys()[install.TITLE], self.custom[0])
        self.tray.return_value = True
        self.query.return_value = report(1409,0,0)
        output = self.run_installer('--shortcuts-only')
        self.assertIn('Ctrl+Shift+Alt+S', output)
        self.run_installer('--quick-only')
        self.run_installer('--check')
        self.assertEqual(self.read(), (0,0))
        install.StartLinks(True).apply(False)
        self.assertEqual(self.read(), self.custom)

    def test_newer_manual_change_wins(self):
        install.StartLinks(False).apply(True)
        self.write(0, 0x0654)
        self.tray.return_value = True
        self.run_installer('--shortcuts-only')
        install.StartLinks(True).apply(False)
        self.assertEqual(self.read(), (self.custom[0], 0x0654))

    def test_failure_after_first_write(self):
        plan = install.StartLinks(False)
        original = install.shortcut
        def failing(folder, name, *args, **kwargs):
            if name == install.CAPTURE_TITLE:
                raise PermissionError('denied')
            return original(folder, name, *args, **kwargs)
        with patch.object(install, 'shortcut', side_effect=failing):
            with self.assertRaises(PermissionError):
                plan.apply(True)
        plan.restore()
        self.assertEqual(self.read(), self.custom)
        self.assertFalse(self.backup.exists())

    def test_failed_disable_keeps_backup(self):
        install.StartLinks(False).apply(True)
        plan = install.StartLinks(True)
        plan.apply(False)
        plan.restore()
        self.assertEqual(self.read(), (0,0))
        install.StartLinks(True).apply(False)
        self.assertEqual(self.read(), self.custom)

    def test_legacy_tray_without_backup(self):
        self.write(0,0)
        install.StartLinks(True).apply(False)
        self.assertEqual(self.read(), (install.HOTKEY, install.CAPTURE_KEY))


if __name__ == '__main__':
    main(verbosity=2)
