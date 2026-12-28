"""Offline integration tests. Do not read the desktop or install a certificate."""
from contextlib import nullcontext
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
import zipfile,sys
import capture, install, menu_setup, sled


class RegistryDiagnostic(unittest.TestCase):
    def test_isolated_registry_does_not_hide_shortcuts_or_request_install(self):
        with patch.object(sys, 'stdout', StringIO()) as output, \
             patch.object(sys, 'argv', ['install.py','--check','--open']), \
             patch.object(install, 'prepare') as prepare, \
             patch.object(install, 'shortcut_locations', return_value=[]), \
             patch.object(install, 'StartLinks') as links, \
             patch.object(install, 'tray_autostart', return_value=False), \
             patch.object(install, 'register') as register, patch.object(install, 'remove') as remove, \
             patch.object(install.subprocess, 'Popen') as launch, \
             patch.object(install.subprocess, 'run') as run, \
             patch.object(install.ctypes.windll.shell32, 'SHChangeNotify') as notify, \
             patch.object(install.winreg, 'OpenKey', side_effect=FileNotFoundError) as read:
            links.return_value.summary.return_value = 'Ctrl+Alt+F'
            self.assertEqual(install.main(), 1)
            self.assertEqual(read.call_count, 4*len(install.TYPES) + 2)
            links.return_value.apply.assert_called_once_with(False, check=True)
            for action in (prepare, register, remove, launch, run, notify):
                action.assert_not_called()
        report = output.getvalue()
        self.assertIn('совпало 0 из 56', report)
        self.assertIn('совпало 0 из 2', report)
        self.assertIn('Ctrl+Alt+F', report)
        self.assertNotIn('Install.cmd', report)
        self.assertIn('не проверялись', report)

    def test_reports_missing_value_denial_and_wrong_type_separately(self):
        registry = install.winreg
        def read(hive, path, reserved, rights):
            self.assertEqual((hive, rights), (install.HK, registry.KEY_QUERY_VALUE))
            if path == 'blocked':
                raise PermissionError
            return nullcontext(path)

        def query(path, name):
            if path == 'missing':
                raise FileNotFoundError
            if path == 'wrong':
                return 'correct', registry.REG_EXPAND_SZ
            return 'correct', registry.REG_SZ

        entries = [(path, {'Icon':'correct'}) for path in ('blocked','missing','wrong','ok')]
        with patch.object(sys, 'stdout', StringIO()) as output, \
             patch.object(registry, 'OpenKey', side_effect=read), \
             patch.object(registry, 'QueryValueEx', side_effect=query):
            with self.assertRaises(OSError):
                install.check_registry(entries)
            report = output.getvalue()
            self.assertIn('совпало 1 из 4', report)
            self.assertIn('Доступ запрещён', report)
            self.assertIn('Параметр не найден', report)
            self.assertIn('Отличается значение или тип', report)
            self.assertNotIn('Раздел не найден', report)

    def test_check_reads_exact_registration_plan(self):
        records = dict(install.menu())
        with patch.object(sys, 'stdout', StringIO()) as output, \
             patch.object(install.winreg, 'OpenKey', side_effect=lambda _, path, *a: nullcontext(path)), \
             patch.object(install.winreg, 'QueryValueEx',
                          side_effect=lambda path, name: (records[path][name], install.winreg.REG_SZ)), \
             patch.object(install.ctypes.windll.shell32, 'SHChangeNotify') as notify:
            install.registry(check=True)
            notify.assert_not_called()
        self.assertIn('совпало 56 из 56', output.getvalue())
        self.assertIn('совпало 2 из 2', output.getvalue())


class WindowsEntry(unittest.TestCase):
    def test_capture_selects_network_only_by_choice(self):
        for online,selected in [(True,False),(True,True),(False,True)]:
            with patch('sys.argv',['Start.pyw','--capture']),patch.object(sled,'local_window',False), \
                 patch.object(sled,'getpref',return_value=int(online)),patch.object(sled,'key',return_value='test'), \
                 patch.object(capture,'pick',return_value=(b'sample',selected)) as picker, \
                 patch.object(sled,'begin') as start,patch.object(sled,'serve') as serve:
                sled.main()
                picker.assert_called_once_with(online,online)
                self.assertIs(start.call_args.kwargs['online'],online and selected)
                serve.assert_called_once()

    def test_cancel_does_not_start_server(self):
        with patch('sys.argv',['Start.pyw','--capture']),patch.object(sled,'getpref',return_value=0), \
             patch.object(capture,'pick',return_value=None),patch.object(sled,'begin') as start,patch.object(sled,'serve') as serve:
            sled.main()
            start.assert_not_called()
            serve.assert_not_called()

    def test_shortcut(self):
        shortcuts={name:key for _,name,key in install.shortcut_locations()}
        self.assertEqual(shortcuts[install.CAPTURE_TITLE],0x653)
        self.assertEqual(shortcuts[install.TITLE],0x646)

    def test_package(self):
        menu_setup.verify()
        with zipfile.ZipFile(menu_setup.MODERN/'SledPhoto.msix') as z:
            self.assertIsNone(z.testzip())
            self.assertIn('AppxSignature.p7x',z.namelist())
            xml=ET.fromstring(z.read('AppxManifest.xml'))
        cls=xml.find('.//{*}Class')
        self.assertEqual(cls.attrib['Id'],xml.find('.//{*}Verb').attrib['Clsid'])
        self.assertTrue((menu_setup.BASE/cls.attrib['Path']).is_file())
        self.assertEqual(xml.find('.//{*}Application').attrib['Executable'],'Sled.exe')
        identity=xml.find('{*}Identity').attrib
        launch=ET.parse(menu_setup.MODERN/'Sled.exe.manifest').find('{*}msix').attrib
        self.assertEqual(identity['Publisher'],launch['publisher'])
        self.assertEqual(identity['Name'],launch['packageName'])
        self.assertEqual(xml.find('.//{*}Application').attrib['Id'],launch['applicationId'])

    def test_menu_cancel(self):
        with patch.object(menu_setup.ctypes.windll.user32,'MessageBoxW',return_value=7),patch.object(menu_setup,'install_menu') as setup:
            self.assertEqual(menu_setup.main(),0)
            setup.assert_not_called()

    def test_windows_denial_does_not_attempt_certificate_import(self):
        with patch.object(install,'prepare'),patch.object(menu_setup,'run_ps',side_effect=RuntimeError('denied')) as ps, \
             patch.object(sys,'getwindowsversion',return_value=SimpleNamespace(build=26300)):
            with self.assertRaises(RuntimeError):
                menu_setup.install_menu()
            ps.assert_called_once_with(menu_setup.CHECK)
