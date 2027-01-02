# SPDX-License-Identifier: MIT
"""Synthetic startup paths. Never run Wine, the vendor app or a host dialog."""
import fcntl
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from container import startup as st
from container.wine_cleanup import Sample
from container.startup import response as native_response


EMPTY = Sample(None, (), False)
SERVER = (20, 100)
IDLE = Sample(SERVER, (), False)
FUSION = Sample(SERVER, ((23, 104),), False)
DONE = b'PERF: StartupCompleteTask 2.123 END.\r\n'


class StartupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.proc = self.enterContext(patch.object(st, 'PROC', self.root / 'proc'))
        self.now = 0
        self.sample = Mock(return_value=EMPTY)
        self.monitor = st.Startup(self.root, self.root, self.sample, None)
        self.monitor.cleanup = self.root / 'wine-cleanup'
        self.local = self.root / 'drive_c/users/fixture/AppData/Local/Autodesk'
        self.first = self.local / 'Neutron Platform/logs/AppLogFile1.log'
        self.second = self.local / 'Autodesk Fusion 360/account/logs/AppLogFile2.log'
        self.first.parent.mkdir(parents=True)
        self.second.parent.mkdir(parents=True)
        self.popen = self.enterContext(patch.object(st.subprocess, 'Popen'))
        self.popen.return_value.poll.return_value = 0
        self.events = self.enterContext(patch.object(st, 'announce'))
        self.window = self.enterContext(patch.object(st, 'main_window', return_value=88))
        self.response = self.enterContext(patch.object(st, 'response', return_value='responsive'))
        self.enterContext(patch.object(st.time, 'monotonic', side_effect=lambda: self.now))
        self.enterContext(patch.object(st.time, 'sleep', side_effect=self.sleep))

    def sleep(self, delay):
        self.now += delay
        self.assertLess(self.now, 800, 'unbounded monitor')

    def install_identity(self):
        build = self.local / 'webdeploy/production/build'
        helper = build / 'Autodesk Identity Manager/AdskIdentityManager.exe'
        helper.parent.mkdir(parents=True)
        helper.touch()
        app = build / 'Fusion360.exe'
        app.touch()
        cmd = self.proc / '23/cmdline'
        cmd.parent.mkdir(parents=True)
        cmd.write_bytes(b'C:\\' + str(app.relative_to(self.root / 'drive_c')).replace('/', '\\').encode() + b'\0')
        helper.with_suffix('.config').write_text(json.dumps({'ssoServer': {
            'processName': st.SSO_PROCESS, 'serverName': st.SSO_SERVER}}), encoding='utf-8-sig')
        return helper

    def test_early_manager_uses_only_running_build_once_before_authentication(self):
        helper = self.install_identity()

        def progress(prefix):
            # The launcher can take time to prepare Wine on a cold start.
            if self.now < 12:
                return EMPTY
            if self.now == 14:
                self.second.write_bytes(DONE)
            return FUSION
        self.sample.side_effect = progress
        self.assertEqual(self.monitor.launch(['--webview-wine']), 'ready')
        self.assertEqual(self.popen.call_count, 2)
        self.popen.assert_called_with(
            ['wine', r'C:\users\fixture\AppData\Local\Autodesk\webdeploy\production\build'
             r'\Autodesk Identity Manager\AdskIdentityManager.exe',
             '--process_name', 'Autodesk.IDSDK.DefaultProcess-v2',
             '--server_name', 'Autodesk.IDSDK.DefaultServer-v2'],
            cwd=helper.parent, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL)
        self.events.assert_any_call('identity-dispatched')

    def test_skip_manager_on_activity_change_or_existing_instance(self):
        self.install_identity()
        log = st.Milestones(self.root)
        running = Sample(SERVER, FUSION.applications, False, identity_running=True)
        self.assertIsNone(self.monitor.start_identity(running, log))
        self.sample.assert_not_called()
        for state in (running, EMPTY, Sample(SERVER, ((23, 999),), False),
                      Sample((20, 101), FUSION.applications, False)):
            self.sample.return_value = state
            self.assertIsNone(self.monitor.start_identity(FUSION, log))
        with self.monitor.gate.open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.sample.return_value = FUSION
            self.assertIsNone(self.monitor.start_identity(FUSION, log))
        self.popen.assert_not_called()

    def test_activity_while_checking_configuration_cancels_dispatch(self):
        self.install_identity()
        self.sample.return_value = FUSION
        for line in (b'PERF: ***authenticateStartup START.\n', b'beginShutdown\n'):
            log = st.Milestones(self.root)
            with self.first.open('ab') as stream:
                stream.write(line)
            self.assertIsNone(self.monitor.start_identity(FUSION, log))
        self.popen.assert_not_called()

    def test_unknown_config_and_redirected_executable_leave_startup_to_fusion(self):
        helper = self.install_identity()
        log = st.Milestones(self.root)
        self.sample.return_value = FUSION
        config = helper.with_suffix('.config')
        valid = config.read_bytes()
        for data in ('invalid', '{}', '{"ssoServer":{"processName":"other","serverName":"unknown"}}'):
            config.write_text(data)
            self.assertIsNone(self.monitor.start_identity(FUSION, log))
        config.write_bytes(valid)
        helper.rename(self.root / 'outside')
        helper.symlink_to(self.root / 'outside')
        self.assertIsNone(self.monitor.start_identity(FUSION, log))
        self.popen.assert_not_called()

    def test_launcher_override_or_authentication_in_progress_skips_manager(self):
        self.install_identity()
        for args, line in [(['--webview-wine', '--launcher', 'custom.exe'], b''),
                           (['--webview-wine'], b'PERF: ***authenticateStartup START.\n'),
                           ([], b'')]:
            self.now = 0
            self.popen.reset_mock()
            self.first.unlink(missing_ok=True)
            self.second.unlink(missing_ok=True)
            def progress(prefix):
                if not self.popen.called:
                    return EMPTY
                self.first.write_bytes(line)
                if self.now:
                    self.second.write_bytes(DONE)
                return FUSION
            self.sample.side_effect = progress
            self.assertEqual(self.monitor.launch(args), 'ready')
            self.popen.assert_called_once()

    def test_brief_extra_process_must_leave_only_original_alive(self):
        both = Sample(SERVER, ((23, 104), (24, 107)), False)
        for last in [both, EMPTY, Sample(SERVER, ((24, 107),), False),
                     Sample((20, 110), FUSION.applications, False)]:
            self.sample.side_effect = [EMPTY, FUSION, both, last]
            self.assertEqual(self.monitor.launch([]), 'session-changed')
        self.assertEqual(self.popen.call_count, 4)
        self.sample.side_effect = [EMPTY, FUSION, both, FUSION, FUSION]
        def complete(display, pid):
            if self.window.call_count == 2:
                self.second.write_bytes(DONE)
            return 88
        self.window.reset_mock()
        self.window.side_effect = complete
        self.assertEqual(self.monitor.launch([]), 'ready')
        self.response.assert_called_once()

    def test_ignores_old_launches_and_reads_new_log_across_rotation_and_split_line(self):
        self.first.write_bytes(DONE)
        log = st.Milestones(self.root)
        log.update()
        self.assertEqual(log.phase, 0)
        with self.first.open('ab') as out:
            out.write(b'PERF: ***authenticateStartup START.\n')
        log.update()
        self.assertEqual(log.phase, 1)
        self.second.write_bytes(b'PERF: ***authenticateStartup 4.33 END.\n' + DONE[:14])
        log.update()
        self.assertEqual(log.phase, 2)
        with self.second.open('ab') as out:
            out.write(DONE[14:])
        log.update()
        self.assertEqual(log.phase, 4)

    def test_slow_sign_in_needs_both_fresh_completion_and_window_response(self):
        def progress(prefix):
            if self.now == 0 and not self.popen.called:
                return EMPTY
            if self.now == 15:
                self.first.write_bytes(b'PERF: ***authenticateStartup START.\n')
            if self.now == 126:
                self.second.write_bytes(DONE)
            return FUSION
        self.sample.side_effect = progress
        self.response.side_effect = ['timeout', 'responsive']
        self.assertEqual(self.monitor.launch(['--ui-scale', '2']), 'ready')
        self.assertGreaterEqual(self.now, 131)
        self.assertEqual(self.response.call_count, 2)
        self.popen.assert_called_once()
        self.assertEqual(self.popen.call_args.args[0], [
            'flock', '--shared', '--close', str(self.monitor.gate),
            'capsule-runtime', 'launch', '--ui-scale', '2'])
        self.events.assert_any_call('authenticating')

    def test_rapid_second_click_after_dispatch_and_other_active_work(self):
        self.sample.return_value = FUSION
        self.assertEqual(self.monitor.launch([]), 'already-running')
        for sample in (Sample(SERVER, (), True),
                       Sample(SERVER, (), False, helpers=frozenset({((37, 10), 'launcher')}))):
            self.sample.return_value = sample
            self.assertEqual(self.monitor.launch([]), 'busy')
        self.sample.return_value = EMPTY
        with self.monitor.gate.open('a') as other:
            fcntl.flock(other, fcntl.LOCK_SH)
            self.assertEqual(self.monitor.launch([]), 'busy')
        self.popen.assert_not_called()

    def test_launch_waits_for_previous_cleanup_and_refuses_stale_server_on_retry(self):
        self.monitor.cleanup.touch()
        (self.root / 'wine-cleanup.status').write_text('waiting-for-idle\n')
        self.sample.side_effect = [IDLE, IDLE, EMPTY]
        self.monitor.dispatch([])
        self.assertEqual(self.now, 2)
        self.monitor.cleanup.unlink()
        self.sample.side_effect = None
        self.sample.return_value = IDLE
        self.assertEqual(self.monitor.dispatch([], st.Milestones(self.root)), 'busy')
        self.popen.assert_called_once()

    def test_one_retry_only_after_old_wine_and_any_helpers_are_gone(self):
        self.sample.side_effect = [EMPTY, FUSION, IDLE, IDLE, EMPTY, IDLE, EMPTY, EMPTY,
                                   EMPTY, FUSION, EMPTY]
        self.assertEqual(self.monitor.launch(['--webview-wine']), 'early-exit')
        self.assertGreaterEqual(self.now, 7)
        self.assertEqual(self.popen.call_count, 2)
        self.assertEqual(self.popen.call_args_list[0], self.popen.call_args_list[1])
        self.events.assert_any_call('retrying')

    def test_early_exit_then_recovery(self):
        def recovery(prefix):
            if self.popen.call_count == 2:
                self.second.write_bytes(DONE)
                return FUSION
            return FUSION if self.popen.called and not self.now else EMPTY
        self.sample.side_effect = recovery
        self.assertEqual(self.monitor.launch([]), 'ready')
        self.assertEqual(self.popen.call_count, 2)

    def test_late_close_record_during_cleanup_cancels_pending_retry(self):
        def progress(prefix):
            if self.now == 2:
                self.second.write_bytes(b'QTWorkspaceWindow::closeEvent: deferring exit to idle\n')
            return FUSION if self.popen.called and self.now == 0 else EMPTY
        self.sample.side_effect = progress
        self.assertEqual(self.monitor.launch([]), 'closed')
        self.popen.assert_called_once()

    def test_user_close_or_exit_after_startup_never_restarts(self):
        for line, expected in [(b'QTWorkspaceWindow::closeEvent: deferring exit to idle\n', 'closed'),
                               (b'PERF: startupTimer 27.01 END.\n', 'exited')]:
            def after_start(prefix):
                if not self.popen.called:
                    return EMPTY
                if self.now == 0:
                    return FUSION
                self.second.write_bytes(line)
                return EMPTY
            self.now = 0
            self.second.unlink(missing_ok=True)
            self.popen.reset_mock()
            self.sample.side_effect = after_start
            self.assertEqual(self.monitor.launch([]), expected)
            self.popen.assert_called_once()

    def test_launcher_failures_overrides_and_changed_sessions_are_not_replayed(self):
        self.popen.return_value.poll.return_value = 1
        self.assertEqual(self.monitor.launch([]), 'launch-failed')
        self.popen.return_value.poll.return_value = 0
        self.sample.side_effect = [EMPTY, FUSION, EMPTY]
        self.assertEqual(self.monitor.launch(['--launcher', 'chosen.exe']), 'early-exit')
        changed = Sample(SERVER, ((23, 105),), False)
        self.sample.side_effect = [EMPTY, FUSION, changed]
        self.assertEqual(self.monitor.launch([]), 'session-changed')
        self.assertEqual(self.popen.call_count, 3)

    def test_no_progress_requires_multiple_native_timeouts_and_never_stops_wine(self):
        self.sample.side_effect = lambda prefix: FUSION if self.popen.called else EMPTY
        self.response.side_effect = ['timeout', 'unknown', 'timeout', 'timeout']
        self.assertEqual(self.monitor.launch([]), 'stalled 23 104 88')
        self.assertGreaterEqual(self.now, st.NO_PROGRESS + 15)
        self.popen.assert_called_once()
        self.popen.return_value.kill.assert_not_called()

    def test_responsive_without_milestone_and_invisible_window_never_force_restart(self):
        self.sample.side_effect = lambda prefix: FUSION if self.popen.called else EMPTY
        self.assertEqual(self.monitor.launch([]), 'responsive-unconfirmed')
        self.popen.reset_mock()
        self.window.return_value = None
        self.assertEqual(self.monitor.launch([]), 'unconfirmed')
        self.popen.assert_called_once()

    def test_a_new_window_cannot_inherit_a_previous_timeout(self):
        self.sample.side_effect = lambda prefix: FUSION if self.popen.called else EMPTY
        self.window.side_effect = lambda display, pid: 88 if self.now <= st.NO_PROGRESS else 99
        self.response.side_effect = ['timeout', 'timeout', 'responsive']
        self.assertEqual(self.monitor.launch([]), 'responsive-unconfirmed')
        self.assertEqual([c.args[3] for c in self.response.call_args_list], [88, 99, 99])

    def test_recheck_rejects_replaced_windows_without_running_wine(self):
        with patch.object(subprocess, 'run') as run:
            self.assertEqual(native_response(self.root, self.sample, (23, 104), 88,
                                             self.monitor.gate), 'unknown')
            run.assert_not_called()
