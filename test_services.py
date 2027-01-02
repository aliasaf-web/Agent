"""System services: whichever manager answers here, and never silently."""
import threading
import unittest
from unittest.mock import patch

import engine
import services

SAMPLE = """● NetworkManager.service - Network Manager
     Loaded: loaded (/usr/lib/systemd/system/NetworkManager.service; enabled)
     Active: active (running) since Thu 2027-01-01 09:00:00 GMT; 2h ago
"""


class Units(unittest.TestCase):
    def setUp(self):
        services.reset()
        self.addCleanup(services.reset)

    def available(self,client='',init='systemd',bus=True,other=None):
        services.reset()
        with patch.object(services,'systemctl',return_value=client),\
                patch.object(services.facts,'init',return_value=init),\
                patch.object(services,'reachable',return_value=bus),\
                patch.object(services.shutil,'which',return_value=other):
            return services.available()

    def test_available_follows_the_probed_init(self):
        self.assertTrue(self.available('/usr/bin/systemctl'))
        self.assertFalse(self.available('/usr/bin/systemctl',init=''))
        self.assertFalse(self.available(''))
        self.assertFalse(self.available('/usr/bin/systemctl',bus=False))

    def test_any_init_that_answers_is_offered(self):
        # No systemd here: rc-service or service answers instead of nothing.
        self.assertTrue(self.available('',init='',other='/sbin/rc-service'))
        self.assertTrue(self.available('',init='',other='/usr/sbin/service'))
        services.reset()
        with patch.object(services,'systemctl',return_value=''),\
                patch.object(services.shutil,'which',
                             side_effect=lambda name: '/sbin/rc-service' if name=='rc-service' else None):
            self.assertEqual(services.command('networking'),['/sbin/rc-service','networking','status'])

    def test_a_manager_without_a_bus_is_not_offered(self):
        services.reset()
        with patch.object(services,'systemctl',return_value='/usr/bin/systemctl'),\
                patch.object(services.facts,'init',return_value='systemd'),\
                patch.object(services.shutil,'which',return_value=None),\
                patch.object(services,'run',return_value=(1,'Failed to connect to bus: No such file or directory')):
            self.assertFalse(services.reachable())
            # No systemd and nothing else either: the tool is not offered.
            self.assertFalse(services.available())
        for state in ('running','degraded'):
            services.reset()
            with patch.object(services,'systemctl',return_value='/usr/bin/systemctl'),\
                    patch.object(services,'run',return_value=(1,state)):
                self.assertTrue(services.reachable())

    def test_only_plain_unit_names_are_accepted(self):
        for name in ('NetworkManager','sshd.service','user@1000.service','dbus.socket'):
            self.assertEqual(services.checked(name),name)
        self.assertEqual(services.checked(' NetworkManager '),'NetworkManager')
        for name in ('', 'nm; rm -rf /', '--now', 'a b', 'x'*200,
                     "$(id)", 'sshd|cat'):
            with self.assertRaises(ValueError,msg=name):
                services.checked(name)

    def status(self,code,out):
        with patch.object(services,'backend',return_value='systemd'),\
                patch.object(services,'systemctl',return_value='/usr/bin/systemctl'),\
                patch.object(services,'run',return_value=(code,out)):
            return services.status('NetworkManager')

    def test_status_reports_what_the_manager_says(self):
        self.assertIn('Active: active (running)',self.status(0,SAMPLE))
        self.assertIn('Active: active (running)',self.status(3,SAMPLE))
        self.assertIn('No service called NetworkManager is installed',
                      self.status(4,'Unit NetworkManager.service could not be found.'))
        with self.assertRaises(ValueError):
            self.status(1,'Failed to connect to bus')
        with self.assertRaises(ValueError):
            self.status(0,'')

    def test_status_uses_no_elevation(self):
        with patch.object(services,'backend',return_value='systemd'),\
                patch.object(services,'systemctl',return_value='/usr/bin/systemctl'),\
                patch.object(services,'run',return_value=(0,SAMPLE)) as run:
            services.status('NetworkManager')
        self.assertEqual(run.call_args.args[0][:3],
                         ['/usr/bin/systemctl','--no-pager','--full'])

    def control(self,*answers):
        with patch.object(services,'backend',return_value='systemd'),\
                patch.object(services,'systemctl',return_value='/usr/bin/systemctl'),\
                patch.object(services,'run',side_effect=list(answers)) as run:
            return services.control('NetworkManager','restart'),run

    def test_a_change_goes_through_polkit_and_is_verified(self):
        result,run = self.control((0,''),(0,SAMPLE))
        self.assertEqual(run.call_args_list[0].args[0],
                         ['/usr/bin/pkexec','--disable-internal-agent','/usr/bin/systemctl',
                          'restart','NetworkManager'])
        self.assertEqual(run.call_args_list[0].kwargs['timeout'],None)
        self.assertTrue(result.startswith('Restarted NetworkManager.'))
        self.assertIn('active (running)',result)

    def test_the_authentication_dialog_decides(self):
        self.assertEqual(self.control((126,''))[0],
                         'Restart cancelled at the authentication dialog.')
        with self.assertRaises(ValueError) as caught:
            self.control((127,''))
        self.assertIn('Administrator approval',str(caught.exception))
        with self.assertRaises(ValueError) as caught:
            self.control((1,'Job failed. See system logs.'))
        self.assertIn('refused the change',str(caught.exception))

    def test_only_three_changes_exist(self):
        for change in ('enable','disable','mask','/bin/sh'):
            with self.assertRaises(ValueError,msg=change), \
                 patch.object(services,'backend',return_value='systemd'):
                services.control('NetworkManager',change)
        self.assertEqual(services.CHANGES,('start','stop','restart'))

    def test_a_missing_client_is_reported_not_crashed(self):
        services.reset()
        with patch.object(services,'systemctl',return_value=''),\
                patch.object(services.shutil,'which',return_value=None):
            with self.assertRaises(ValueError) as caught:
                services.control('NetworkManager','restart')
        self.assertIn('does not provide a service manager',str(caught.exception))

    def test_describe_is_one_line_for_the_dialog(self):
        with patch.object(services,'backend',return_value='systemd'),\
                patch.object(services,'systemctl',return_value='/usr/bin/systemctl'),\
                patch.object(services,'run',return_value=(0,SAMPLE)):
            self.assertEqual(services.describe('NetworkManager'),
                             'NetworkManager · active (running) since Thu 2027-01-01 09:00:00 GMT; 2h ago')


class Wiring(unittest.TestCase):
    def test_tools_appear_only_where_systemd_runs(self):
        with patch.object(services,'available',return_value=True):
            names = engine.available()
        self.assertEqual(set(services.TOOLS)-set(names),set())
        with patch.object(services,'available',return_value=False):
            names = engine.available()
        self.assertEqual(set(services.TOOLS)&set(names),set())
        with patch.object(services,'available',return_value=True):
            self.assertNotIn('service_action',engine.available(shell=False))

    def test_the_engine_routes_a_status_check(self):
        with patch.object(services,'status',return_value='active (running)') as status:
            result = engine.perform(dict(action='service_status',name='NetworkManager'),
                                    '/tmp',threading.Event())
        self.assertEqual(result,'active (running)')
        status.assert_called_once_with('NetworkManager')

    def test_the_engine_routes_a_reviewed_change(self):
        with patch.object(services,'control',return_value='Restarted NetworkManager.') as control:
            result = engine.perform(dict(action='service_action',name='NetworkManager',
                                         change='restart'),'/tmp',threading.Event())
        self.assertEqual(result,'Restarted NetworkManager.')
        control.assert_called_once_with('NetworkManager','restart')

    def test_cancelled_changes_are_not_reported_as_success(self):
        for change in ('Start','Stop','Restart'):
            self.assertTrue(engine.result_failed('service_action',change+' cancelled at the authentication dialog.'))
        self.assertFalse(engine.result_failed('service_action','Restarted NetworkManager. Now active (running)'))


if __name__=='__main__':
    unittest.main()
