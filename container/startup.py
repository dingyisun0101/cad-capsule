#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Supervise one Fusion launch in the private prefix. Never stop Wine or an app."""
import fcntl
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys
import time


# A sign-in can take minutes. Deadlines stop observation, never the application.
IDLE_WAIT = 35
NO_PROGRESS = 120
MAX_WATCH = 300
FINISHING = 3
INITIALIZED = 4
PHASES = ('starting', 'authenticating', 'initializing', 'finishing', 'initialized')
MARKERS = (
    rb'\*\*\*authenticateStartup START\.',
    rb'\*\*\*authenticateStartup [\d.]+ END\.',
    rb'startupTimer [\d.]+ END\.',
    rb'StartupCompleteTask [\d.]+ END\.',
)
PROC = Path('/proc')
# Start only the known server protocol. Never forward arguments from the file.
SSO_PROCESS = 'Autodesk.IDSDK.DefaultProcess-v2'
SSO_SERVER = 'Autodesk.IDSDK.DefaultServer-v2'


class Milestones:
    """Read only additions since dispatch, including Fusion's switch of log folder."""

    def __init__(self, prefix):
        self.users = prefix / 'drive_c/users'
        self.offsets = {}
        self.phase = 0
        self.closed = False
        self.update(baseline=True)

    def update(self, baseline=False):
        for location in ('Neutron Platform', 'Autodesk Fusion 360/*'):
            pattern = f'*/AppData/Local/Autodesk/{location}/logs/AppLogFile*.log'
            for path in self.users.glob(pattern):
                try:
                    if path.is_symlink() or not path.is_file():
                        continue
                    info = path.stat()
                    key = info.st_dev, info.st_ino
                    offset = self.offsets.get(key, 0)
                    if info.st_size < offset:
                        offset = 0
                    if baseline or offset == info.st_size:
                        self.offsets[key] = info.st_size
                        continue
                    with path.open('rb') as stream:
                        # Overlap split markers, but never read pre-launch bytes.
                        stream.seek(offset)
                        block = stream.read(1024 * 1024)
                        self.offsets[key] = max(offset, stream.tell() - 96)
                        if stream.tell() == info.st_size and block.endswith(b'\n'):
                            self.offsets[key] = stream.tell()
                except OSError:
                    continue
                for stage, marker in enumerate(MARKERS, 1):
                    if re.search(rb'PERF:\s*' + marker, block):
                        self.phase = max(self.phase, stage)
                if b'QTWorkspaceWindow::closeEvent' in block or b'beginShutdown' in block:
                    self.closed = True


# A read-only Win32 message tests the actual window thread independently of
# GNOME's ping policy. Disabled windows often have a modal dialog open.
NATIVE_PROBE = """
import ctypes as c, sys
from ctypes import wintypes as w
u = c.WinDLL('user32', use_last_error=True)
callback = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
u.EnumWindows.argtypes = [callback, w.LPARAM]
u.GetPropW.argtypes = [w.HWND, w.LPCWSTR]
u.GetPropW.restype = w.HANDLE
u.IsWindowVisible.argtypes = u.IsWindowEnabled.argtypes = [w.HWND]
u.SendMessageTimeoutW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM, w.UINT,
                                  w.UINT, c.POINTER(c.c_size_t)]
u.SendMessageTimeoutW.restype = w.LPARAM

@callback
def check(hwnd, unused):
    if u.GetPropW(hwnd, '__wine_x11_whole_window') != int(sys.argv[1]):
        return True
    if not u.IsWindowVisible(hwnd) or not u.IsWindowEnabled(hwnd):
        return False
    result = c.c_size_t()
    c.set_last_error(0)
    if u.SendMessageTimeoutW(hwnd, 0, 0, 0, 0x22, 2000, c.byref(result)):
        print('responsive')
    elif c.get_last_error() == 1460:
        print('timeout')
    return False

u.EnumWindows(check, 0)
"""


def main_window(display, pid):
    """Select only Fusion's managed main window. Never export its document title."""
    from Xlib import error
    root = display.screen().root
    clients = root.get_full_property(display.intern_atom('_NET_CLIENT_LIST'), 0)
    for xid in clients.value if clients else ():
        window = display.create_resource_object('window', int(xid))
        try:
            if window.get_wm_class() != ('fusion360.exe', 'fusion360.exe'):
                continue
            owner = window.get_full_property(display.intern_atom('_NET_WM_PID'), 0)
            if not owner or list(owner.value) != [pid] or window.get_wm_transient_for():
                continue
            if 'Autodesk Fusion' in (window.get_wm_name() or ''):
                return int(xid)
        except (error.XError, UnicodeError):
            continue
    return None


def deployment_for(prefix, identity):
    """Use the running Fusion build, even if another version is installed."""
    raw = (PROC / str(identity[0]) / 'cmdline').read_bytes().split(b'\0', 1)[0]
    app = raw.decode().replace('\\', '/')
    if not re.fullmatch(r'c:/users/[^/]+/appdata/local/autodesk/webdeploy/production/[^/]+/fusion360\.exe',
                        app.casefold()) or '..' in app.split('/'):
        raise ValueError('Unknown Fusion deployment')
    path = prefix.resolve() / 'drive_c' / app[3:]
    if not path.is_file() or path.resolve() != path:
        raise ValueError('Unexpected Fusion path')
    return path.parent


def response(prefix, sample, identity, xid, gate):
    """Do not start a diagnostic Wine client after shutdown or across a relaunch."""
    try:
        with gate.open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
            if sample(prefix).applications != (identity,):
                return 'unknown'
            deployment = deployment_for(prefix, identity)
            python = (deployment / 'Python/python.exe').resolve(strict=True)
            if not python.is_relative_to(prefix.resolve()):
                return 'unknown'
            result = subprocess.run(['wine', str(python), '-I', '-S', '-', str(xid)],
                                    input=NATIVE_PROBE.encode(), capture_output=True, timeout=9)
            if not result.returncode and sample(prefix).applications == (identity,):
                for value in ('responsive', 'timeout'):
                    if result.stdout.strip() == value.encode():
                        return value
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    return 'unknown'


def announce(state):
    """Only fixed state names go to the host. Never forward log lines or arguments."""
    print(state, flush=True)


class Startup:
    """Observe the same process through startup and defer any teardown to cleanup."""

    def __init__(self, prefix, runtime, sample, display):
        self.prefix = prefix
        self.runtime = runtime
        self.gate = runtime / 'wine-activity.lock'
        self.cleanup = Path.home() / '.local/state/cad-capsule/wine-cleanup'
        self.sample = sample
        self.display = display

    def dispatch(self, arguments, previous=None):
        """Wait for existing cleanup outside its lock, then verify again under it."""
        retry = previous is not None
        deadline = time.monotonic() + IDLE_WAIT
        quiet_since = None
        waiting = False
        while True:
            now = time.monotonic()
            with self.gate.open('a') as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    if self.sample(self.prefix).applications:
                        return 'already-running'
                    quiet_since = None
                else:
                    current = self.sample(self.prefix)
                    if current.applications:
                        return 'already-running'
                    state = self.runtime / 'wine-cleanup.status'
                    draining = (current.server and self.cleanup.is_file() and state.is_file()
                                and state.read_text().strip() != 'waiting-for-fusion')
                    if (current.busy or current.helpers or draining or
                            (retry and (current.server or current.background))):
                        quiet_since = None
                    elif retry and quiet_since is None:
                        quiet_since = now
                    elif not retry or now - quiet_since >= 2:
                        if retry:
                            # A normal close may have flushed its last log entry
                            # after the process disappeared from the first scan.
                            previous.update()
                            if previous.closed or previous.phase >= FINISHING:
                                return 'closed' if previous.closed else 'exited'
                        log = Milestones(self.prefix)
                        announce('retrying' if retry else 'starting')
                        # The child takes the shared activity lock after we release
                        # this short exclusive check. Callbacks remain independent.
                        child = subprocess.Popen(
                            ['flock', '--shared', '--close', str(self.gate),
                             'capsule-runtime', 'launch', *arguments],
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
                        return child, log
            if now >= deadline:
                return 'busy'
            if not waiting:
                announce('waiting-for-cleanup')
                waiting = True
            time.sleep(1)

    def start_identity(self, current, log):
        """Give the installed SSO server time to initialize before Fusion requests it."""
        if current.identity_running or not current.server or log.phase or log.closed:
            return None
        try:
            app, = current.applications
            deployment = deployment_for(self.prefix, app)
            helper = deployment / 'Autodesk Identity Manager/AdskIdentityManager.exe'
            config = helper.with_suffix('.config')
            if any(not p.is_file() or p.resolve() != p for p in (helper, config)):
                return None
            sso = json.loads(config.read_text(encoding='utf-8-sig'))['ssoServer']
            if sso['processName'] != SSO_PROCESS or sso['serverName'] != SSO_SERVER:
                return None
            program = 'C:\\' + str(helper.relative_to(self.prefix.resolve() / 'drive_c')).replace('/', '\\')
            with self.gate.open('a') as lock:
                fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
                log.update()
                latest = self.sample(self.prefix)
                if (log.phase or log.closed or latest.server != current.server or latest.applications != (app,)
                        or latest.identity_running):
                    return None
                return subprocess.Popen(
                    ['wine', program, '--process_name', SSO_PROCESS, '--server_name', SSO_SERVER],
                    cwd=helper.parent, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL)
        except (OSError, ValueError, KeyError, TypeError):
            # Unknown builds and unavailable helpers use Fusion's own startup.
            return None

    def watch(self, child, log, *, early_identity=False):
        """Only an observed early exit can qualify for another attempt."""
        start = progress = time.monotonic()
        identity = None
        manager = None
        phase = 0
        shown = False
        last_window = None
        next_check = 0
        timeouts = 0
        while True:
            now = time.monotonic()
            current = self.sample(self.prefix)
            if len(current.applications) > 1:
                # A short-lived child can briefly share Fusion's command line.
                # Continue only if the original is again alone on the same server.
                if identity not in current.applications or not current.server:
                    return 'session-changed'
                time.sleep(0.3)
                latest = self.sample(self.prefix)
                if latest.server != current.server or latest.applications != (identity,):
                    return 'session-changed'
                current = latest
            if manager is not None and manager.poll() is not None:
                manager = None
            log.update()
            status = child.poll()
            if log.closed:
                return 'closed'
            if log.phase > phase:
                phase, progress, timeouts = log.phase, now, 0
                announce(PHASES[phase])
            if current.applications:
                active, = current.applications
                if identity is None:
                    identity, progress = active, now
                    announce('process-started')
                    # Wine initialization can take time. Anchor this single
                    # attempt to the app's appearance, not launcher dispatch.
                    if early_identity:
                        manager = self.start_identity(current, log)
                        if manager is not None:
                            announce('identity-dispatched')
                elif identity != active:
                    return 'session-changed'
                xid = main_window(self.display, active[0])
                if last_window != xid:
                    last_window, timeouts, next_check = xid, 0, 0
                if xid and not shown:
                    shown, progress = True, now
                    announce('window-created')
                if xid and now >= next_check and (phase == INITIALIZED or now - progress >= NO_PROGRESS):
                    result = response(self.prefix, self.sample, identity, xid, self.gate)
                    next_check = time.monotonic() + (15 if result == 'unknown' else 5)
                    if result == 'responsive':
                        return 'ready' if phase == INITIALIZED else 'responsive-unconfirmed'
                    timeouts = timeouts + 1 if result == 'timeout' else 0
                    if now - progress >= NO_PROGRESS and timeouts >= 2:
                        # A subsequent check must match both the PID and start ticks.
                        return f'stalled {identity[0]} {identity[1]} {xid}'
            elif identity:
                if phase >= FINISHING or status is None:
                    return 'exited'
                return 'early-exit'
            elif status or now - start >= NO_PROGRESS:
                return 'launch-failed'
            if now - start >= MAX_WATCH:
                return 'unconfirmed'
            time.sleep(1)

    def launch(self, arguments):
        previous = None
        early_identity = '--webview-wine' in arguments and '--launcher' not in arguments
        for attempt in range(2):
            pending = self.dispatch(arguments, previous)
            if isinstance(pending, str):
                return pending
            child, previous = pending
            outcome = self.watch(child, previous, early_identity=early_identity)
            if outcome != 'early-exit' or attempt or '--launcher' in arguments:
                return outcome
            announce('waiting-to-retry')


def main():
    # Both helper inputs are staged and checked byte-for-byte by the host.
    sys.path.insert(0, '/usr/local/lib/cad-capsule')
    from window_health import open_display
    sample = runpy.run_path(sys.argv[1])['sample']
    prefix = Path(os.environ['WINEPREFIX'])
    runtime = Path(os.environ['XDG_RUNTIME_DIR'])
    display = open_display()
    try:
        monitor = Startup(prefix, runtime, sample, display)
        if sys.argv[2] == 'recheck':
            identity = int(sys.argv[3]), int(sys.argv[4])
            xid = main_window(display, identity[0])
            if xid == int(sys.argv[5]) and response(prefix, sample, identity, xid, monitor.gate) == 'timeout':
                announce('still-stalled')
        elif sys.argv[2] == 'launch':
            announce(monitor.launch(sys.argv[3:]))
    finally:
        display.close()


if __name__ == '__main__':
    main()
