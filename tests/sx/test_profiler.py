"""SX_PROFILE=1: one table per Open / Save, nothing without it."""
import os


def test_off_by_default_and_patches_nothing(fake, monkeypatch, capsys):
    monkeypatch.delenv("SX_PROFILE", raising=False)
    from tk_nuke.profiler import Profiler

    real_stat = os.stat
    profiler = Profiler()
    with profiler.session("Open x.nk"):
        with profiler.span("step"):
            os.stat(".")
    assert os.stat is real_stat and capsys.readouterr().out == ""


def test_a_session_prints_one_table_with_each_step(fake, monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("SX_PROFILE", "1")
    for name in ("scandir", "listdir", "stat"):  # restored after the test
        monkeypatch.setattr(os, name, getattr(os, name))
    from tk_nuke.profiler import Profiler

    profiler = Profiler()
    with profiler.session("Open STRM_E3_0214_CMP_v003.nk"):
        with profiler.span("tk-nuke context load"):
            pass
        with profiler.span("tk-nuke-projectsettings load"):
            os.stat(str(tmp_path))
            os.listdir(str(tmp_path))
    out = capsys.readouterr().out
    assert out.count("SX profile: Open STRM_E3_0214_CMP_v003.nk") == 1
    lines = out.splitlines()
    row = [line for line in lines if "tk-nuke-projectsettings load" in line][0]
    assert row.split()[-1] == "2"  # disk calls of that step
    assert [line.split()[0] for line in lines[2:]] == ["tk-nuke", "tk-nuke-projectsettings", "total"]


def test_background_work_prints_one_line(fake, monkeypatch, capsys):
    import threading

    monkeypatch.setenv("SX_PROFILE", "1")
    for name in ("scandir", "listdir", "stat"):
        monkeypatch.setattr(os, name, getattr(os, name))
    from tk_nuke.profiler import Profiler

    profiler = Profiler()

    def work():
        with profiler.span("tk-nuke-projectsettings fetch"):
            profiler.count("sg", 3)
    thread = threading.Thread(target=work)
    thread.start()
    thread.join()
    out = capsys.readouterr().out
    assert "[bg] tk-nuke-projectsettings fetch" in out and "sg 3" in out
