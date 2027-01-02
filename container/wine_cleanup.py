#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""End an idle private Wine server after its last Fusion process exits."""
from dataclasses import dataclass
import fcntl
import os
from pathlib import Path
import re
import subprocess
import sys
import time


GRACE = 10
SYSTEM = {'services.exe', 'winedevice.exe', 'plugplay.exe', 'svchost.exe',
          'rpcss.exe', 'lsass.exe', 'conhost.exe'}
LOADERS = {'wine', 'wine64', 'wine-preloader', 'wine64-preloader'}
SERVERS = {'wineserver', 'wineserver64'}
DEPLOYMENT = re.compile(r'c:/users/[^/]+/appdata/local/autodesk/webdeploy/production/[^/]+/(.+)')
IDENTITY = 'autodesk identity manager/adskidentitymanager.exe'
WEBVIEW = re.compile(r'c:/program files \(x86\)/microsoft/edgewebview/application/'
                     r'\d+(?:\.\d+){3}/msedgewebview2\.exe')
WEB_PROFILES = {
    'fusion360.exe': re.compile(r'adpwebview/fusion360/\d+/cache_\d+/ebwebview'),
    'adskidentitymanager.exe': re.compile(r'autodesk/identity services/webview2/ebwebview'),
}


def embedded_webview(options):
    """Exclude standalone Edge, updater jobs and WebViews belonging to other apps."""
    arguments = [s.replace('\\', '/').casefold() for s in options]
    profiles = [s for s in arguments if s.startswith('--user-data-dir=')]
    if len(profiles) != 1:
        return False
    local = re.fullmatch(r'--user-data-dir=c:/users/[^/]+/appdata/local/(.+)', profiles[0])
    if not local:
        return False
    owners = [s.split('=', 1)[1] for s in arguments if s.startswith('--webview-exe-name=')]
    # The crashpad process has the same private profile but no owner switch.
    for owner, profile in WEB_PROFILES.items():
        if profile.fullmatch(local[1]):
            return owners == [owner] or (not owners and '--type=crashpad-handler' in arguments)
    return False


def role(command):
    """Recognize only the deployed app and specific background service commands."""
    program, *options = command
    path = program.replace('\\', '/').casefold()
    deployment = DEPLOYMENT.fullmatch(path)
    if deployment:
        if deployment[1] == 'fusion360.exe':
            return 'fusion'
        if deployment[1] == 'adpclientservice.exe' and options[:1] == ['-f']:
            return 'service'
        # These are only candidates. They must have coexisted with Fusion on
        # this server before exit. A callback or a fresh launch must block.
        if deployment[1] == 'fusionlauncher.exe' and not options:
            return 'launcher'
        if deployment[1] == 'qtwebengineprocess.exe' and '--type=renderer' in options:
            return 'helper'
        if (deployment[1] == IDENTITY and len(options) == 4
                and options[::2] == ['--process_name', '--server_name']):
            return 'helper'
        if deployment[1] == 'adexmtsv.exe' and len(options) == 3 and options[1] == '-p':
            return 'helper'
        if (deployment[1] == 'nodejs/node.exe' and len(options) == 7
                and options[0] == '--use-system-ca' and options[2::2] == ['-s', '-p', '-u']
                and options[1].replace('\\', '/').casefold() ==
                path[:deployment.start(1)] + 'fremontjslib/lib.fremont.nodejs.js'):
            return 'helper'
    if WEBVIEW.fullmatch(path) and embedded_webview(options):
        return 'helper'
    folder, _, name = path.rpartition('/')
    if folder in ('c:/windows/system32', 'c:/windows/syswow64'):
        if name in SYSTEM or (name == 'explorer.exe' and options == ['/desktop']):
            return 'service'
    if (folder in ('c:/program files (x86)/microsoft/edgeupdate', 'c:/program files/microsoft/edgeupdate')
            and name == 'microsoftedgeupdate.exe' and options == ['/c']):
        return 'edge-core'
    # This includes other applications, installers and updaters.
    return 'busy'


@dataclass(frozen=True)
class Sample:
    server: tuple | None
    applications: tuple  # (PID, start ticks) for each deployed Fusion process
    busy: bool
    background: tuple = ()
    helpers: frozenset = frozenset()
    identity_running: bool = False


def sample(prefix, proc=Path('/proc')):
    """Identify this server generation and its Wine clients without logging arguments."""
    servers, background = [], []
    applications, helpers = [], []
    busy = identity_running = False
    expected = os.fsencode('WINEPREFIX=' + str(prefix))
    for process in proc.iterdir():
        if not process.name.isdigit():
            continue
        try:
            exe = (process / 'exe').readlink().name
            if exe not in LOADERS and exe not in SERVERS:
                continue
            environment = (process / 'environ').read_bytes().split(b'\0')
            if expected not in environment:
                # A Wine client with an ambiguous prefix is never safe to dismiss.
                if not any(item.startswith(b'WINEPREFIX=') for item in environment):
                    busy = True
                continue
            # The comm field may include spaces and parentheses and Fusion
            # changes it while working. Use the executable argument instead.
            fields = (process / 'stat').read_bytes().rsplit(b')', 1)[1].split()
            identity = int(process.name), int(fields[19])  # PID and start time
            if exe in SERVERS:
                servers.append(identity)
                continue
            command = (process / 'cmdline').read_bytes().rstrip(b'\0').decode().split('\0')
            # A callback also precludes starting another manager. It still
            # counts as busy for cleanup unless role() recognizes the server.
            if command[0].replace('\\', '/').rsplit('/', 1)[-1].casefold() == 'adskidentitymanager.exe':
                identity_running = True
            kind = role(command)
            if kind == 'fusion':
                applications.append(identity)
            elif kind in ('launcher', 'helper'):
                helpers.append((identity, kind))
            elif kind == 'busy':
                busy = True
            else:
                # Edge's resident /c process can survive indefinitely. Require
                # its CPU ticks to be stable too. Other update modes block.
                ticks = int(fields[11]) + int(fields[12]) if kind == 'edge-core' else 0
                background.append((identity, ticks))
        except (FileNotFoundError, ProcessLookupError):
            continue  # A process exited while we inspected it.
        except (OSError, IndexError, ValueError):
            busy = True
    # A second launcher started while the old design is still open may be
    # preparing a new session. Never adopt it as part of the old one.
    if applications:
        earliest = min(start for _, start in applications)
        helpers = [(identity, kind) for identity, kind in helpers
                   if kind != 'launcher' or identity[1] <= earliest]
    return Sample(servers[0] if len(servers) == 1 else None, tuple(sorted(applications)),
                  busy or len(servers) > 1, tuple(sorted(background)), frozenset(helpers),
                  identity_running)


class Cycle:
    """Arm only after seeing Fusion, never just because a launcher returned."""
    def __init__(self):
        self.armed = None
        self.helpers = frozenset()
        self.quiet = None
        self.state = 'waiting-for-fusion'

    def observe(self, current, now):
        """Return true only after a continuous quiet interval on the same server."""
        if current.server != self.armed:
            self.armed = self.quiet = None
        if current.applications and current.server:
            self.armed = current.server
            self.helpers = current.helpers
            self.quiet = None
            self.state = 'fusion-running'
        elif self.armed is None:
            if self.state not in ('cleaned', 'cleanup-failed'):
                self.state = 'waiting-for-fusion'
        elif current.busy or not current.helpers.issubset(self.helpers):
            self.quiet = None
            self.state = 'waiting-for-other-clients'
        else:
            idle = current.background, current.helpers
            if self.quiet is None or self.quiet[0] != idle:
                self.quiet = idle, now
            self.state = 'waiting-for-idle'
            return now - self.quiet[1] >= GRACE
        return False

    def finish(self, success):
        self.armed = self.quiet = None
        self.state = 'cleaned' if success else 'cleanup-failed'


def end_server(prefix):
    """Target the same private prefix as the application and wait for shutdown."""
    for flag in ('-k', '-w'):
        try:
            result = subprocess.run(['wineserver', flag], env={**os.environ, 'WINEPREFIX': str(prefix)},
                                    timeout=10, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired):
            return False
        if result.returncode:
            return False
    return True


def cleanup(cycle, marker, gate, prefix):
    """Exclude new capsule operations and verify the process list one last time."""
    try:
        fcntl.flock(gate, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        cycle.quiet = None
        cycle.state = 'waiting-for-command'
        return
    try:
        if marker.is_file() and cycle.observe(sample(prefix), time.monotonic()):
            cycle.finish(end_server(prefix))
    finally:
        fcntl.flock(gate, fcntl.LOCK_UN)


def watch(prefix, runtime, marker):
    """Keep one monitor inside the container across successive Fusion launches."""
    with (runtime / 'wine-cleanup.lock').open('a') as lock, (runtime / 'wine-activity.lock').open('a') as gate:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        cycle = Cycle()
        previous = None
        while marker.is_file():
            if cycle.observe(sample(prefix), time.monotonic()):
                cleanup(cycle, marker, gate, prefix)
            if previous != cycle.state:
                (runtime / 'wine-cleanup.status').write_text(cycle.state + '\n')
                previous = cycle.state
            time.sleep(1)


def main(mode):
    home = Path.home()
    prefix = Path(os.environ['WINEPREFIX'])
    runtime = Path(os.environ['XDG_RUNTIME_DIR'])
    if (home != Path('/home/capsule') or prefix != home / '.local/share/cad-capsule/wineprefix'
            or runtime != Path('/run/user/1000') or not (runtime / 'ready').is_file()):
        raise SystemExit('Wine cleanup requires a running Cad Capsule session.')
    marker = home / '.local/state/cad-capsule/wine-cleanup'
    if mode == 'enable':
        marker.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        marker.touch(mode=0o600)
    elif mode == 'disable':
        marker.unlink(missing_ok=True)
        # Wait for a pending operation or the sleeping watcher to finish.
        with (runtime / 'wine-cleanup.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
    elif mode == 'watch':
        watch(prefix, runtime, marker)
    elif mode == 'status':
        if not marker.is_file():
            print('Wine cleanup disabled.')
            return
        with (runtime / 'wine-cleanup.lock').open('a') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                path = runtime / 'wine-cleanup.status'
                print('Wine cleanup enabled.', path.read_text().strip() if path.is_file() else 'starting')
            else:
                print('Wine cleanup enabled. Watcher inactive until the next launch.')
    else:
        raise SystemExit('Unknown cleanup operation.')


if __name__ == '__main__':
    main(sys.argv[1])
