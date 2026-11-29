# SPDX-License-Identifier: MIT
"""Optional Fusion add-in: choose a design type without the stuck native selector."""
import json
from pathlib import Path
import time
import traceback

import adsk.core
import adsk.fusion

EVENT = 'cad-capsule-new-design-46ee0945'
PICKER_ID = 'CadCapsuleChooseNewDesign'
CLOSE_EVENT = EVENT + '-closed'
PICKER_SIZE = (420, 360)
CHOICES = {
    'Part': adsk.fusion.DesignIntentTypes.PartDesignIntentType,
    'Assembly': adsk.fusion.DesignIntentTypes.AssemblyDesignIntentType,
    'Hybrid': adsk.fusion.DesignIntentTypes.HybridDesignIntentType,
}
ROOT = Path(__file__).resolve().parent
# Keep both the SDK events and their Python handlers alive until shutdown.
subscriptions = []
custom_events = []
app = None
pending = False
next_type = None
picker = None
creating = False
closing_empty = False
HTML = """<!doctype html>
<html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>New design</title>
<style>
body { margin: 24px; color: #20252b; background: #fafafa; font: 15px system-ui, sans-serif; }
h1 { font-size: 22px; margin: 0 0 20px; }
label { display: block; margin-bottom: 8px; }
select, button { font: inherit; padding: 9px 12px; border: 1px solid #aab2bc; border-radius: 4px; }
select { width: 100%; background: white; }
p { min-height: 42px; color: #4a535d; line-height: 1.4; }
footer { display: flex; justify-content: flex-end; gap: 10px; margin-top: 24px; }
button { cursor: pointer; background: white; }
#create { color: white; background: #1765a5; border-color: #1765a5; }
</style>
<h1>New design</h1>
<label for="type">Design type</label>
<select id="type"><option>Part</option><option>Assembly</option><option>Hybrid</option></select>
<p id="description">Create a single part.</p>
<footer><button id="cancel">Cancel</button><button id="create" disabled>Create</button></footer>
<script>
const type = document.getElementById('type');
const create = document.getElementById('create');
const descriptions = {Part: 'Create a single part.', Assembly: 'Assemble components into a design.', Hybrid: 'Create parts and assemblies in one design.'};
type.onchange = () => document.getElementById('description').textContent = descriptions[type.value];
async function send(action, data) {
  create.disabled = true;
  try {
    const result = await adsk.fusionSendData(action, data);
    if (result !== 'OK') throw new Error('Rejected');
  } catch (error) {
    document.getElementById('description').textContent = 'Unable to create the design. Close this window and try New again.';
  }
}
create.onclick = () => send('create', type.value);
document.getElementById('cancel').onclick = () => send('cancel', '');
window.fusionJavaScriptHandler = {handle(action) {
  if (action === 'reset') { create.disabled = false; return 'OK'; }
  if (action === 'status') return JSON.stringify({type: type.value, ready: !create.disabled});
  return 'UNKNOWN';
}};
let attempts = 0;
function ready() {
  if (window.adsk) {
    adsk.fusionSendData('ready', '').then(() => create.disabled = false);
  } else if (++attempts < 100) { setTimeout(ready, 50); }
}
ready();
</script></html>
"""


def record(stage, **values):
    """Keep a bounded private event log without model or account data."""
    try:
        log = ROOT / 'events.jsonl'
        mode = 'w' if log.exists() and log.stat().st_size > 131072 else 'a'
        with log.open(mode, encoding='utf-8') as stream:
            stream.write(json.dumps({'time': time.time(), 'stage': stage, **values}) + '\n')
    except OSError:
        pass


def connect(event, handler):
    event.add(handler)
    subscriptions.append((event, handler))


def register_event(name, handler):
    event = app.registerCustomEvent(name)
    custom_events.append(name)
    connect(event, handler)


class Starting(adsk.core.ApplicationCommandEventHandler):
    def notify(self, args):
        global pending
        try:
            if creating or args.commandId != 'NewDocumentCommand':
                return
            args.isCanceled = True
            record('generic_new_canceled')
            if closing_empty:
                record('automatic_new_after_close_ignored')
                return
            if not pending:
                pending = True
                # This build reports False even when the event is delivered.
                app.fireCustomEvent(EVENT)
        except Exception:
            pending = False
            record('starting_error', traceback=traceback.format_exc())


class DocumentClosed(adsk.core.DocumentEventHandler):
    def notify(self, args):
        global closing_empty
        if app.documents.count == 0:
            closing_empty = True
            # Fusion synchronously requests a new document after this event.
            # Clear the guard on the next event-loop turn, so an explicit New
            # from Home still opens the chooser.
            app.fireCustomEvent(CLOSE_EVENT)
        if picker and picker.isValid:
            picker.isVisible = False


class CloseFinished(adsk.core.CustomEventHandler):
    def notify(self, args):
        global closing_empty
        closing_empty = False


class Incoming(adsk.core.HTMLEventHandler):
    def notify(self, args):
        global pending, next_type
        args.returnData = 'REJECTED'
        if args.action == 'ready':
            record('picker_ready')
        elif args.action == 'cancel':
            picker.isVisible = False
            record('picker_canceled')
        elif args.action == 'create' and args.data in CHOICES:
            if pending or not picker.isVisible:
                return  # Ignore duplicate or stale clicks.
            next_type = args.data
            pending = True
            picker.isVisible = False
            app.fireCustomEvent(EVENT)
        else:
            return
        args.returnData = 'OK'


def show_picker():
    global picker
    if picker is None or not picker.isValid:
        page = ROOT / 'chooser.html'
        if page.is_symlink():
            raise RuntimeError('Refusing a linked chooser file')
        page.write_text(HTML, encoding='utf-8')
        picker = app.userInterface.palettes.add(PICKER_ID, 'New design', page.as_uri(),
                                               False, True, True, 380, 300, True)
        if not picker:
            raise RuntimeError('Cannot create the design chooser')
        picker.dockingOption = adsk.core.PaletteDockingOptions.PaletteDockOptionsNone
        picker.setPosition(400, 300)
        picker.setMinimumSize(*PICKER_SIZE)
        connect(picker.incomingFromHTML, Incoming())
    picker.isVisible = True
    # In Wine the constructor's requested size left the browser at 94 x 24.
    # Resize after showing, including when reusing a hidden palette. This
    # build returns False even when setSize successfully changes the viewport.
    picker.setSize(*PICKER_SIZE)
    picker.sendInfoToHTML('reset', '')
    record('picker_shown')


class Deferred(adsk.core.CustomEventHandler):
    def notify(self, args):
        global pending, next_type, creating
        selection = next_type
        next_type = None
        try:
            if selection:
                # A palette is outside command transactions. This API creates
                # a hybrid document, then sets its requested design intent.
                creating = True
                doc = app.documents.add(adsk.core.DocumentTypes.FusionDesignDocumentType)
                design = adsk.fusion.Design.cast(doc.products.itemByProductType('DesignProductType'))
                design.designIntent = CHOICES[selection]
                record('design_created', type=selection)
            else:
                show_picker()
        except Exception:
            record('deferred_error', traceback=traceback.format_exc())
            app.userInterface.messageBox('The new-design compatibility command failed. '
                                         'Restart Fusion with --native-new-design to disable the add-in.')
        finally:
            creating = False
            pending = False


def run(context):
    global app
    if app is not None:
        return
    try:
        app = adsk.core.Application.get()
        register_event(EVENT, Deferred())
        connect(app.userInterface.commandStarting, Starting())
        connect(app.documentClosed, DocumentClosed())
        register_event(CLOSE_EVENT, CloseFinished())
        record('loaded')
    except Exception:
        record('load_error', traceback=traceback.format_exc())
        stop(context)


def stop(context):
    """Disconnect explicitly, including after an incomplete startup."""
    global app, pending, next_type, picker, creating, closing_empty
    for event, handler in reversed(subscriptions):
        try:
            event.remove(handler)
        except Exception:
            # A workspace change can invalidate an old palette's event.
            record('disconnect_error', traceback=traceback.format_exc())
    subscriptions.clear()
    for name in reversed(custom_events):
        try:
            app.unregisterCustomEvent(name)
        except Exception:
            record('unregister_error', traceback=traceback.format_exc())
    custom_events.clear()
    try:
        if picker and picker.isValid:
            picker.deleteMe()
    except Exception:
        record('palette_cleanup_error', traceback=traceback.format_exc())
    app = None
    picker = None
    pending = False
    next_type = None
    creating = False
    closing_empty = False
    record('stopped')
