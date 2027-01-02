# SPDX-License-Identifier: MIT
"""Synthetic /proc and command-lock fixtures. Never invoke the user's Wine."""
import fcntl
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from container import wine_cleanup as wc


SERVER = (20, 123)
FUSION = wc.Sample(SERVER, ((23, 123),), False)
IDLE = wc.Sample(SERVER, (), False)
APP = r'C:\users\capsule\AppData\Local\Autodesk\webdeploy\production\fixture\Fusion360.exe'
DEPLOY = APP.rsplit('\\', 1)[0] + '\\'
EDGE = r'C:\Program Files (x86)\Microsoft\EdgeWebView\Application\1.2.3.4\msedgewebview2.exe'
PROFILE = r'--user-data-dir=C:\users\capsule\AppData\Local\ADPWebView\Fusion360\100\cache_1\EBWebView'


class CleanupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.proc = self.root / 'proc'
        self.prefix = self.root / 'wine'
        self.marker = self.root / 'enabled'
        self.marker.touch()
        self.gate = self.root / 'activity.lock'
        self.cycle = wc.Cycle()

    def process(self, pid, args, exe='wine-preloader', prefix=None):
        p = self.proc / str(pid)
        p.mkdir(parents=True)
        (p / 'exe').symlink_to('/opt/wine/bin/' + exe)
        (p / 'cmdline').write_bytes(b'\0'.join(os.fsencode(s) for s in args) + b'\0')
        (p / 'environ').write_bytes(os.fsencode('WINEPREFIX=' + str(prefix or self.prefix)) + b'\0')
        (p / 'stat').write_text(f'{pid} (changing worker) name) S ' + '0 ' * 18 + '123')
        return p

    def arm(self):
        self.assertFalse(self.cycle.observe(FUSION, 1))
        self.assertFalse(self.cycle.observe(IDLE, 2))
        self.assertTrue(self.cycle.observe(IDLE, 2 + wc.GRACE))

    def test_requires_matching_executable_and_prefix_even_if_name_changes(self):
        self.process(20, ['wineserver'], 'wineserver')
        self.process(21, [APP], prefix=self.root / 'other')
        self.process(22, [APP], exe='python3')
        self.assertEqual(wc.sample(self.prefix, self.proc), IDLE)
        self.process(23, [APP])
        self.assertEqual(wc.sample(self.prefix, self.proc), FUSION)
        self.process(24, [r'C:\tmp\Fusion360.exe'])
        self.assertTrue(wc.sample(self.prefix, self.proc).busy)

    def test_only_known_background_processes_can_remain(self):
        self.process(20, ['wineserver'], 'wineserver')
        self.process(21, [r'C:\windows\system32\services.exe'])
        self.process(22, [r'C:\windows\system32\explorer.exe', '/desktop'])
        self.process(23, [APP.replace('Fusion360.exe', 'ADPClientService.exe'), '-f', 'fixture'])
        self.process(24, [r'C:\Program Files (x86)\Microsoft\EdgeUpdate\MicrosoftEdgeUpdate.exe', '/c'])
        sample = wc.sample(self.prefix, self.proc)
        self.assertFalse(sample.busy)
        self.assertEqual(len(sample.background), 4)
        for command in ([r'C:\windows\system32\msiexec.exe'], [r'C:\tmp\services.exe'],
                        [r'C:\Program Files (x86)\Microsoft\EdgeUpdate\MicrosoftEdgeUpdate.exe', '/install'],
                        [r'C:\tmp\streamer.exe'], ['FusionLauncher.exe'], ['python.exe'], ['unknown']):
            with self.subTest(command=command):
                self.assertEqual(wc.role(command), 'busy')
        self.process(25, [r'C:\tmp\streamer.exe'])
        self.assertTrue(wc.sample(self.prefix, self.proc).busy)

    def test_identity_detection_includes_callbacks_but_cleanup_protects_them(self):
        identity = DEPLOY + r'Autodesk Identity Manager\AdskIdentityManager.exe'
        self.process(21, [identity], prefix=self.root / 'other')
        self.assertFalse(wc.sample(self.prefix, self.proc).identity_running)
        self.process(22, [identity, '--process_name', 'product', '--server_name', 'server'])
        server = wc.sample(self.prefix, self.proc)
        self.assertTrue(server.identity_running)
        self.assertFalse(server.busy)
        (self.proc / '22').rename(self.root / 'exited')
        self.process(23, [identity, 'callback'])
        callback = wc.sample(self.prefix, self.proc)
        self.assertTrue(callback.identity_running)
        self.assertTrue(callback.busy)

    def test_recognizes_only_expected_helper_invocations(self):
        identity = DEPLOY + r'Autodesk Identity Manager\AdskIdentityManager.exe'
        node = DEPLOY + r'NODEJS\node.exe'
        module = DEPLOY + r'FremontJsLib\lib.fremont.nodejs.js'
        profile = r'--user-data-dir=C:\users\capsule\AppData\Local\Autodesk\Identity Services\WebView2\EBWebView'
        for args in ([identity, '--process_name', 'product', '--server_name', 'server'],
                     [node, '--use-system-ca', module, '-s', 'id', '-p', '123', '-u'],
                     [DEPLOY + 'adexmtsv.exe', 'folder', '-p', 'fixture'],
                     [DEPLOY + 'QtWebEngineProcess.exe', '--type=renderer'],
                     [EDGE, '--webview-exe-name=Fusion360.exe', PROFILE],
                     [EDGE, '--webview-exe-name=AdskIdentityManager.exe', profile],
                     [EDGE, '--type=crashpad-handler', PROFILE]):
            with self.subTest(args=args):
                self.assertEqual(wc.role(args), 'helper')
        for args in ([identity, 'adskidmgr:/callback'], [node, 'other.js'],
                     [node, '--use-system-ca', 'other.js', '-s', 'id', '-p', '123', '-u'],
                     [DEPLOY + 'FusionLauncher.exe', '--update'],
                     [r'C:\other\QtWebEngineProcess.exe', '--type=renderer'],
                     [EDGE, '--webview-exe-name=Other.exe', PROFILE],
                     [EDGE, '--webview-exe-name=Fusion360.exe', profile],
                     [EDGE, '--webview-exe-name=Fusion360.exe', PROFILE, '--user-data-dir=other'],
                     [EDGE, '--type=crashpad-handler', '--user-data-dir=other']):
            with self.subTest(args=args):
                self.assertEqual(wc.role(args), 'busy')

    def test_crash_leaves_only_the_helpers_seen_during_the_same_session(self):
        self.process(20, ['wineserver'], 'wineserver')
        self.process(21, [DEPLOY + 'FusionLauncher.exe'])
        app = self.process(22, [APP])
        web = self.process(23, [EDGE, '--webview-exe-name=Fusion360.exe', PROFILE])
        def observe(t):
            return self.cycle.observe(wc.sample(self.prefix, self.proc), t)
        self.assertFalse(observe(0))
        app.rename(self.root / 'exited')
        self.assertFalse(observe(1))
        self.assertEqual(self.cycle.state, 'waiting-for-idle')
        web.rename(self.root / 'closed')
        self.assertFalse(observe(10))  # Changing helper set restarts the grace period.
        self.assertTrue(observe(10 + wc.GRACE))
        self.process(24, [DEPLOY + 'FusionLauncher.exe'])
        self.assertFalse(observe(25))
        self.assertEqual(self.cycle.state, 'waiting-for-other-clients')

    def test_late_launcher_and_reused_helper_pid_never_inherit_shutdown_permission(self):
        self.process(20, ['wineserver'], 'wineserver')
        app = self.process(21, [APP])
        late = self.process(22, [DEPLOY + 'FusionLauncher.exe'])
        (late / 'stat').write_text('22 (launcher) S ' + '0 ' * 18 + '124')
        self.cycle.observe(wc.sample(self.prefix, self.proc), 1)
        app.rename(self.root / 'exited')
        self.assertFalse(self.cycle.observe(wc.sample(self.prefix, self.proc), 2))
        self.assertEqual(self.cycle.state, 'waiting-for-other-clients')
        first = wc.Sample(SERVER, ((23, 123),), False, helpers=frozenset({((23, 100), 'helper')}))
        changed = wc.Sample(SERVER, (), False, helpers=frozenset({((23, 101), 'helper')}))
        self.cycle.observe(first, 3)
        self.cycle.observe(changed, 4)
        self.assertFalse(self.cycle.observe(changed, 100))
        self.assertEqual(self.cycle.state, 'waiting-for-other-clients')

    def test_unreadable_identity_and_overlapping_servers_fail_closed(self):
        self.process(20, ['wineserver'], 'wineserver')
        client = self.process(21, [APP])
        (client / 'stat').write_text('invalid')
        self.assertTrue(wc.sample(self.prefix, self.proc).busy)
        self.process(22, ['wineserver'], 'wineserver')
        self.assertIsNone(wc.sample(self.prefix, self.proc).server)

    def test_launcher_only_never_arms_or_terminates_server(self):
        self.assertFalse(self.cycle.observe(wc.Sample(SERVER, (), True), 0))
        self.assertFalse(self.cycle.observe(IDLE, 1000))
        self.assertFalse(self.cycle.observe(IDLE, 2000))

    def test_watcher_follows_two_servers_and_stops_when_disabled(self):
        # Include the final rescan under the command lock for each exit.
        samples = []
        for server in (SERVER, (50, 321)):
            samples.append(wc.Sample(server, ((23, 123),), False))
            samples.extend([wc.Sample(server, (), False)] * 3)
        states = []

        def tick(_seconds):
            states.append((self.root / 'wine-cleanup.status').read_text().strip())
            if len(states) == 6:
                self.marker.unlink()

        with patch.object(wc, 'sample', side_effect=samples), \
                patch.object(wc.time, 'monotonic', side_effect=[0, 1, 11, 11, 12, 13, 23, 23]), \
                patch.object(wc.time, 'sleep', side_effect=tick), \
                patch.object(wc, 'end_server', return_value=True) as stop:
            wc.watch(self.prefix, self.root, self.marker)
            self.assertEqual(stop.call_count, 2)
        self.assertEqual(states, ['fusion-running', 'waiting-for-idle', 'cleaned'] * 2)

    def test_second_watcher_leaves_the_first_in_control(self):
        with (self.root / 'wine-cleanup.lock').open('a') as lock, \
                patch.object(wc, 'sample', side_effect=AssertionError('duplicate monitor')):
            fcntl.flock(lock, fcntl.LOCK_EX)
            wc.watch(self.prefix, self.root, self.marker)
        self.assertFalse((self.root / 'wine-cleanup.status').exists())

    def test_relaunch_and_busy_client_restart_the_full_grace_period(self):
        for event in (FUSION, wc.Sample(SERVER, (), True), wc.Sample(SERVER, (), False, ((1, 2),))):
            with self.subTest(event=event):
                cycle = wc.Cycle()
                for current, t in ((FUSION, 0), (IDLE, 1), (event, 9), (IDLE, 10), (IDLE, 19)):
                    self.assertFalse(cycle.observe(current, t))
                self.assertTrue(cycle.observe(IDLE, 20))

    def test_replacement_server_or_lost_server_cannot_inherit_cleanup(self):
        for server in (None, (20, 124), (30, 123)):
            self.cycle.observe(FUSION, 0)
            self.cycle.observe(IDLE, 1)
            self.assertFalse(self.cycle.observe(wc.Sample(server, (), False), 25))
            self.assertFalse(self.cycle.observe(IDLE, 100))

    def test_inflight_command_prevents_shutdown_and_resets_grace(self):
        self.arm()
        with self.gate.open('a') as command, self.gate.open('a') as watcher, patch.object(wc, 'end_server') as stop:
            fcntl.flock(command, fcntl.LOCK_SH)
            wc.cleanup(self.cycle, self.marker, watcher, self.prefix)
            stop.assert_not_called()
            self.assertFalse(self.cycle.observe(IDLE, 100))

    def test_final_recheck_catches_new_launch_and_disable(self):
        self.arm()
        with self.gate.open('a') as gate, patch.object(wc, 'end_server') as stop:
            with patch.object(wc, 'sample', return_value=FUSION):
                wc.cleanup(self.cycle, self.marker, gate, self.prefix)
            self.arm()
            self.marker.unlink()
            with patch.object(wc, 'sample', return_value=IDLE):
                wc.cleanup(self.cycle, self.marker, gate, self.prefix)
            stop.assert_not_called()

    def test_each_confirmed_exit_ends_only_its_prefix_and_waits(self):
        with self.gate.open('a') as gate, patch.object(wc, 'sample', return_value=IDLE), \
                patch.object(wc.subprocess, 'run') as run:
            run.return_value.returncode = 0
            for _ in range(2):
                self.arm()
                wc.cleanup(self.cycle, self.marker, gate, self.prefix)
                self.assertEqual(self.cycle.state, 'cleaned')
                self.assertFalse(self.cycle.observe(IDLE, 500))
            self.assertEqual([c.args[0] for c in run.call_args_list],
                             [['wineserver', '-k'], ['wineserver', '-w']] * 2)
            for call in run.call_args_list:
                self.assertEqual(call.kwargs['env']['WINEPREFIX'], str(self.prefix))
                self.assertGreater(call.kwargs['timeout'], 0)

    def test_timeout_does_not_loop_or_report_success(self):
        self.arm()
        with self.gate.open('a') as gate, patch.object(wc, 'sample', return_value=IDLE), \
                patch.object(wc.subprocess, 'run', side_effect=subprocess.TimeoutExpired('wineserver', 10)) as run:
            wc.cleanup(self.cycle, self.marker, gate, self.prefix)
            self.assertEqual(self.cycle.state, 'cleanup-failed')
            self.assertFalse(self.cycle.observe(IDLE, 500))
            run.assert_called_once()
