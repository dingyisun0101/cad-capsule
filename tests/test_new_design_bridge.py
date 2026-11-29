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
        self.command = Mock()
        self.command.execute.return_value = True
        self.app = Mock()
        self.app.userInterface.commandStarting = self.starting
        self.app.userInterface.commandDefinitions.itemById.return_value = self.command
        self.app.registerCustomEvent.return_value = self.deferred
        self.app.fireCustomEvent.return_value = None  # Installed API behavior.
        core = types.ModuleType('adsk.core')
        core.ApplicationCommandEventHandler = object
        core.CustomEventHandler = object
        core.Application = types.SimpleNamespace(get=lambda: self.app)
        adsk = types.ModuleType('adsk')
        adsk.core = core
        source = Path(__file__).resolve().parents[1] / 'container/new_design_bridge.py'
        spec = importlib.util.spec_from_file_location('new_design_bridge', source)
        self.bridge = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {'adsk': adsk, 'adsk.core': core}):
            spec.loader.exec_module(self.bridge)
        self.bridge.ROOT = Path(self.temp.name)
        self.bridge.run({})
        self.addCleanup(self.bridge.stop, {})

    def test_generic_new_is_canceled_and_replacement_is_deferred(self):
        for result in (None, False):
            with self.subTest(queue_return=result):
                self.app.fireCustomEvent.reset_mock()
                self.command.execute.reset_mock()
                self.app.fireCustomEvent.return_value = result
                args = types.SimpleNamespace(commandId='NewDocumentCommand', isCanceled=False)
                with patch.object(self.bridge, 'record') as record:
                    self.starting.handlers[0].notify(args)
                    self.assertTrue(args.isCanceled)
                    self.command.execute.assert_not_called()
                    self.app.fireCustomEvent.assert_called_once_with(self.bridge.EVENT)
                    self.assertNotIn('queue_failed', [call.args[0] for call in record.call_args_list])
                    self.deferred.handlers[0].notify(None)
                self.command.execute.assert_called_once_with()
                self.assertFalse(self.bridge.pending)

    def test_open_and_other_design_commands_are_unchanged(self):
        for command_id in ('OpenCommandNew', 'NewFromLocalCommand', 'NewSingleDocumentCommand',
                           'NewPartDocumentCommand', 'SelectCommand'):
            args = types.SimpleNamespace(commandId=command_id, isCanceled=False)
            self.starting.handlers[0].notify(args)
            self.assertFalse(args.isCanceled)
        self.app.fireCustomEvent.assert_not_called()
        self.command.execute.assert_not_called()

    def test_missing_native_replacement_preserves_original_command(self):
        self.app.userInterface.commandDefinitions.itemById.return_value = None
        args = types.SimpleNamespace(commandId='NewDocumentCommand', isCanceled=False)
        self.starting.handlers[0].notify(args)
        self.assertFalse(args.isCanceled)
        self.app.fireCustomEvent.assert_not_called()


if __name__ == '__main__':
    unittest.main()
