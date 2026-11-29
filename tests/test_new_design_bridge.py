# SPDX-License-Identifier: MIT
import importlib.util
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import Mock, patch


class Event:
    def __init__(self):
        self.handlers = []

    def add(self, handler):
        self.handlers.append(handler)

    def remove(self, handler):
        self.handlers.remove(handler)


class NewDesignBridgeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.starting = Event()
        self.deferred = Event()
        self.close_finished = Event()
        self.closed = Event()
        self.picker = Mock(isValid=True, isVisible=False)
        self.picker.incomingFromHTML = Event()
        self.app = Mock()
        self.app.userInterface.commandStarting = self.starting
        self.app.userInterface.palettes.add.return_value = self.picker
        self.app.registerCustomEvent.side_effect = lambda name: self.close_finished if name.endswith('-closed') else self.deferred
        self.app.documentClosed = self.closed
        self.app.documents.count = 1
        self.app.fireCustomEvent.return_value = None
        self.design = types.SimpleNamespace(designIntent=None)
        self.app.documents.add.return_value.products.itemByProductType.return_value = self.design
        core = types.ModuleType('adsk.core')
        for name in ('ApplicationCommandEventHandler', 'CustomEventHandler', 'HTMLEventHandler', 'DocumentEventHandler'):
            setattr(core, name, object)
        core.PaletteDockingOptions = types.SimpleNamespace(PaletteDockOptionsNone=0)
        core.DocumentTypes = types.SimpleNamespace(FusionDesignDocumentType=0)
        core.Application = types.SimpleNamespace(get=lambda: self.app)
        fusion = types.ModuleType('adsk.fusion')
        fusion.DesignIntentTypes = types.SimpleNamespace(PartDesignIntentType=1,
                                                        AssemblyDesignIntentType=2, HybridDesignIntentType=3)
        fusion.Design = types.SimpleNamespace(cast=lambda design: design)
        adsk = types.ModuleType('adsk')
        adsk.core, adsk.fusion = core, fusion
        source = Path(__file__).resolve().parents[1] / 'container/new_design_bridge.py'
        spec = importlib.util.spec_from_file_location('new_design_bridge', source)
        self.bridge = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {'adsk': adsk, 'adsk.core': core, 'adsk.fusion': fusion}):
            spec.loader.exec_module(self.bridge)
        self.bridge.ROOT = Path(self.temp.name)
        self.bridge.run({})
        self.addCleanup(self.bridge.stop, {})

    def open_picker(self):
        args = types.SimpleNamespace(commandId='NewDocumentCommand', isCanceled=False)
        self.starting.handlers[0].notify(args)
        self.assertTrue(args.isCanceled)
        self.deferred.handlers[0].notify(None)
        self.assertTrue(self.picker.isVisible)
        self.assertEqual(self.picker.dockingOption, 0)
        self.picker.setSize.assert_called_with(420, 360)

    def send(self, action, data=''):
        args = types.SimpleNamespace(action=action, data=data, returnData='')
        self.picker.incomingFromHTML.handlers[-1].notify(args)
        return args.returnData

    def test_generic_new_shows_a_chooser_without_creating_a_document(self):
        for result in (None, False):
            with self.subTest(queue_return=result):
                self.app.fireCustomEvent.reset_mock()
                self.app.fireCustomEvent.return_value = result
                args = types.SimpleNamespace(commandId='NewDocumentCommand', isCanceled=False)
                self.starting.handlers[0].notify(args)
                self.assertTrue(args.isCanceled)
                self.app.fireCustomEvent.assert_called_once_with(self.bridge.EVENT)
                self.deferred.handlers[0].notify(None)
                self.assertTrue(self.picker.isVisible)
                self.assertFalse(self.bridge.pending)
        self.app.documents.add.assert_not_called()
        self.app.userInterface.palettes.add.assert_called_once()

    def test_each_choice_creates_exactly_one_document_with_the_requested_intent(self):
        for name, intent in self.bridge.CHOICES.items():
            with self.subTest(type=name):
                self.app.documents.add.reset_mock()
                original = self.app.documents.add.return_value
                def add_document(_kind):
                    nested = types.SimpleNamespace(commandId='NewDocumentCommand', isCanceled=False)
                    self.starting.handlers[0].notify(nested)
                    self.assertFalse(nested.isCanceled)  # Do not intercept Documents.add itself.
                    return original
                self.app.documents.add.side_effect = add_document
                self.open_picker()
                self.assertEqual(self.send('create', name), 'OK')
                self.app.documents.add.assert_not_called()  # Deferred outside the HTML event.
                self.assertEqual(self.send('create', name), 'REJECTED')  # Duplicate click.
                self.deferred.handlers[0].notify(None)
                self.app.documents.add.assert_called_once_with(0)
                self.assertEqual(self.design.designIntent, intent)
                self.assertFalse(self.picker.isVisible)

    def test_cancel_ready_and_untrusted_values_do_not_create_documents(self):
        self.open_picker()
        for action, data, result in [('ready', '', 'OK'), ('create', '../file', 'REJECTED'),
                                      ('execute', 'Part', 'REJECTED'), ('cancel', '', 'OK')]:
            self.app.fireCustomEvent.reset_mock()
            self.assertEqual(self.send(action, data), result)
            self.app.fireCustomEvent.assert_not_called()
        self.app.documents.add.assert_not_called()
        self.assertFalse(self.picker.isVisible)

    def test_closing_last_document_does_not_show_chooser_and_later_new_still_does(self):
        self.open_picker()
        self.app.documents.count = 0
        self.closed.handlers[0].notify(None)
        self.assertFalse(self.picker.isVisible)
        self.app.fireCustomEvent.reset_mock()
        args = types.SimpleNamespace(commandId='NewDocumentCommand', isCanceled=False)
        self.starting.handlers[0].notify(args)
        self.assertTrue(args.isCanceled)
        self.app.fireCustomEvent.assert_not_called()
        self.close_finished.handlers[0].notify(None)
        self.open_picker()

    def test_open_and_explicit_design_commands_are_unchanged(self):
        for command_id in ('OpenCommandNew', 'NewFromLocalCommand', 'NewSingleDocumentCommand',
                           'NewPartDocumentCommand', 'NewAssemblyDocumentCommand', 'SelectCommand'):
            args = types.SimpleNamespace(commandId=command_id, isCanceled=False)
            self.starting.handlers[0].notify(args)
            self.assertFalse(args.isCanceled)
        self.app.fireCustomEvent.assert_not_called()
        self.app.userInterface.palettes.add.assert_not_called()

    def test_palette_is_recreated_after_a_workspace_change_and_refuses_a_linked_page(self):
        self.open_picker()
        self.picker.isValid = False
        self.open_picker()
        self.assertEqual(self.app.userInterface.palettes.add.call_count, 2)
        self.picker.isValid = False
        page = self.bridge.ROOT / 'chooser.html'
        page.unlink()
        with tempfile.TemporaryDirectory() as other:
            target = Path(other) / 'untouched.html'
            target.write_text('untouched')
            page.symlink_to(target)
            with self.assertRaisesRegex(RuntimeError, 'linked chooser'):
                self.bridge.show_picker()
            self.assertEqual(target.read_text(), 'untouched')

    def test_stop_disconnects_all_events_and_can_be_repeated_before_restart(self):
        self.open_picker()
        self.bridge.pending = self.bridge.creating = self.bridge.closing_empty = True
        self.bridge.next_type = 'Part'
        self.bridge.stop({})
        for event in (self.starting, self.deferred, self.closed, self.close_finished,
                      self.picker.incomingFromHTML):
            self.assertEqual(event.handlers, [])
        self.assertCountEqual([call.args[0] for call in self.app.unregisterCustomEvent.call_args_list],
                              [self.bridge.EVENT, self.bridge.CLOSE_EVENT])
        self.picker.deleteMe.assert_called_once()
        self.assertIsNone(self.bridge.app)
        self.assertIsNone(self.bridge.picker)
        self.assertIsNone(self.bridge.next_type)
        self.assertFalse(self.bridge.pending or self.bridge.creating or self.bridge.closing_empty)

        self.bridge.stop({})
        self.picker.deleteMe.assert_called_once()
        self.bridge.run({})
        self.bridge.run({})  # Repeated startup must not intercept New twice.
        self.assertEqual(len(self.starting.handlers), 1)
        self.open_picker()

    def test_failed_startup_leaves_no_command_interceptor_and_can_be_retried(self):
        self.bridge.stop({})
        register = self.app.registerCustomEvent.side_effect
        self.app.registerCustomEvent.side_effect = [self.deferred, RuntimeError('test registration failure')]
        self.bridge.run({})
        for event in (self.starting, self.deferred, self.closed, self.close_finished):
            self.assertEqual(event.handlers, [])
        self.assertIsNone(self.bridge.app)
        self.assertFalse(self.bridge.subscriptions or self.bridge.custom_events)

        self.app.registerCustomEvent.side_effect = register
        self.bridge.run({})
        self.open_picker()

    def test_invalid_palette_event_does_not_prevent_other_shutdown_cleanup(self):
        self.open_picker()
        with patch.object(self.picker.incomingFromHTML, 'remove', side_effect=RuntimeError('invalid palette')):
            self.bridge.stop({})
        for event in (self.starting, self.deferred, self.closed, self.close_finished):
            self.assertEqual(event.handlers, [])
        self.picker.deleteMe.assert_called_once()
        self.assertIsNone(self.bridge.app)


if __name__ == '__main__':
    unittest.main()
