"""
The Nuke publish hooks the studio uses: collecting pipeline write nodes
(sequences and the review category's MOV, one odd node not stopping the
rest) and the script publish's dependencies (the Reads' sequence patterns).
Hooks are loaded by path on fake nuke / sgtk.
"""
import importlib.util
import os
import sys
import types

import pytest

HOOKS = os.path.join(os.path.dirname(__file__), os.pardir, os.pardir, "hooks", "tk-multi-publish2", "basic")


class Knob(object):
    def __init__(self, value):
        self._v = value

    def value(self):
        return self._v

    def evaluate(self):
        return self._v.replace("%04d", "1001") if self._v else self._v


class Node(object):
    def __init__(self, name, cls="Write", **knobs):
        self._name, self._cls = name, cls
        self._knobs = dict((k, Knob(v)) for k, v in knobs.items())

    def name(self):
        return self._name

    def Class(self):
        return self._cls

    def knob(self, name):
        return self._knobs.get(name)

    def __getitem__(self, name):
        return self._knobs[name]


class Template(object):
    """The studio render template: <root>/Output/<exr|mov>/<file>, no {output}."""
    def __init__(self, root):
        self.root = root

    def validate_and_get_fields(self, path):
        if not path.startswith(self.root):
            return None
        return {"version": 3}


class WriteApp(object):
    def __init__(self, nodes, root, published=()):
        self.nodes, self.template, self.published = nodes, Template(root), set(published)
        self.status_asked = []

    def get_all_write_nodes(self):
        return [n.name() for n in self.nodes]

    def get_node_render_template(self, node):
        return None if node.name() == "Write_broken" else self.template

    def get_node_publish_template(self, node):
        return "publish-template"

    def get_published_status(self, node):
        self.status_asked.append(node.name())
        return node.name() in self.published

    def get_colorspace(self, node):
        return "ACES - ACEScg"


class Item(object):
    def __init__(self, item_type, type_display, name):
        self.type, self.type_display, self.name = item_type, type_display, name
        self.properties = {}
        self.thumbnail = None

    def set_icon_from_path(self, path):
        pass

    def set_thumbnail_from_path(self, path):
        self.thumbnail = path


class Parent(object):
    def __init__(self):
        self.children = []

    def create_item(self, item_type, type_display, name):
        item = Item(item_type, type_display, name)
        self.children.append(item)
        return item


class Logger(object):
    def __init__(self):
        self.records = []

    def __getattr__(self, level):
        return lambda msg, *a, **k: self.records.append((level, msg))


def frame_sequences(folder):
    """publish2's util.get_frame_sequences, for %04d EXR sequences."""
    groups = {}
    for name in sorted(os.listdir(folder)):
        parts = name.split(".")
        if len(parts) == 3 and parts[1].isdigit():
            pattern = os.path.join(folder, "%s.%%0%dd.%s" % (parts[0], len(parts[1]), parts[2]))
            groups.setdefault(pattern, []).append(os.path.join(folder, name))
    return list(groups.items())


@pytest.fixture
def hooks(monkeypatch):
    st = types.SimpleNamespace(nodes={}, reads=[])
    nuke = types.ModuleType("nuke")
    nuke.toNode = lambda name: st.nodes.get(name)
    nuke.root = lambda: {"first_frame": Knob(1001), "last_frame": Knob(1003)}
    nuke.allNodes = lambda cls=None: list(st.reads) if cls == "Read" else list(st.nodes.values())
    sgtk = types.ModuleType("sgtk")

    class Base(object):
        def _get_item_info(self, path):
            video = path.endswith(".mov")
            return {"item_type": "file.video" if video else "file.image",
                    "type_display": "Movie File" if video else "Image File", "icon_path": "icon"}

    sgtk.get_hook_baseclass = lambda: Base
    sgtk.util = types.SimpleNamespace(ShotgunPath=types.SimpleNamespace(normalize=lambda p: p))
    fs = types.ModuleType("sgtk.util.filesystem")
    fs.ensure_folder_exists = lambda p: None
    for name, module in (("nuke", nuke), ("sgtk", sgtk), ("sgtk.util", types.ModuleType("sgtk.util")),
                         ("sgtk.util.filesystem", fs)):
        monkeypatch.setitem(sys.modules, name, module)

    def load(name):
        spec = importlib.util.spec_from_file_location("sx_" + name, os.path.join(HOOKS, name + ".py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    st.load = load
    return st


def collector(st, app):
    mod = st.load("collector")
    hook = mod.NukeSessionCollector()
    hook.logger = Logger()
    util = types.SimpleNamespace(
        get_frame_sequences=frame_sequences,
        get_publish_name=lambda path, sequence=False: os.path.basename(path) + (" [seq]" if sequence else ""))
    hook.parent = types.SimpleNamespace(util=util, engine=types.SimpleNamespace(apps={"tk-nuke-writenode": app}))
    return hook


def render(folder, name, frames=(1001, 1002, 1003)):
    os.makedirs(folder, exist_ok=True)
    for f in frames:
        open(os.path.join(folder, "%s.%04d.exr" % (name, f)), "w").close()
    return os.path.join(folder, name + ".%04d.exr")


def test_sequences_and_the_review_mov_are_collected(hooks, tmp_path):
    root = str(tmp_path)
    exr = render(os.path.join(root, "Output", "exr"), "S1_Comp_OS_v003")
    mov = os.path.join(root, "Output", "mov", "HD", "S1_comp_OS_v003.mov")
    os.makedirs(os.path.dirname(mov))
    open(mov, "w").close()
    hooks.nodes = {
        "Write_main": Node("Write_main", file=exr, sg_category="main", sg_output="main"),
        "Write_review": Node("Write_review", file=mov, sg_category="review", sg_output="review"),
    }
    app = WriteApp(list(hooks.nodes.values()), root)
    parent = Parent()
    collector(hooks, app).collect_sg_writenodes(parent)

    seq, movie = parent.children
    assert seq.type == "file.image.sequence" and seq.properties["path"] == exr
    assert len(seq.properties["sequence_paths"]) == 3 and seq.thumbnail.endswith(".1001.exr")
    assert seq.properties["sg_writenode_name"] == "Write_main"
    assert seq.properties["sg_writenode_category"] == "main"
    assert seq.properties["publish_name"].endswith("[seq]")
    assert movie.type == "file.video" and movie.properties["path"] == mov
    assert "sequence_paths" not in movie.properties
    assert movie.properties["publish_template"] == "publish-template"


def test_one_odd_node_does_not_stop_the_others(hooks, tmp_path):
    root = str(tmp_path)
    good = render(os.path.join(root, "Output", "exr"), "S1_Comp_OS_v003")
    hooks.nodes = {
        "Write_broken": Node("Write_broken", file=good),                   # no template
        "Write_moved": Node("Write_moved", file="/elsewhere/x.%04d.exr"),  # path edited by hand
        "Write_main": Node("Write_main", file=good, sg_category="main"),
    }
    hook = collector(hooks, WriteApp(list(hooks.nodes.values()), root))
    parent = Parent()
    hook.collect_sg_writenodes(parent)
    assert [c.properties["sg_writenode_name"] for c in parent.children] == ["Write_main"]
    warnings = [m for level, m in hook.logger.records if level == "warning"]
    assert any("Write_broken" in m for m in warnings) and any("Write_moved" in m for m in warnings)


def test_unrendered_nodes_cost_no_shotgrid_query_and_published_ones_are_skipped(hooks, tmp_path):
    root = str(tmp_path)
    done = render(os.path.join(root, "Output", "exr"), "S1_Comp_OS_v002")
    hooks.nodes = {
        "Write_new": Node("Write_new", file=os.path.join(root, "Output", "exr", "S1_Comp_OS_v004.%04d.exr")),
        "Write_done": Node("Write_done", file=done),
    }
    app = WriteApp(list(hooks.nodes.values()), root, published=["Write_done"])
    parent = Parent()
    collector(hooks, app).collect_sg_writenodes(parent)
    assert parent.children == [] and app.status_asked == ["Write_done"]


def test_script_dependencies_are_the_reads_sequence_patterns(hooks):
    hooks.reads = [
        Node("plate", "Read", file="/jobs/Plates/S1/S1.%04d.exr"),
        Node("plate_copy", "Read", file="/jobs/Plates/S1/S1.%04d.exr"),
        Node("hashes", "Read", file="/jobs/Output/exr/S1_Comp_OS_v002.####.exr"),
        Node("tcl", "Read", file="[value root.name]/x.%04d.exr"),
        Node("empty", "Read", file=""),
    ]
    mod = hooks.load("nuke_publish_script")
    assert mod._nuke_find_additional_script_dependencies() == [
        "/jobs/Plates/S1/S1.%04d.exr",
        "/jobs/Output/exr/S1_Comp_OS_v002.%04d.exr",
        "[value root.name]/x.1001.exr",  # Nuke's own resolution of a TCL path
    ]
