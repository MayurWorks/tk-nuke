# Copyright (c) 2026 SlateX
#
# CONFIDENTIAL AND PROPRIETARY
#
# This work is provided "AS IS" and subject to the Shotgun Pipeline Toolkit
# Source Code License included in this distribution package. See LICENSE.

"""
Opt-in timing of the studio's Open / Save work: ``SX_PROFILE=1``.

With it set, every Open and every Save prints one table to the terminal and
the Toolkit log: each step, its wall time, and the ShotGrid calls and disk
calls (scandir / listdir / stat, which glob and os.path use underneath) it
made on that thread. Background work prints one line when it finishes.

Without it every call here is a no-op apart from one environment lookup.
The counters patch shotgun_api3 and three ``os`` functions the first time a
profiled event runs, and only then.
"""

import contextlib
import os
import sys
import threading
import time

import sgtk

logger = sgtk.LogManager.get_logger(__name__)

ENV = "SX_PROFILE"


def enabled():
    return os.environ.get(ENV) == "1"


class Profiler(object):
    def __init__(self):
        self._local = threading.local()
        self._session = None
        self._installed = False
        self._install_lock = threading.Lock()

    # ------------------------------------------------------------- counting
    def count(self, kind, n=1):
        """Add to this thread's ``kind`` ("sg", "disk" or "exr") counter."""
        if enabled():
            setattr(self._local, kind, getattr(self._local, kind, 0) + n)

    def _counts(self):
        local = self._local
        return (getattr(local, "sg", 0), getattr(local, "disk", 0) + getattr(local, "exr", 0))

    def _install(self):
        """Count ShotGrid RPCs and disk calls, per thread."""
        with self._install_lock:
            if self._installed:
                return
            self._installed = True
            profiler = self

            def counting(real, kind):
                def wrapper(*args, **kwargs):
                    profiler.count(kind)
                    return real(*args, **kwargs)
                wrapper.__wrapped__ = real
                return wrapper

            try:
                from tank_vendor import shotgun_api3

                shotgun_api3.Shotgun._call_rpc = counting(shotgun_api3.Shotgun._call_rpc, "sg")
            except Exception:
                logger.debug("SX profile: ShotGrid calls are not counted", exc_info=True)
            for name in ("scandir", "listdir", "stat"):
                setattr(os, name, counting(getattr(os, name), "disk"))

    # --------------------------------------------------------------- timing
    def in_session(self):
        return self._session is not None

    @contextlib.contextmanager
    def session(self, label):
        """One table for everything timed until the outermost session ends.
        Nested sessions (the workfiles hook around Nuke's own callbacks)
        join the outer one."""
        if not enabled() or self._session is not None or not _is_main_thread():
            yield
            return
        self._install()
        self._session = {"label": label, "rows": [], "start": time.perf_counter(),
                         "counts": self._counts()}
        try:
            yield
        finally:
            session, self._session = self._session, None
            total = (time.perf_counter() - session["start"]) * 1000.0
            sg, disk = [b - a for a, b in zip(session["counts"], self._counts())]
            self._emit(_table(session["label"], session["rows"], total, sg, disk))

    @contextlib.contextmanager
    def span(self, name):
        """Time one step. Inside a session it is a row of that session's
        table; on its own (background work, a deferred apply) one line."""
        if not enabled():
            yield
            return
        self._install()
        before, start = self._counts(), time.perf_counter()
        try:
            yield
        finally:
            ms = (time.perf_counter() - start) * 1000.0
            sg, disk = [b - a for a, b in zip(before, self._counts())]
            where = "main" if _is_main_thread() else "bg"
            if self._session is not None and where == "main":
                self._session["rows"].append((name, ms, sg, disk))
            else:
                self._emit("SX profile [%s] %-38s %8.1f ms  sg %d  disk %d" % (where, name, ms, sg, disk))

    @staticmethod
    def _emit(text):
        logger.info(text)
        try:
            sys.stdout.write(text + "\n")
            sys.stdout.flush()
        except Exception:
            pass


def _is_main_thread():
    return threading.current_thread() is threading.main_thread()


def _table(label, rows, total, sg, disk):
    lines = ["SX profile: %s" % label,
             "  %-44s %9s %5s %5s" % ("step (main thread)", "ms", "sg", "disk")]
    for name, ms, row_sg, row_disk in rows:
        lines.append("  %-44s %9.1f %5d %5d" % (name[:44], ms, row_sg, row_disk))
    lines.append("  %-44s %9.1f %5d %5d" % ("total", total, sg, disk))
    return "\n".join(lines)


PROFILER = Profiler()
