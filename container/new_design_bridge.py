# SPDX-License-Identifier: MIT
"""Optional Fusion add-in: use the native default design instead of its selector."""
import json
from pathlib import Path
import time
import traceback

import adsk.core

EVENT = 'cad-capsule-new-design-46ee0945'
ROOT = Path(__file__).resolve().parent
handlers = []
app = None
pending = False


def record(stage, **values):
    try:
        log = ROOT / 'events.jsonl'
        mode = 'w' if log.exists() and log.stat().st_size > 131072 else 'a'
        with log.open(mode, encoding='utf-8') as stream:
            stream.write(json.dumps({'time': time.time(), 'stage': stage, **values}) + '\n')
    except OSError:
        pass  # Diagnostic output must not prevent design creation.


class Starting(adsk.core.ApplicationCommandEventHandler):
    def notify(self, args):
        global pending
        try:
            if args.commandId != 'NewDocumentCommand':
                return
            if not app.userInterface.commandDefinitions.itemById('NewSingleDocumentCommand'):
                return  # Preserve native behavior on an unsupported release.
            args.isCanceled = True
            record('generic_new_canceled')
            if not pending:
                pending = True
                # Some installed API versions return None on successful queueing.
                if app.fireCustomEvent(EVENT) is False:
                    pending = False
                    record('queue_failed')
        except Exception:
            pending = False
            record('starting_error', traceback=traceback.format_exc())


class Deferred(adsk.core.CustomEventHandler):
    def notify(self, args):
        global pending
        pending = False
        try:
            command = app.userInterface.commandDefinitions.itemById('NewSingleDocumentCommand')
            if not command:
                raise RuntimeError('Native default-design command is unavailable')
            accepted = command.execute()
            record('default_design_requested', accepted=accepted)
            if accepted is False:
                raise RuntimeError('Native default-design command was rejected')
        except Exception:
            record('deferred_error', traceback=traceback.format_exc())
            app.userInterface.messageBox('The new-design compatibility command failed. '
                                         'Restart Fusion with --native-new-design to disable the add-in.')


def run(context):
    global app
    try:
        app = adsk.core.Application.get()
        event = app.registerCustomEvent(EVENT)
        deferred = Deferred()
        event.add(deferred)
        starting = Starting()
        app.userInterface.commandStarting.add(starting)
        handlers.extend([starting, deferred])
        record('loaded')
    except Exception:
        record('load_error', traceback=traceback.format_exc())


def stop(context):
    global pending
    if app and handlers:
        app.userInterface.commandStarting.remove(handlers[0])
        app.unregisterCustomEvent(EVENT)
    handlers.clear()
    pending = False
    record('stopped')
