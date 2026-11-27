"""The single load / save dispatcher (python/tk_nuke/script_events.py)."""
import pytest

from conftest import Node


@pytest.fixture
def events(fake):
    from tk_nuke import script_events

    fake.module = script_events
    return script_events.ScriptEvents()


def test_registers_one_load_one_save_one_close_callback_once(fake, events):
    events.register()
    events.register()
    assert sorted(kind for kind, _ in fake.callbacks) == ["OnScriptClose", "OnScriptLoad", "OnScriptSave"]


def test_subscribers_run_in_order_with_the_event(fake, events):
    ran = []
    events.subscribe("load", "b", lambda e: ran.append(("b", e.kind, e.path)), order=50)
    events.subscribe("load", "a", lambda e: ran.append(("a", e.kind, e.path)), order=10)
    fake.root.path = "/jobs/x_CMP_v003.nk"
    events.on_load()
    assert ran == [("a", "load", "/jobs/x_CMP_v003.nk"), ("b", "load", "/jobs/x_CMP_v003.nk")]


def test_a_failing_subscriber_is_logged_once_and_the_others_still_run(fake, events):
    ran = []

    def boom(event):
        raise RuntimeError("ShotGrid down")

    events.subscribe("load", "bad", boom, order=10)
    events.subscribe("load", "good", lambda e: ran.append(e.kind), order=20)
    events.on_load()
    events.on_load()
    warnings = [m for level, m in fake.log.records if level == "warning"]
    assert ran == ["load", "load"]
    assert len(warnings) == 1 and "ShotGrid down" in warnings[0] and "Traceback" in warnings[0]


def test_a_scripted_save_runs_the_save_subscribers_once(fake, events):
    """workfiles2 save hook + Nuke's onScriptSave for the same write = one run,
    with the Save As target."""
    ran = []
    events.subscribe("save", "w", lambda e: ran.append((e.path, e.reason)))
    fake.root.path = "/jobs/x_CMP_v003.nk"
    with events.saving("/jobs/x_CMP_v004.nk"):
        fake.root.path = "/jobs/x_CMP_v004.nk"  # Nuke names the script, then runs onScriptSave
        events.on_save()
    assert ran == [("/jobs/x_CMP_v004.nk", "workfiles")]
    events.on_save()  # a later Ctrl+S from Nuke's menu
    assert ran[-1] == ("/jobs/x_CMP_v004.nk", "nuke") and len(ran) == 2


def test_a_failed_save_does_not_swallow_the_next_one(fake, events):
    ran = []
    events.subscribe("save", "w", lambda e: ran.append(e.reason))
    with pytest.raises(IOError):
        with events.saving("/jobs/a.nk"):
            raise IOError("disk full")
    events.on_save()
    assert ran == ["workfiles", "nuke"]


def test_an_event_inside_the_same_kind_is_not_dispatched_again(fake, events):
    """Re-entrancy guard: a save subscriber that saves does not recurse."""
    ran = []

    def saves_again(event):
        ran.append(event.reason)
        events.on_save()

    events.subscribe("save", "w", saves_again)
    events.on_save()
    assert ran == ["nuke"]


def test_subscribing_again_replaces_and_a_stale_unsubscribe_keeps_the_new_one(fake, events):
    old, new = (lambda e: None), (lambda e: None)
    events.subscribe("load", "app", old)
    events.subscribe("load", "app", new)
    events.unsubscribe("load", "app", old)  # the old app instance is destroyed last
    assert events.subscribers("load") == ["app"]
    events.unsubscribe("load", "app", new)
    assert events.subscribers("load") == []


def test_the_graph_is_walked_once_per_node_class_per_event(fake, events):
    fake.nodes = [Node("ModifyMetaData", "createTemplatePlaceholder"), Node("Grade", "Grade1")]
    seen = []
    events.subscribe("load", "a", lambda e: seen.append(e.has_node("ModifyMetaData", "createTemplate")), order=1)
    events.subscribe("load", "b", lambda e: seen.append(e.has_node("ModifyMetaData", "ShotGridWrite")), order=2)
    events.on_load()
    assert seen == [True, False] and fake.walks == ["ModifyMetaData"]


def test_a_subscriber_that_changes_the_graph_makes_the_next_ones_look_again(fake, events):
    seen = []

    def converts(event):
        event.has_node("ModifyMetaData")
        fake.nodes.append(Node("ModifyMetaData", "ShotGridWriteNodePlaceholder1"))
        event.invalidate()

    events.subscribe("load", "template", converts, order=1)
    events.subscribe("load", "writes", lambda e: seen.append(e.has_node("ModifyMetaData", "ShotGrid")), order=2)
    events.on_load()
    assert seen == [True]


def test_headless_is_flagged_for_the_subscribers(fake, events):
    seen = []
    events.subscribe("load", "a", lambda e: seen.append(e.gui))
    fake.nuke.env["gui"] = False
    events.on_load()
    assert seen == [False]


def test_close_runs_close_subscribers_and_no_context_step(fake):
    from tk_nuke import script_events

    steps, closed = [], []
    events = script_events.ScriptEvents(context_step=lambda e: steps.append(e.kind))
    events.subscribe("close", "a", lambda e: closed.append(e.kind))
    events.on_close()
    events.on_load()
    assert closed == ["close"] and steps == ["load"]
