"""
Fakes for the studio's tk-nuke additions (script_events, profiler, the
context step), so they run under plain pytest without Nuke or tk-core:

    python3 -m pytest tests/sx

(The rest of tests/ needs tk-core's test runner.)
"""
import os
import sys
import types

import pytest

PYTHON = os.path.join(os.path.dirname(__file__), os.pardir, os.pardir, "python")


class Node(object):
    def __init__(self, cls, name):
        self._cls, self._name = cls, name

    def Class(self):
        return self._cls

    def name(self):
        return self._name


class Root(object):
    def __init__(self):
        self.path = "Root"

    def name(self):
        return self.path


class Logger(object):
    def __init__(self):
        self.records = []

    def _add(self, level):
        def log(msg, *args, **kwargs):
            self.records.append((level, msg % args if args else msg))
        return log

    def __getattr__(self, level):
        if level in ("debug", "info", "warning", "error", "exception"):
            return self._add(level)
        raise AttributeError(level)


@pytest.fixture
def fake(monkeypatch):
    """A fake nuke + sgtk in sys.modules; the tk_nuke modules imported
    fresh on top. Returns a namespace with the fakes and the modules."""
    st = types.SimpleNamespace(nodes=[], callbacks=[], walks=[], root=Root(), log=Logger(),
                               engine=None, menus=[])
    nuke = types.ModuleType("nuke")
    nuke.env = {"gui": True}
    nuke.root = lambda: st.root

    def all_nodes(cls=None):
        st.walks.append(cls)
        return [n for n in st.nodes if cls is None or n.Class() == cls]

    nuke.allNodes = all_nodes
    for kind in ("OnScriptLoad", "OnScriptSave", "OnScriptClose"):
        setattr(nuke, "add" + kind, lambda fn, _k=kind, **kw: st.callbacks.append((_k, fn)))
    nuke.message = lambda text: None
    nuke.menu = lambda name: types.SimpleNamespace(
        addMenu=lambda *a: types.SimpleNamespace(clearMenu=lambda: None,
                                                addCommand=lambda *a: st.menus.append(a)))
    nuke.error = lambda text: st.menus.append(("error", text))

    sgtk = types.ModuleType("sgtk")
    sgtk.TankError = type("TankError", (Exception,), {})
    sgtk.TankEngineInitError = type("TankEngineInitError", (sgtk.TankError,), {})
    sgtk.support_url = "https://support"
    sgtk.LogManager = types.SimpleNamespace(get_logger=lambda name: st.log)
    sgtk.platform = types.SimpleNamespace(current_engine=lambda: st.engine,
                                          start_engine=lambda *a: st.menus.append(("start",) + a))
    st.from_path = []

    def sgtk_from_path(path):
        st.from_path.append(path)
        if st.foreign_tk is None:
            raise sgtk.TankError("not a Toolkit path")
        return st.foreign_tk

    st.foreign_tk = None
    sgtk.sgtk_from_path = sgtk_from_path

    nukescripts = types.ModuleType("nukescripts")
    nukescripts.openurl = types.ModuleType("nukescripts.openurl")
    for name, module in (("nuke", nuke), ("sgtk", sgtk), ("tank", sgtk), ("nukescripts", nukescripts),
                         ("nukescripts.openurl", nukescripts.openurl)):
        monkeypatch.setitem(sys.modules, name, module)
    for name in [n for n in sys.modules if n == "tk_nuke" or n.startswith("tk_nuke.")]:
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.syspath_prepend(PYTHON)
    st.nuke, st.sgtk = nuke, sgtk
    return st


class Context(object):
    def __init__(self, shot):
        self.shot = shot
        self.project = {"type": "Project", "id": 1}

    def __eq__(self, other):
        return isinstance(other, Context) and other.shot == self.shot

    def __ne__(self, other):
        return not self == other

    __hash__ = None

    def __repr__(self):
        return "<Context %s>" % self.shot


class Tk(object):
    def __init__(self, root):
        self.roots = {"primary": root}
        self.asked = []

    def context_from_path(self, path, previous=None):
        self.asked.append(path)
        return Context(os.path.basename(path).split("_CMP")[0])


class Engine(object):
    def __init__(self, tk, context, auto=True):
        self.sgtk, self.context, self.auto = tk, context, auto
        self.changes = []

    def get_setting(self, name, default=None):
        return {"automatic_context_switch": self.auto, "allow_keep_context_from_project": False}.get(name, default)

    def change_context(self, context):
        self.changes.append(context)
        self.context = context
