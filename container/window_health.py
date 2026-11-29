#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Optional, prefix-scoped X11 health-warning policy for Fusion windows."""
import fcntl
import os
from pathlib import Path
import signal
import time


POLICY = 'suppress-fusion-ping'


def owned_process(pid, prefix, proc=Path('/proc')):
    try:
        args = (proc / str(pid) / 'cmdline').read_bytes().split(b'\0')
        name = args[0].decode().replace('\\', '/').rsplit('/', 1)[-1].casefold()
        environment = (proc / str(pid) / 'environ').read_bytes().split(b'\0')
        return name == 'fusion360.exe' and os.fsencode('WINEPREFIX=' + str(prefix)) in environment
    except (OSError, UnicodeError):
        return False


def update_window(window, ping, pid_atom, enabled, saved, owns):
    """Keep all close/focus protocols; only opt the owned process out of ping."""
    classes = window.get_wm_class() or ()
    if not classes or any(name.casefold() != 'fusion360.exe' for name in classes):
        return
    pid_property = window.get_full_property(pid_atom, 0)
    if not pid_property or len(pid_property.value) != 1:
        return
    pid = int(pid_property.value[0])
    if not owns(pid):
        return
    protocols = list(window.get_wm_protocols() or ())
    key = (window.id, pid)
    if enabled and ping in protocols:
        saved[key] = protocols.index(ping)
        window.set_wm_protocols([value for value in protocols if value != ping])
    elif not enabled and key in saved:
        index = saved.pop(key)
        if ping not in protocols:
            protocols.insert(min(index, len(protocols)), ping)
            window.set_wm_protocols(protocols)


def wildcard_auth(entries, dispno, types):
    # Xauthority FamilyWild is valid for any transport/address, but still has
    # to match the display number and authentication mechanism.
    number = str(dispno).encode()
    for kind in types:
        for family, _address, display_number, name, data in entries:
            if family == 65535 and display_number in (b'', number) and name == kind:
                return name, data
    return None


def open_display():
    from Xlib import display, error, xauth
    original = xauth.Xauthority.get_best_auth

    def matching_auth(authority, family, address, dispno, types=(b'MIT-MAGIC-COOKIE-1',)):
        try:
            return original(authority, family, address, dispno, types)
        except error.XNoAuthError:
            match = wildcard_auth(authority.entries, dispno, types)
            if match is None:
                raise
            return match

    # Python Xlib 0.33 omits FamilyWild matching. Wine already accepts this
    # container's private cookie; adapt only this single-threaded connection.
    xauth.Xauthority.get_best_auth = matching_auth
    try:
        return display.Display()
    finally:
        xauth.Xauthority.get_best_auth = original


def main():
    if not os.environ.get('DISPLAY'):
        return
    from Xlib import error
    state = Path(os.environ['HOME']) / '.local/state/cad-capsule'
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (state / 'window-health.lock').open('w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        connection = open_display()
        root = connection.screen().root
        clients = connection.intern_atom('_NET_CLIENT_LIST')
        pid_atom = connection.intern_atom('_NET_WM_PID')
        ping = connection.intern_atom('_NET_WM_PING')
        saved = {}
        running = True

        def stop(_signum, _frame):
            nonlocal running
            running = False

        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
        prefix = Path(os.environ['WINEPREFIX'])

        def owns(pid):
            return owned_process(pid, prefix)
        try:
            while running:
                enabled = (state / POLICY).is_file()
                if enabled or saved:
                    listing = root.get_full_property(clients, 0)
                    current = set()
                    for wid in listing.value if listing else ():
                        try:
                            window = connection.create_resource_object('window', int(wid))
                            update_window(window, ping, pid_atom, enabled, saved, owns)
                            current.add(int(wid))
                        except error.XError:
                            continue  # A window may disappear during enumeration.
                    saved = {key: index for key, index in saved.items() if key[0] in current}
                    connection.sync()
                time.sleep(0.5)
        finally:
            for wid, _pid in list(saved):
                try:
                    window = connection.create_resource_object('window', wid)
                    update_window(window, ping, pid_atom, False, saved, owns)
                except error.XError:
                    pass
            connection.sync()
            connection.close()


if __name__ == '__main__':
    main()
