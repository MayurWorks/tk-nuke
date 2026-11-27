"""The engine follows the script into its context on load / save - and does
nothing when the context is the one it already has (tk-core's change_context
restarts every app and rebuilds the menu even then)."""
import types

import pytest

from conftest import Context, Engine, Tk


@pytest.fixture
def tk_nuke(fake):
    import tk_nuke

    return tk_nuke


def event(kind, path):
    return types.SimpleNamespace(kind=kind, path=path, gui=True)


def test_same_context_no_change_and_no_new_toolkit_instance(fake, tk_nuke):
    tk = Tk("/jobs/storm")
    fake.engine = Engine(tk, Context("STRM_E3_0214"))
    tk_nuke._context_step(event("load", "/jobs/storm/Nuke/STRM_E3_0214_CMP_v003.nk"))
    tk_nuke._context_step(event("save", "/jobs/storm/Nuke/STRM_E3_0214_CMP_v004.nk"))
    assert fake.engine.changes == []
    assert fake.from_path == []  # the engine's own Toolkit instance, no sgtk_from_path
    assert len(tk.asked) == 2


def test_another_shot_changes_context_once(fake, tk_nuke):
    fake.engine = Engine(Tk("/jobs/storm"), Context("STRM_E3_0214"))
    tk_nuke._context_step(event("load", "/jobs/storm/Nuke/STRM_E3_0300_CMP_v001.nk"))
    assert fake.engine.changes == [Context("STRM_E3_0300")]


def test_a_script_of_another_project_gets_its_own_toolkit_instance(fake, tk_nuke):
    fake.engine = Engine(Tk("/jobs/storm"), Context("STRM_E3_0214"))
    fake.foreign_tk = Tk("/jobs/other")
    tk_nuke._context_step(event("load", "/jobs/other/Nuke/OTHR_0010_CMP_v001.nk"))
    assert fake.from_path == ["/jobs/other/Nuke/OTHR_0010_CMP_v001.nk"]
    assert fake.engine.changes == [Context("OTHR_0010")]


def test_a_folder_that_only_starts_like_the_project_is_not_it(fake, tk_nuke):
    fake.engine = Engine(Tk("/jobs/storm"), Context("STRM_E3_0214"))
    fake.foreign_tk = Tk("/jobs/storm_old")
    tk_nuke._context_step(event("load", "/jobs/storm_old/Nuke/STRM_E3_0214_CMP_v001.nk"))
    assert fake.from_path  # not mistaken for /jobs/storm


def test_switched_off_and_untitled_do_nothing(fake, tk_nuke):
    fake.engine = Engine(Tk("/jobs/storm"), Context("STRM_E3_0214"), auto=False)
    tk_nuke._context_step(event("load", "/jobs/storm/Nuke/STRM_E3_0300_CMP_v001.nk"))
    fake.engine.auto = True
    tk_nuke._context_step(event("load", ""))
    assert fake.engine.changes == []


def test_a_non_toolkit_script_disables_the_menu_instead_of_raising(fake, tk_nuke):
    fake.engine = None
    tk_nuke._context_step(event("load", "/tmp/scratch.nk"))
    assert any("Toolkit is disabled." in str(m) for m in fake.menus)


def test_the_dispatcher_runs_the_context_step_first(fake, tk_nuke):
    fake.engine = Engine(Tk("/jobs/storm"), Context("STRM_E3_0214"))
    order = []
    events = tk_nuke.get_script_events()
    real = fake.engine.change_context
    fake.engine.change_context = lambda c: (order.append("context"), real(c))
    events.subscribe("load", "app", lambda e: order.append("app"))
    fake.root.path = "/jobs/storm/Nuke/STRM_E3_0300_CMP_v001.nk"
    tk_nuke.sgtk_on_load_callback()
    assert order == ["context", "app"]
    tk_nuke.tank_ensure_callbacks_registered(fake.engine)
    tk_nuke.tank_ensure_callbacks_registered(fake.engine)
    assert len(fake.callbacks) == 3
