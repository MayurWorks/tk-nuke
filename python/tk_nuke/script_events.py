# Copyright (c) 2026 SlateX
#
# CONFIDENTIAL AND PROPRIETARY
#
# This work is provided "AS IS" and subject to the Shotgun Pipeline Toolkit
# Source Code License included in this distribution package. See LICENSE.

"""
One ``onScriptLoad`` and one ``onScriptSave`` callback for the whole session.

Apps do not register Nuke callbacks for script load / save themselves any
more. They subscribe here (``engine.script_events.subscribe``) and this
dispatcher, registered with Nuke exactly once per process, runs:

  1. the engine's context step (cheap when the context did not change),
  2. every subscriber, in ``order``, each one timed (``SX_PROFILE=1``) and
     fenced: an exception is logged once at WARNING with its traceback and
     the Open / Save carries on.

A save is announced once. The workfiles2 scene-operation hook wraps its
write in ``saving(path)``: subscribers run there, with the path being saved
to, and the ``onScriptSave`` that Nuke fires for that same write is
skipped. A save from Nuke's own menu (Ctrl+S) runs them from
``onScriptSave``. A load or save that starts while one of the same kind is
being dispatched (a subscriber that saves) is not dispatched again.

Subscribers get a ``ScriptEvent``: ``kind`` ("load" / "save"), ``path``,
``gui`` (False on a farm / ``nuke -t``: never edit the script then) and
``has_node(node_class, prefix)``, which walks the graph once per node class
for the whole event instead of once per subscriber (a subscriber that
changes the graph calls ``invalidate()``).

A third kind, "close" (Nuke's onScriptClose: scriptClear, closing), lets
apps drop work still pending for the script that is going away.
"""

import contextlib
import os
import traceback

import nuke
import sgtk

from .profiler import PROFILER

logger = sgtk.LogManager.get_logger(__name__)

LOAD = "load"
SAVE = "save"
CLOSE = "close"


def script_path():
    """The open script's path; "" for an untitled script."""
    try:
        name = nuke.root().name()
    except Exception:
        return ""
    return "" if not name or name == "Root" else name


class ScriptEvent(object):
    def __init__(self, kind, path, reason):
        self.kind, self.path, self.reason = kind, path, reason
        try:
            self.gui = bool(nuke.env.get("gui"))
        except Exception:
            self.gui = False
        self._names = {}

    def node_names(self, node_class):
        """Names of the ``node_class`` nodes, looked up once per event."""
        if node_class not in self._names:
            try:
                self._names[node_class] = [n.name() for n in nuke.allNodes(node_class)]
            except Exception:
                self._names[node_class] = []
        return self._names[node_class]

    def has_node(self, node_class, prefix=""):
        return any(name.startswith(prefix) for name in self.node_names(node_class))

    def invalidate(self):
        """A subscriber that changed the node graph calls this, so the ones
        after it look again."""
        self._names = {}

    def __repr__(self):
        return "<ScriptEvent %s %s (%s)>" % (self.kind, self.path or "untitled", self.reason)


class ScriptEvents(object):
    def __init__(self, context_step=None):
        self._context_step = context_step
        self._subscribers = {LOAD: {}, SAVE: {}, CLOSE: {}}
        self._busy = set()
        self._saving = None
        self._registered = False
        self._reported = set()

    # ------------------------------------------------------------ Nuke side
    def register(self):
        """Register the two Nuke callbacks; idempotent."""
        if self._registered:
            return
        nuke.addOnScriptLoad(self.on_load)
        nuke.addOnScriptSave(self.on_save)
        nuke.addOnScriptClose(self.on_close)
        self._registered = True

    def on_load(self):
        """Nuke's onScriptLoad (also called by the plugin bootstrap)."""
        self.dispatch(LOAD, script_path(), "nuke")

    def on_save(self):
        """Nuke's onScriptSave: runs before the file is written."""
        if self._saving is not None:
            # the write saving() wraps: its subscribers already ran, with
            # the target path (whatever name Nuke reports at this point)
            logger.debug("SX script events: save of %s already prepared by the save hook", self._saving)
            return
        self.dispatch(SAVE, script_path(), "nuke")

    def on_close(self):
        """Nuke's onScriptClose (scriptClear too)."""
        self.dispatch(CLOSE, script_path(), "nuke")

    @contextlib.contextmanager
    def saving(self, path):
        """Around a scripted save (workfiles2): the save subscribers run now,
        with ``path``; Nuke's onScriptSave for this write is skipped."""
        self.dispatch(SAVE, path, "workfiles")
        self._saving = path
        try:
            yield
        finally:
            self._saving = None

    # ------------------------------------------------------------ app side
    def subscribe(self, kind, key, callback, order=50):
        """Run ``callback(event)`` on every ``kind`` ("load" / "save").
        Subscribing the same ``key`` again replaces it, so an app that is
        re-created on a context change does not run twice."""
        self._subscribers[kind][key] = (order, callback)

    def unsubscribe(self, kind, key, callback=None):
        """Remove ``key``; with ``callback``, only if it is still the one
        subscribed (an app being destroyed after its replacement started
        must not remove the replacement)."""
        current = self._subscribers[kind].get(key)
        if current is not None and (callback is None or current[1] == callback):
            del self._subscribers[kind][key]

    def subscribers(self, kind):
        return [key for key, _ in sorted(self._subscribers[kind].items(), key=lambda kv: (kv[1][0], kv[0]))]

    # ------------------------------------------------------------ dispatch
    def dispatch(self, kind, path, reason):
        if kind in self._busy:
            logger.debug("SX script events: %s of %s inside a %s, not dispatched again", kind, path, kind)
            return None
        self._busy.add(kind)
        event = ScriptEvent(kind, path, reason)
        label = "%s %s" % ({LOAD: "Open", SAVE: "Save"}.get(kind, kind), os.path.basename(path or "untitled"))
        session = PROFILER.session(label) if kind != CLOSE else contextlib.nullcontext()
        try:
            with session:
                if self._context_step is not None and kind != CLOSE:
                    self._run("tk-nuke context", self._context_step, event)
                for key in self.subscribers(kind):
                    entry = self._subscribers[kind].get(key)
                    if entry is not None:
                        self._run(key, entry[1], event)
        finally:
            self._busy.discard(kind)
        return event

    def _run(self, key, callback, event):
        # a close is timed only inside a profiled Open (workfiles reset)
        timed = event.kind != CLOSE or PROFILER.in_session()
        with PROFILER.span("%s %s" % (key, event.kind)) if timed else contextlib.nullcontext():
            try:
                callback(event)
            except Exception as exc:
                self._report(key, event, exc)

    def _report(self, key, event, exc):
        """Each distinct failure once, at WARNING, with its traceback."""
        signature = (key, type(exc).__name__, str(exc))
        if signature in self._reported:
            logger.debug("SX script events: %s failed again on %s: %s", key, event.kind, exc)
            return
        self._reported.add(signature)
        logger.warning(
            "SX script events: %s failed on %s of %s; Nuke carried on.\n%s",
            key, event.kind, event.path or "an untitled script", traceback.format_exc(),
        )
