# Copyright (c) 2015 Shotgun Software Inc.
#
# CONFIDENTIAL AND PROPRIETARY
#
# This work is provided "AS IS" and subject to the Shotgun Pipeline Toolkit
# Source Code License included in this distribution package. See LICENSE.
# By accessing, using, copying or modifying this work you indicate your
# agreement to the Shotgun Pipeline Toolkit Source Code License. All rights
# not expressly granted therein are reserved by Shotgun Software Inc.

"""
Callbacks to manage the engine when a new file is loaded in tank.

Please note that this module is imported  during Nuke's setup
phase to handle automatic context switching. At this point, QT is
not necessarily fully initialized. Therefore, any modules that require
QT to be imported should be placed in the tk_nuke_qt module instead
in order to avoid import errors at startup and context switch.
"""

import os
import nuke
import sgtk
import sys
import traceback

from .menu_generation import (
    NukeMenuGenerator,
    HieroMenuGenerator,
    NukeStudioMenuGenerator,
)

from .context import ClassicStudioContextSwitcher, PluginStudioContextSwitcher  # noqa
from .script_events import ScriptEvents
from . import profiler  # noqa: F401  (engine.profiler)

logger = sgtk.LogManager.get_logger(__name__)


def __show_tank_disabled_message(details):
    """
    Message when user clicks the tank is disabled menu
    """
    msg = (
        "PTR integration is currently disabled because the file you "
        "have opened is not recognized. PTR cannot "
        "determine which Context the currently open file belongs to. "
        "In order to enable the PTR functionality, try opening another "
        "file. <br><br><i>Details:</i> %s" % details
    )
    nuke.message(msg)


def __create_tank_disabled_menu(details):
    """
    Creates a std "disabled" shotgun menu
    """
    if nuke.env.get("gui"):
        nuke_menu = nuke.menu("Nuke")
        sg_menu = nuke_menu.addMenu("Flow Production Tracking")
        sg_menu.clearMenu()
        cmd = lambda d=details: __show_tank_disabled_message(d)
        sg_menu.addCommand("Toolkit is disabled.", cmd)
    else:
        msg = "The Flow Production Tracking is disabled: %s" % details
        logger.error(msg)
        nuke.error(msg)


def __create_tank_error_menu():
    """
    Creates a std "error" tank menu and grabs the current context.
    Make sure that this is called from inside an except clause.
    """
    exc_type, exc_value, exc_traceback = sys.exc_info()
    message = ""
    message += "PTR encountered a problem starting the Engine. "
    message += "Please contact us via %s\n\n" % sgtk.support_url
    message += "Exception: %s - %s\n" % (exc_type, exc_value)
    message += "Traceback (most recent call last):\n"
    message += "\n".join(traceback.format_tb(exc_traceback))

    if nuke.env.get("gui"):
        nuke_menu = nuke.menu("Nuke")
        sg_menu = nuke_menu.addMenu("Flow Production Tracking")
        sg_menu.clearMenu()

        def cmd(m=message):
            nuke.message(m)

        sg_menu.addCommand("[PTR Error - Click for details]", cmd)
    else:
        msg = "The Flow Production Tracking caught an error: %s" % message
        logger.error(msg)
        nuke.error(msg)


def __engine_refresh(new_context):
    """
    Checks if the nuke engine should be created or just have the context changed.
    If an engine is already started then we just need to change context,
    else we need to start the engine.
    """

    engine_name = os.environ.get("TANK_NUKE_ENGINE_INIT_NAME")

    curr_engine = sgtk.platform.current_engine()
    if curr_engine:
        # If we already have an engine, we can just tell it to change contexts
        curr_engine.change_context(new_context)
    else:
        # try to create new engine
        try:
            logger.debug(
                "Starting new engine: %s, %s, %s"
                % (engine_name, new_context.sgtk, new_context)
            )
            sgtk.platform.start_engine(engine_name, new_context.sgtk, new_context)
        except sgtk.TankEngineInitError as e:
            # context was not sufficient! - disable tank!
            logger.exception("Engine could not be started.")
            __create_tank_disabled_menu(e)


def _tk_for(path, engine):
    """The running engine's Toolkit instance when ``path`` is inside one of
    its project roots (no new Tank instance, no config re-read), otherwise
    ``sgtk_from_path`` - the file may belong to another project."""
    if engine is not None:
        tk = engine.sgtk
        target = os.path.normcase(os.path.normpath(path))
        for root in (getattr(tk, "roots", None) or {}).values():
            root = os.path.normcase(os.path.normpath(root or ""))
            if root and root != os.sep and target.startswith(root + os.sep):
                return tk
    return sgtk.sgtk_from_path(path)


def _context_step(event):
    """
    Follow the script into its context on load and save.

    The context comes from the script path and Toolkit's local path cache
    (no ShotGrid round trip). When it is the context the engine already
    has - workfiles2 switched before it opened or saved - nothing happens:
    tk-core's change_context restarts every app and rebuilds the menu even
    for the same context, which was most of the time an Open or Save took.

    Errors never reach Nuke: the Toolkit menu shows them instead.
    """
    file_name = event.path
    if not file_name:
        return  # new / untitled script: nothing to follow
    engine = sgtk.platform.current_engine()
    if engine is not None and not engine.get_setting("automatic_context_switch"):
        return
    try:
        try:
            tk = _tk_for(file_name, engine)
        except sgtk.TankError as e:
            logger.debug("No tk instance associated with '%s': %s" % (file_name, e))
            # The current file does not belong to any known Toolkit project,
            # check if the 'allow_keep_context_from_project' engine setting is
            # enabled to see if we should keep the Project context
            if (
                event.kind == "load"
                and engine is not None
                and engine.get_setting("allow_keep_context_from_project")
                and engine.context.project
            ):
                cur_project = engine.context.project
                tk = sgtk.sgtk_from_entity("Project", cur_project["id"])
                proj_ctx = tk.context_from_entity("Project", cur_project["id"])
                if proj_ctx != engine.context:
                    __engine_refresh(proj_ctx)
                return
            __create_tank_disabled_menu(e)
            return

        curr_ctx = engine.context if engine is not None else None
        new_ctx = tk.context_from_path(file_name, curr_ctx)
        if engine is not None and new_ctx == curr_ctx:
            logger.debug("Context of '%s' is the current one, no context change" % file_name)
            return
        logger.debug("Context of '%s': %r (was %r)" % (file_name, new_ctx, curr_ctx))
        __engine_refresh(new_ctx)
    except Exception:
        logger.exception("An exception was raised following the script's context (%s)." % event.kind)
        __create_tank_error_menu()


_SCRIPT_EVENTS = ScriptEvents(context_step=_context_step)


def get_script_events():
    """The session's single load / save dispatcher (see script_events.py)."""
    return _SCRIPT_EVENTS


def sgtk_on_load_callback():
    """
    Everything that runs when a script is loaded: the context step, then
    every app subscribed to "load". Nuke calls it through the dispatcher's
    onScriptLoad; the plugin bootstrap calls it for the script that was
    loaded before the engine was up.
    """
    _SCRIPT_EVENTS.on_load()


def tank_ensure_callbacks_registered(engine=None):
    """
    Make sure the one onScriptLoad / onScriptSave pair is registered with
    Nuke. Idempotent, and kept for every engine setting: the apps' load /
    save work goes through it too. Whether the context follows the script
    is decided at each event (automatic_context_switch).

    The OnScriptLoad callback only fires when a script is opened into an
    empty session; opening into a session that holds a script makes Nuke
    start a new process instead.
    """
    _SCRIPT_EVENTS.register()
