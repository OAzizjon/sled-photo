"""Check pinned certificate, command scope and deployment sequence without touching any store."""
from unittest import TestCase
from unittest.mock import Mock,patch
from types import SimpleNamespace
import sys
import menu_setup as m
import install


class MenuTrust(TestCase):
    def setUp(self):
        for target,field,value in [(sys,'getwindowsversion',lambda:SimpleNamespace(build=26300)),(install,'prepare',Mock()),
                                   (m,'OWNED',Mock()),(m.subprocess,'run',Mock(return_value=SimpleNamespace(returncode=0)))]:
            p=patch.object(target,field,value)
            p.start()
            self.addCleanup(p.stop)

    def test_interactive_installs_only_pinned_certificate(self):
        with patch.object(m,'run_ps',side_effect=['untrusted','trusted','ready']) as ps,patch.object(m,'_certutil') as cert:
            self.assertEqual(m.install_menu(interactive=True),'added')
            self.assertEqual([call.args[0] for call in ps.call_args_list],[m.CHECK,m.TRUST,m.ADD])
            cert.assert_called_once_with(['-addstore','TrustedPeople',str(m.CERT)])
            m.OWNED.write_text.assert_called_once_with(m.THUMB,encoding='ascii')

    def test_no_silent_machine_changes(self):
        with patch.object(m,'run_ps',return_value='untrusted') as ps,patch.object(m,'_certutil') as cert:
            with self.assertRaisesRegex(RuntimeError,'0x800B0109'):
                m.install_menu()
            ps.assert_called_once_with(m.CHECK)
            cert.assert_not_called()

    def test_trusted_skips_admin(self):
        with patch.object(m,'run_ps',side_effect=['trusted','ready']),patch.object(m,'_certutil') as cert:
            self.assertEqual(m.install_menu(interactive=True),'added')
            cert.assert_not_called()
            m.OWNED.write_text.assert_not_called()

    def test_already_registered_skips_installation(self):
        with patch.object(m,'run_ps',return_value='ready') as ps,patch.object(m,'_certutil') as cert:
            self.assertEqual(m.install_menu(interactive=True),'already')
            ps.assert_called_once_with(m.CHECK)
            cert.assert_not_called()

    def test_uac_cancel_does_not_deploy(self):
        with patch.object(m,'run_ps',return_value='untrusted') as ps,patch.object(m,'_certutil',side_effect=RuntimeError('cancelled')):
            with self.assertRaisesRegex(RuntimeError,'cancelled'):
                m.install_menu(interactive=True)
            ps.assert_called_once_with(m.CHECK)
            m.OWNED.write_text.assert_not_called()

    def test_mismatch_stops_before_admin(self):
        with patch.object(m,'CERT_HASH','0'*64),patch.object(m,'_certutil') as cert:
            with self.assertRaises(ValueError):
                m.add_certificate()
            cert.assert_not_called()

    def test_removal_is_limited_to_owned_cert(self):
        with patch.object(m,'run_ps',side_effect=['trusted','untrusted']),patch.object(m,'ask',return_value=True),patch.object(m,'_certutil') as cert:
            m.OWNED.is_file.return_value=False
            m.cleanup_certificate()
            cert.assert_not_called()
            m.OWNED.is_file.return_value=True
            m.OWNED.read_text.return_value=m.THUMB
            m.cleanup_certificate()
            cert.assert_called_once_with(['-delstore','TrustedPeople',m.THUMB])

    def test_human_error(self):
        self.assertIn('TrustedPeople',m.describe_error('Add-AppxPackage : Deployment failed with HRESULT:\r\n0x800B0109'))
        self.assertIn('0x80070005',m.describe_error('UnauthorizedAccessException'))
        self.assertNotIn('Import-Certificate',m.ADD)
        self.assertIn('LocalMachine\\TrustedPeople',m.HEADER)
