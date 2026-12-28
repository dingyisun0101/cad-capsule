# SPDX-License-Identifier: MIT
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from container.window_overlays import (Overlays, VEIL, browser_tree, classify, message_tray,
                                       reset_layer, should_hide)


class OverlayTests(unittest.TestCase):
    parent = (0, 74, 4096, 2118)
    veil = (0, 18, 4096, 2174)

    def test_translucent_veil_requires_parent_geometry_and_a_second_window(self):
        self.assertEqual(classify('Fusion360', VEIL, self.veil, self.parent), 'veil')
        for title, opacity, rect in (
                ('Dialog', VEIL, self.veil), ('Fusion360', VEIL - 1, self.veil),
                ('Fusion360', VEIL, (1808, 764, 1280, 970)),
                ('Fusion360', VEIL, (1600, 18, 4096, 2174)),
                ('Fusion360', None, self.veil)):
            with self.subTest(title=title, opacity=opacity, rect=rect):
                self.assertIsNone(classify(title, opacity, rect, self.parent))
        for active in (True, False):
            self.assertFalse(should_hide('veil', active, False))
            self.assertTrue(should_hide('veil', active, True))

    def test_browser_footer_and_tool_strip_follow_focus(self):
        for title, rect in (('Fusion360', (808, 316, 600, 1718)),
                            ('Fusion360', (808, 2034, 600, 50)),
                            ('Tools', (2168, 316, 560, 48))):
            self.assertEqual(classify(title, None, rect, self.parent), 'panel')
        self.assertIsNone(classify('Tools', None, (1808, 764, 1280, 970), self.parent))
        self.assertIsNone(classify('Fusion360', None, (0, 0, 600, 1718), self.parent))
        self.assertTrue(should_hide('panel', False, False))
        self.assertFalse(should_hide('panel', True, True))
        self.assertFalse(should_hide(None, False, True))

    def setUp(self):
        # Xlib is an image dependency. Simulate the protocol for host tests.
        o = self.overlays = Overlays.__new__(Overlays)
        o.X = SimpleNamespace(Unsorted=0, NONE=0, IsViewable=2, ZPixmap=2)
        o.repair, o.tree_key, o.tree_check, o.empty_samples = Mock(), None, 0, 0
        o.shape = SimpleNamespace(SO=SimpleNamespace(Set=0), SK=SimpleNamespace(Bounding=0, Input=2))
        o.error, o.cardinal = OSError, 6
        o.saved, o.outlines, o.last_focus = {}, {}, {}
        o.atom = dict(WM_PID=1, WM_WINDOW_OPACITY=2, WM_WINDOW_TYPE=3, WM_WINDOW_TYPE_DIALOG=4,
                      WM_WINDOW_TYPE_NORMAL=5, CLIENT_LIST=6, ACTIVE_WINDOW=7)
        o.display, o.root = Mock(), Mock()
        o.owns = lambda pid: pid == 42
        o.rect = lambda w: w.rect
        self.windows = {}
        o.display.create_resource_object.side_effect = lambda kind, wid: self.windows[wid]
        self.main = self.window(10, self.parent)
        self.dialog = self.window(11, (1808, 764, 1280, 970))
        self.backdrop = self.window(12, self.veil, self.main, VEIL)
        self.panel = self.window(13, (808, 316, 600, 1718), self.main)
        o.root.query_tree.return_value.children = list(self.windows.values())
        self.root_props = {6: [10, 11], 7: [11]}
        o.root.get_full_property.side_effect = lambda key, _: SimpleNamespace(format=32, value=self.root_props[key])
        o.display.get_input_focus.return_value.focus = 0

    def window(self, wid, rect, parent=None, opacity=None):
        w = self.windows[wid] = Mock(id=wid, rect=rect)
        w.get_geometry.return_value.depth = 32
        w.get_wm_class.return_value = ('fusion360.exe', 'Fusion360.exe')
        w.get_wm_name.return_value = 'Fusion360'
        w.get_wm_transient_for.return_value = parent
        w.get_attributes.return_value = SimpleNamespace(map_state=2, override_redirect=parent is not None)
        w.props = {1: 42, 3: 4 if parent else 5}
        if opacity is not None:
            w.props[2] = opacity
        w.get_full_property.side_effect = lambda key, _: (
            SimpleNamespace(format=32, value=[w.props[key]]) if key in w.props else None)
        w.change_property.side_effect = lambda key, _, bits, data: w.props.update({key: data[0]})
        w.delete_property.side_effect = w.props.pop
        full = [SimpleNamespace(x=0, y=0, width=rect[2], height=rect[3])]
        w.inputs = full
        w.shape_get_rectangles.side_effect = lambda kind: SimpleNamespace(rectangles=w.inputs)
        w.shape_rectangles.side_effect = lambda *args: setattr(w, 'inputs', args[-1])
        w.shape_mask.side_effect = lambda *args: setattr(w, 'inputs', full)
        return w

    def test_tree_requires_left_docked_geometry_and_transparency(self):
        for x in (8, 808):
            self.assertTrue(browser_tree('Fusion360', 32, (x, 316, 600, 1718), self.parent))
        for name, depth, rect in (('Other', 32, self.panel.rect), ('Fusion360', 24, self.panel.rect),
                                  ('Fusion360', 32, (8, 2034, 600, 50)),
                                  ('Fusion360', 32, (2800, 316, 600, 1718))):
            self.assertFalse(browser_tree(name, depth, rect, self.parent))

    def test_only_persistently_empty_focused_tree_requests_recovery(self):
        o, w = self.overlays, self.panel
        self.root_props[6].append(w.id)
        w.get_attributes.return_value.override_redirect = False
        w.inputs = [SimpleNamespace(x=0, y=i * 50, width=600, height=50) for i in range(4)]
        w.get_image.return_value.data = bytes(4096)
        with patch('container.window_overlays.time.monotonic') as now:
            for i in range(4):
                now.return_value = i + 1
                o.scan()  # A modal window is active.
            w.get_image.assert_not_called()
            self.root_props[7] = [10]
            for t in (5, 5.3, 6, 7, 8, 9):
                now.return_value = t
                w.get_image.return_value.data = b'\xff' if t == 7 else bytes(4096)
                o.scan()
            o.repair.assert_not_called()
            for t in (10, 11, 12, 13):
                now.return_value = t
                o.scan()
            o.repair.assert_called_once_with((w.id, 42, self.main.id))
            w.get_image.assert_called_with(12, 8, 128, 8, 2, 0xffffffff)
            w.shape_mask.assert_not_called()

    def test_native_layer_reset_is_limited_to_visible_layered_tool_and_restores_style(self):
        user = Mock()
        user.GetWindowLongW.return_value = 0x80
        reset_layer(user, 5)
        user.GetWindowLongW.return_value = 0x80080
        user.IsWindowVisible.return_value = False
        reset_layer(user, 5)
        user.SetWindowLongW.assert_not_called()
        user.IsWindowVisible.return_value = True
        user.GetWindowLongW.side_effect = [0x80080, 0x80]
        reset_layer(user, 5)
        self.assertEqual([c.args for c in user.SetWindowLongW.call_args_list],
                         [(5, -20, 0x80), (5, -20, 0x80080)])
        user.RedrawWindow.assert_called_once()

    def test_native_readout_match_requires_the_actual_role_depth_and_location(self):
        role = 'Msg:QTView:(102)MessageTray'
        rect = (3612, 2036, 472, 48)
        self.assertTrue(message_tray(role, 32, rect, self.parent))
        self.assertFalse(message_tray(role, 24, rect, self.parent))
        self.assertFalse(message_tray('OtherMessageTray', 32, rect, self.parent))
        self.assertFalse(message_tray(role, 32, (800, 2036, 472, 48), self.parent))
        self.assertFalse(message_tray(role, 32, (3600, 150, 472, 48), self.parent))

    def test_only_native_tray_visual_mask_is_removed_and_new_selections_replace_it(self):
        self.check_native_tray(managed=True)

    def test_unmanaged_tray_also_gets_the_visual_fix_instead_of_being_hidden(self):
        self.check_native_tray(managed=False)

    def check_native_tray(self, managed):
        w = self.window(14, (3612, 2036, 472, 48), self.main)
        w.get_wm_name.return_value = 'Msg:QTView:(102)MessageTray'
        if managed:
            w.get_attributes.return_value.override_redirect = False
            self.root_props[6].append(w.id)
        else:
            self.overlays.root.query_tree.return_value.children.append(w)
        o = self.overlays
        full = [(0, 0, 472, 48)]
        initial = [(2 * i, 4, 1, 10) for i in range(40)]
        changed = [(2 * i, 5, 1, 10) for i in range(60)]
        regions = {0: initial, 2: full}
        w.shape_query_extents.side_effect = lambda: SimpleNamespace(bounding_shaped=regions[0] != full)
        w.shape_get_rectangles.side_effect = lambda kind: SimpleNamespace(rectangles=[
            SimpleNamespace(x=x, y=y, width=width, height=height) for x, y, width, height in regions[kind]])
        w.shape_rectangles.side_effect = lambda op, kind, *args: regions.update({kind: args[-1]})
        w.shape_mask.side_effect = lambda op, kind, *_: regions.update({kind: full})
        o.scan()
        self.assertEqual(regions, {0: full, 2: initial})
        if not managed:
            self.root_props[7] = [99]
            o.last_focus[42] = 0
            o.scan()
            self.assertEqual(regions, {0: initial, 2: []})
            self.assertEqual(w.props[2], 0)
            self.root_props[7] = [10]
            o.scan()
            self.assertEqual(regions, {0: full, 2: initial})
            self.assertNotIn(2, w.props)
        regions[0] = changed
        o.scan()
        self.assertEqual(regions, {0: full, 2: changed})
        o.release()
        self.assertEqual(regions, {0: changed, 2: full})
        if managed:
            w.change_property.assert_not_called()
        # A short replacement label can fall below the glyph-count threshold.
        # Keep Wine's new visual bounds and remove our old mouse region.
        o.scan()
        self.assertEqual(regions, {0: full, 2: changed})
        short = [(0, 0, 12, 12)]
        regions[0] = short
        o.scan()
        self.assertEqual(regions, {0: short, 2: full})
        self.assertFalse(o.outlines)
        regions[0] = changed
        regions[2] = []
        o.scan()
        self.assertEqual(regions, {0: changed, 2: []})
        self.assertFalse(o.outlines)

    def test_focus_changes_and_disable_restore_original_properties(self):
        o = self.overlays
        o.scan()
        self.assertFalse(self.backdrop.inputs)
        self.assertEqual(self.backdrop.props[2], 0)
        self.assertTrue(self.panel.inputs)
        self.root_props[7] = [99]
        o.last_focus[42] = 0
        o.scan()
        o.scan()
        self.assertFalse(self.panel.inputs)
        self.assertFalse(self.backdrop.inputs)
        o.display.get_input_focus.return_value.focus = self.main
        o.scan()
        self.assertTrue(self.panel.inputs)
        self.assertNotIn(2, self.panel.props)
        o.release()
        self.assertTrue(self.backdrop.inputs)
        self.assertEqual(self.backdrop.props[2], VEIL)
        for w in (self.main, self.dialog):
            w.change_property.assert_not_called()
            w.shape_rectangles.assert_not_called()

    def test_ignore_foreign_managed_or_partially_shaped_windows(self):
        w = self.backdrop
        w.props[1] = 43
        self.overlays.scan()
        w.props[1] = 42
        w.get_attributes.return_value.override_redirect = False
        self.overlays.scan()
        w.get_attributes.return_value.override_redirect = True
        w.inputs[0].width -= 1
        self.overlays.scan()
        w.shape_rectangles.assert_not_called()
        w.change_property.assert_not_called()

    def test_stale_window_id_and_new_app_properties_survive_restore(self):
        self.overlays.scan()
        self.backdrop.props[1] = 84
        self.overlays.release()
        self.backdrop.shape_mask.assert_not_called()
        self.backdrop.change_property.assert_called_once()
        self.backdrop.props.update({1: 42, 2: VEIL})
        self.backdrop.inputs = [SimpleNamespace(x=0, y=0, width=4096, height=2174)]
        self.overlays.scan()
        self.backdrop.props[2] = 123
        self.overlays.release()
        self.assertEqual(self.backdrop.props[2], 123)
        self.assertTrue(self.backdrop.inputs)
