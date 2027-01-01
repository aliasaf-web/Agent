"""Runtime facts and the software capability gate. No distribution is assumed."""
from pathlib import Path
import unittest
from unittest.mock import patch

import engine
import facts
import packages
import software


DEBIAN = '''PRETTY_NAME="Debian GNU/Linux 13 (trixie)"
NAME="Debian GNU/Linux"
VERSION_ID="13"
ID=debian
'''
FEDORA = 'NAME="Fedora Linux"\nVERSION_ID=41\nID=fedora\n'
UBUNTU = 'PRETTY_NAME="Ubuntu 26.04 LTS"\nID=ubuntu\nID_LIKE=debian\n'
ARCH = 'NAME="Arch Linux"\nID=arch\n'
SUSE = 'NAME="openSUSE Tumbleweed"\nID="opensuse-tumbleweed"\nID_LIKE="opensuse suse"\n'


def info(managers=('apt',),release=DEBIAN,arch='x86_64',desktop='GNOME',session='wayland'):
    return dict(system=facts.parse_release(release),arch=arch,platform='Linux',
                managers=list(managers),elevation='pkexec',
                session=dict(type=session,desktop=desktop,graphical=bool(desktop)),
                init='systemd',container='',locale='en_GB')


class Release(unittest.TestCase):
    def test_families_from_id_and_id_like(self):
        for text,ident,family in ((DEBIAN,'debian','debian'),(FEDORA,'fedora','fedora'),
                                  (UBUNTU,'ubuntu','debian'),(ARCH,'arch','arch'),
                                  (SUSE,'opensuse-tumbleweed','suse'),
                                  ('ID=almalinux\n','almalinux','fedora'),
                                  ('ID=manjaro\n','manjaro','arch')):
            with self.subTest(text=text):
                parsed = facts.parse_release(text)
                self.assertEqual(parsed['id'],ident)
                self.assertEqual(parsed['family'],family)

    def test_quotes_comments_and_unknown(self):
        parsed = facts.parse_release('# comment\nID="debian"\nID_LIKE=\'ubuntu\'\nNAME=X\n')
        self.assertEqual(parsed['id'],'debian')
        self.assertEqual(parsed['like'],('ubuntu',))
        self.assertEqual(parsed['name'],'X')
        empty = facts.parse_release('')
        self.assertEqual(empty['name'],facts.UNKNOWN)
        self.assertEqual(empty['family'],'')
        self.assertEqual(facts.parse_release('ID=someos\n')['family'],'')

    def test_missing_system_files_never_raise(self):
        with patch('facts.platform.freedesktop_os_release',side_effect=OSError('missing')):
            with patch.object(Path,'read_text',side_effect=OSError('missing')):
                parsed = facts.release()
        self.assertEqual(parsed['name'],facts.UNKNOWN)
        self.assertEqual(parsed['family'],'')

    def test_standard_parser_is_used_when_available(self):
        with patch('facts.platform.freedesktop_os_release',return_value={'PRETTY_NAME':'Test Linux 42',
                                                                        'ID':'testos'}):
            parsed = facts.release()
        self.assertEqual(parsed['name'],'Test Linux 42')
        self.assertEqual(parsed['id'],'testos')


class Detection(unittest.TestCase):
    def test_managers_need_every_command(self):
        def which(name):
            installed = {'apt-get','apt-cache','dpkg-query','dpkg','pkexec','dnf'}
            return '/usr/bin/'+name if name in installed else None
        with patch('facts.shutil.which',side_effect=which):
            self.assertEqual(facts.managers(),['apt','dnf'])
            self.assertEqual(facts.elevation(),'pkexec')
        with patch('facts.shutil.which',return_value=None):
            self.assertEqual(facts.managers(),[])
            self.assertEqual(facts.elevation(),'')

    def test_partial_apt_is_not_a_manager(self):
        def which(name):
            return '/usr/bin/'+name if name in ('apt-get','apt-cache') else None
        with patch('facts.shutil.which',side_effect=which):
            self.assertEqual(facts.managers(),[])

    def test_probe_is_total(self):
        with patch('facts.shutil.which',return_value=None), \
             patch('facts.platform.freedesktop_os_release',side_effect=OSError('missing')), \
             patch.object(Path,'read_text',side_effect=OSError('missing')):
            probed = facts.probe()
            self.assertEqual(probed['managers'],[])
            self.assertIn('none detected',facts.summary(probed))
            self.assertIn(facts.UNKNOWN,facts.describe(probed))


class Wording(unittest.TestCase):
    def test_summary_reports_only_observed_facts(self):
        line = facts.summary(info(('dnf',),FEDORA))
        self.assertIn('Fedora Linux 41',line)
        self.assertIn('package manager: dnf',line)
        self.assertIn('GNOME',line)
        self.assertNotIn('Debian',line)
        self.assertNotIn('apt',line)
        self.assertIn('package manager: none detected',facts.summary(info(())))

    def test_describe_names_family_and_gaps(self):
        text = facts.describe(info(('apt',)))
        self.assertIn('Distribution family: debian',text)
        self.assertIn('Package managers: apt',text)
        self.assertIn('Elevation: pkexec',text)
        self.assertIn('none detected',facts.describe(info((),release='')))


class Capability(unittest.TestCase):
    def test_selection_is_by_presence(self):
        self.assertTrue(software.available(info(('apt',))))
        self.assertEqual(software.manager(info(('apt',))),'apt')
        self.assertTrue(software.capabilities(info(('apt',)))['simulate'])
        self.assertFalse(software.available(info(('dnf',))))
        self.assertIsNone(software.manager(info(())))
        self.assertEqual(software.capabilities(info(('dnf',))),{})

    def test_unsupported_message_names_the_real_system(self):
        message = software.unsupported(info(('dnf',)))
        self.assertIn('cannot install software',message)
        self.assertIn('DNF',message)
        self.assertIn('APT',message)
        self.assertIn('no package manager',software.unsupported(info(())))

    def test_no_local_command_runs_without_a_manager(self):
        with patch('software.available',return_value=False), patch('packages.subprocess') as run:
            with self.assertRaises(ValueError) as caught:
                packages.command([packages.APT,'--simulate','install','mpv'])
            run.run.assert_not_called()
        self.assertIn('cannot install software',str(caught.exception))

    def test_instructions_match_the_manager(self):
        with patch('software.available',return_value=False), \
             patch('software.unsupported',return_value='NOT SUPPORTED'):
            self.assertIn('NOT SUPPORTED',packages.instructions('mpv'))
        with patch('software.available',return_value=True):
            self.assertIn('sudo apt install mpv',packages.instructions('mpv'))

    def test_engine_offers_install_tools_only_when_supported(self):
        with patch('software.available',return_value=False):
            names = engine.available()
        self.assertFalse(set(packages.TOOLS) & set(names))
        self.assertIn('shell',names)
        self.assertIn('propose_install',engine.available())


if __name__ == '__main__':
    unittest.main()
