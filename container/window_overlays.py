#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Optional XWayland fixes for Fusion tool windows and its native message tray."""
import fcntl
import os
from pathlib import Path
import re
import signal
import sys
import time


# Fusion's 30% black veil is a separate top-level Qt tool window. Wine
# replicates its 8-bit alpha across the four bytes of the X11 opacity.
VEIL = 0x4C4C4C4C
POLICY = 'fusion-window-overlays'
TRAY = re.compile(r'Msg:QTView:\([0-9]+\)MessageTray')


def classify(title, opacity, rect, parent):
    """Only called for verified, unmanaged dialog children of Fusion."""
    x, y, w, h = rect
    px, py, pw, ph = parent
    if pw < 300 or ph < 200:
        return None
    # Wine can include the title bar and resize borders in the veil.
    if (opacity == VEIL and title == 'Fusion360' and
            abs(x - px) <= 16 and abs(w - pw) <= 32 and
            abs(y - py) <= 128 and abs(y + h - py - ph) <= 16):
        return 'veil'
    # The Browser tree and its footer have their own XIDs and input
    # regions. Other tool strips may have a localized title.
    if (opacity is None and 16 < w <= pw and 16 < h <= ph and
            px <= x and py <= y and x + w <= px + pw and y + h <= py + ph and
            ((title == 'Fusion360' and w <= pw * .6) or h <= 100)):
        return 'panel'
    return None


def should_hide(kind, foreground, modal):
    return (kind == 'veil' and modal) or (kind == 'panel' and not foreground)


def message_tray(title, depth, rect, parent):
    """Match the transparent native readout in the lower right of the client."""
    x, y, w, h = rect
    px, py, pw, ph = parent
    return (depth == 32 and 32 <= w <= pw and 12 <= h <= 300 and
            x >= px and y >= py and 0 <= px + pw - x - w <= 96 and
            0 <= py + ph - y - h <= min(ph // 3, 450) and
            TRAY.fullmatch(title or '') is not None)


def rectangles(window, kind):
    return [(r.x, r.y, r.width, r.height)
            for r in window.shape_get_rectangles(kind).rectangles]


def scalar(window, atom):
    prop = window.get_full_property(atom, 0)
    if prop is not None and prop.format == 32 and len(prop.value) == 1:
        return int(prop.value[0])
    return None


class Overlays:
    """Track reversible changes by window ID, verified process and parent.

    The opacity map tracks hidden panels and backdrops. The outline map
    holds the latest native tray shape for restoring mouse and visual bounds.
    """

    def __init__(self, display, owns):
        from Xlib import X, Xatom, error
        from Xlib.ext import shape
        self.display = display
        self.root = display.screen().root
        self.owns = owns
        self.error = error.XError
        self.X, self.shape, self.cardinal = X, shape, Xatom.CARDINAL
        self.atom = {key: display.intern_atom('_NET_' + key) for key in (
            'ACTIVE_WINDOW', 'CLIENT_LIST', 'WM_PID', 'WM_WINDOW_OPACITY',
            'WM_WINDOW_TYPE', 'WM_WINDOW_TYPE_DIALOG', 'WM_WINDOW_TYPE_NORMAL')}
        self.saved = {}
        self.outlines = {}
        self.last_focus = {}

    def rect(self, window):
        origin = self.root.translate_coords(window, 0, 0)
        size = window.get_geometry()
        return origin.x, origin.y, size.width, size.height

    def pid(self, window):
        classes = window.get_wm_class() or ()
        if tuple(name.casefold() for name in classes) != ('fusion360.exe', 'fusion360.exe'):
            return None
        return scalar(window, self.atom['WM_PID'])

    def managed(self):
        listing = self.root.get_full_property(self.atom['CLIENT_LIST'], 0)
        clients = {}
        for wid in listing.value if listing else ():
            try:
                w = self.display.create_resource_object('window', int(wid))
                pid = self.pid(w)
                if pid and self.owns(pid) and w.get_attributes().map_state == self.X.IsViewable:
                    clients[w.id] = pid, w
            except self.error:
                continue
        return clients

    def apply(self, window, key, opacity, size):
        """Leave custom bounding shapes intact. Only replace full input regions."""
        shape = self.shape
        regions = rectangles(window, shape.SK.Input)
        if regions:
            if regions != [(0, 0, *size)]:
                return
            self.saved[key] = opacity
            window.shape_rectangles(shape.SO.Set, shape.SK.Input, self.X.Unsorted, 0, 0, [])
        if key in self.saved and scalar(window, self.atom['WM_WINDOW_OPACITY']) != 0:
            window.change_property(self.atom['WM_WINDOW_OPACITY'], self.cardinal, 32, [0])

    def original(self, key):
        """Recheck ownership before restoring a potentially reused window ID."""
        wid, pid, parent = key
        w = self.display.create_resource_object('window', wid)
        owner = w.get_wm_transient_for()
        if self.pid(w) == pid and self.owns(pid) and owner and owner.id == parent:
            return w
        return None

    def restore(self, key):
        opacity = self.saved.pop(key)
        try:
            w = self.original(key)
            if w is None:
                return
            if not w.shape_get_rectangles(self.shape.SK.Input).rectangles:
                w.shape_mask(self.shape.SO.Set, self.shape.SK.Input, 0, 0, self.X.NONE)
            atom = self.atom['WM_WINDOW_OPACITY']
            if scalar(w, atom) == 0:
                if opacity is None:
                    w.delete_property(atom)
                else:
                    w.change_property(atom, self.cardinal, 32, [opacity])
        except self.error:
            pass  # Closing a dialog normally destroys its veil.

    def smooth_tray(self, w, key, size):
        # The ARGB surface already has antialiased glyphs. Applying Wine's
        # binary bounding mask as well breaks up strokes on fractional scales.
        # Retain that mask for hit testing only. Wine supplies a fresh mask
        # when the selection changes, even if the window size stays the same.
        shape = self.shape
        if not w.shape_query_extents().bounding_shaped:
            return
        outline = rectangles(w, shape.SK.Bounding)
        inputs = rectangles(w, shape.SK.Input)
        if (not 30 < len(outline) <= 8192 or
                (inputs != [(0, 0, *size)] and inputs != self.outlines.get(key))):
            # Wine has supplied a new visual shape. Stop applying the old
            # hit region if the new shape or input is no longer eligible.
            if key in self.outlines:
                self.restore_tray(key)
            return
        self.outlines[key] = outline
        w.shape_rectangles(shape.SO.Set, shape.SK.Input, self.X.Unsorted, 0, 0, outline)
        w.shape_mask(shape.SO.Set, shape.SK.Bounding, 0, 0, self.X.NONE)

    def restore_tray(self, key):
        outline = self.outlines.pop(key)
        try:
            w = self.original(key)
            if w is None or not TRAY.fullmatch(w.get_wm_name() or ''):
                return
            shape = self.shape
            if not w.shape_query_extents().bounding_shaped:
                w.shape_rectangles(shape.SO.Set, shape.SK.Bounding, self.X.Unsorted, 0, 0, outline)
            if rectangles(w, shape.SK.Input) == outline:
                w.shape_mask(shape.SO.Set, shape.SK.Input, 0, 0, self.X.NONE)
        except self.error:
            pass

    def scan(self):
        """Reconcile the current selection, dialog and focus with saved state."""
        clients = self.managed()
        now = time.monotonic()
        active = scalar(self.root, self.atom['ACTIVE_WINDOW'])
        focus = self.display.get_input_focus().focus
        self.last_focus = {pid: self.last_focus.get(pid, 0) for pid, _ in clients.values()}
        for wid in (active, getattr(focus, 'id', None)):
            if wid in clients:
                self.last_focus[clients[wid][0]] = now
        normal = {}
        for wid, (pid, w) in clients.items():
            try:
                if scalar(w, self.atom['WM_WINDOW_TYPE']) == self.atom['WM_WINDOW_TYPE_NORMAL']:
                    normal[wid] = pid, self.rect(w)
            except self.error:
                continue
        keep = set()
        for wid, (pid, w) in clients.items():
            if wid in normal:
                continue
            try:
                owner = w.get_wm_transient_for()
                if (not owner or owner.id not in normal or normal[owner.id][0] != pid or
                        scalar(w, self.atom['WM_WINDOW_TYPE']) != self.atom['WM_WINDOW_TYPE_DIALOG']):
                    continue
                rect = self.rect(w)
                if message_tray(w.get_wm_name(), w.get_geometry().depth, rect, normal[owner.id][1]):
                    key = wid, pid, owner.id
                    keep.add(key)
                    self.smooth_tray(w, key, rect[2:])
            except self.error:
                continue
        for w in self.root.query_tree().children if normal else ():
            try:
                owner = w.get_wm_transient_for()
                if not owner or owner.id not in normal:
                    continue
                pid, parent = normal[owner.id]
                attrs = w.get_attributes()
                if (not attrs.override_redirect or attrs.map_state != self.X.IsViewable or
                        self.pid(w) != pid or
                        scalar(w, self.atom['WM_WINDOW_TYPE']) != self.atom['WM_WINDOW_TYPE_DIALOG']):
                    continue
                key = w.id, pid, owner.id
                opacity = scalar(w, self.atom['WM_WINDOW_OPACITY'])
                if opacity == 0 and key in self.saved:
                    opacity = self.saved[key]
                rect = self.rect(w)
                kind = classify(w.get_wm_name(), opacity, rect, parent)
                modal = any(other != owner.id and other_pid == pid and box[2] > 100 and box[3] > 80
                            for other, (other_pid, box) in normal.items())
                if should_hide(kind, now - self.last_focus[pid] < .15, modal):
                    keep.add(key)
                    self.apply(w, key, opacity, rect[2:])
            except self.error:
                continue
        self.release(keep)

    def release(self, keep=()):
        """Restore surviving windows no longer matched, or all on shutdown."""
        for key in list(self.saved):
            if key not in keep:
                self.restore(key)
        for key in list(self.outlines):
            if key not in keep:
                self.restore_tray(key)
        self.display.sync()


def main(mode):
    """Toggle the private policy or run its single watcher until disabled."""
    # The launcher's read-only staging mount also works on retained images
    # with window_health.py and python3-xlib installed.
    sys.path.insert(0, '/usr/local/lib/cad-capsule')
    from window_health import open_display, owned_process
    state = Path.home() / '.local/state/cad-capsule'
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    marker = state / POLICY
    lock_path = state / 'window-overlays.lock'
    if mode == 'disable':
        marker.unlink(missing_ok=True)
        # Wait for the watcher to release shapes before a rapid re-enable.
        with lock_path.open('a') as lock:
            for _ in range(40):
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    return
                except BlockingIOError:
                    time.sleep(.05)
            raise SystemExit('Window helper did not finish restoring windows in time.')
    if mode not in ('watch', 'enable'):
        raise SystemExit('Expected enable, disable or watch.')
    if mode == 'watch' and not marker.is_file():
        return
    display = open_display()
    if not display.has_extension('SHAPE'):
        raise SystemExit('The display lacks X11 SHAPE support.')
    prefix = Path(os.environ['WINEPREFIX'])
    overlays = Overlays(display, lambda pid: owned_process(pid, prefix))
    if mode == 'enable':
        marker.touch(mode=0o600)
        display.close()
        return
    running = True

    def stop(*_):
        nonlocal running
        running = False

    with lock_path.open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            display.close()
            return
        signal.signal(signal.SIGINT, stop)
        signal.signal(signal.SIGTERM, stop)
        try:
            while running and marker.is_file():
                overlays.scan()
                time.sleep(.12 if overlays.last_focus else .8)
        finally:
            overlays.release()
            display.close()


if __name__ == '__main__':
    main(sys.argv[1])
