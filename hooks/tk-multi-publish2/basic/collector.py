# Copyright (c) 2017 Shotgun Software Inc.
#
# CONFIDENTIAL AND PROPRIETARY
#
# This work is provided "AS IS" and subject to the Shotgun Pipeline Toolkit
# Source Code License included in this distribution package. See LICENSE.
# By accessing, using, copying or modifying this work you indicate your
# agreement to the Shotgun Pipeline Toolkit Source Code License. All rights
# not expressly granted therein are reserved by Shotgun Software Inc.

import os
import nuke
import sgtk

HookBaseClass = sgtk.get_hook_baseclass()

# A look up of node types to parameters for finding outputs to publish
_NUKE_OUTPUTS = {
    "Write": "file",
    "WriteGeo": "file",
}


class NukeSessionCollector(HookBaseClass):
    """
    Collector that operates on the current nuke/nukestudio session. Should
    inherit from the basic collector hook.
    """

    @property
    def settings(self):
        """
        Dictionary defining the settings that this collector expects to receive
        through the settings parameter in the process_current_session and
        process_file methods.

        A dictionary on the following form::

            {
                "Settings Name": {
                    "type": "settings_type",
                    "default": "default_value",
                    "description": "One line description of the setting"
            }

        The type string should be one of the data types that toolkit accepts as
        part of its environment configuration.
        """

        # grab any base class settings
        collector_settings = super().settings or {}

        # settings specific to this collector
        nuke_session_settings = {
            "Work Template": {
                "type": "template",
                "default": None,
                "description": "Template path for artist work files. Should "
                "correspond to a template defined in "
                "templates.yml. If configured, is made available"
                "to publish plugins via the collected item's "
                "properties. ",
            },
        }

        # update the base settings with these settings
        collector_settings.update(nuke_session_settings)

        return collector_settings

    def process_current_session(self, settings, parent_item):
        """
        Analyzes the current session open in Nuke/NukeStudio and parents a
        subtree of items under the parent_item passed in.

        :param dict settings: Configured settings for this collector
        :param parent_item: Root item instance
        """

        publisher = self.parent
        engine = publisher.engine

        if (hasattr(engine, "studio_enabled") and engine.studio_enabled) or (
            hasattr(engine, "hiero_enabled") and engine.hiero_enabled
        ):

            # running nuke studio or hiero
            self.collect_current_nukestudio_session(settings, parent_item)

            # since we're in NS, any additional collected outputs will be
            # parented under the root item
            project_item = parent_item
        else:
            # running nuke. ensure additional collected outputs are parented
            # under the session
            project_item = self.collect_current_nuke_session(
                settings, parent_item
            )

        # run node collection if not in hiero
        if hasattr(engine, "hiero_enabled") and not engine.hiero_enabled:
            self.collect_sg_writenodes(project_item)
            self.collect_node_outputs(project_item)

    def collect_current_nuke_session(self, settings, parent_item):
        """
        Analyzes the current session open in Nuke and parents a subtree of items
        under the parent_item passed in.

        :param dict settings: Configured settings for this collector
        :param parent_item: Root item instance
        """

        publisher = self.parent

        # get the current path
        path = _session_path()

        # determine the display name for the item
        if path:
            file_info = publisher.util.get_file_path_components(path)
            display_name = file_info["filename"]
        else:
            display_name = "Current Nuke Session"

        # create the session item for the publish hierarchy
        session_item = parent_item.create_item(
            "nuke.session", "Nuke Script", display_name
        )

        # get the icon path to display for this item
        icon_path = os.path.join(
            self.disk_location, os.pardir, "icons", "nuke.png"
        )
        session_item.set_icon_from_path(icon_path)

        # if a work template is defined, add it to the item properties so
        # that it can be used by attached publish plugins
        work_template_setting = settings.get("Work Template")
        if work_template_setting:
            work_template = publisher.engine.get_template_by_name(
                work_template_setting.value
            )

            # store the template on the item for use by publish plugins. we
            # can't evaluate the fields here because there's no guarantee the
            # current session path won't change once the item has been created.
            # the attached publish plugins will need to resolve the fields at
            # execution time.
            session_item.properties["work_template"] = work_template
            self.logger.debug("Work template defined for Nuke collection.")

        self.logger.info("Collected current Nuke script")
        return session_item

    def collect_current_nukestudio_session(self, settings, parent_item):
        """
        Analyzes the current session open in NukeStudio and parents a subtree of
        items under the parent_item passed in.

        :param dict settings: Configured settings for this collector
        :param parent_item: Root item instance
        """

        # import here since the hooks are imported into nuke and nukestudio.
        # hiero module is only available in later versions of nuke
        import hiero.core

        publisher = self.parent

        # go ahead and build the path to the icon for use by any projects
        icon_path = os.path.join(
            self.disk_location, os.pardir, "icons", "nukestudio.png"
        )

        if hiero.ui.activeSequence():
            active_project = hiero.ui.activeSequence().project()
        else:
            active_project = None

        # attempt to retrieve a configured work template. we can attach
        # it to the collected project items
        work_template_setting = settings.get("Work Template")
        work_template = None
        if work_template_setting:
            work_template = publisher.engine.get_template_by_name(
                work_template_setting.value
            )

        # FIXME: begin temporary workaround
        # we use different logic here only because we don't have proper support
        # for multi context workflows when templates are in play. So if we have
        # a work template configured, for now we'll only collect the current,
        # active document. Once we have proper multi context support, we can
        # remove this.
        if work_template:
            # same logic as the loop below but only processing the active doc
            if not active_project:
                return
            project_item = parent_item.create_item(
                "nukestudio.project",
                "NukeStudio Project",
                active_project.name(),
            )
            self.logger.info(
                "Collected Nuke Studio project: %s" % (active_project.name(),)
            )
            project_item.set_icon_from_path(icon_path)
            project_item.properties["project"] = active_project
            project_item.properties["work_template"] = work_template
            self.logger.debug(
                "Work template defined for NukeStudio collection."
            )
            return
        # FIXME: end temporary workaround

        for project in hiero.core.projects():

            # create the session item for the publish hierarchy
            project_item = parent_item.create_item(
                "nukestudio.project", "NukeStudio Project", project.name()
            )
            project_item.set_icon_from_path(icon_path)

            # add the project object to the properties so that the publish
            # plugins know which open project to associate with this item
            project_item.properties["project"] = project

            self.logger.info(
                "Collected Nuke Studio project: %s" % (project.name(),)
            )

            # enable the active project and expand it. other projects are
            # collapsed and disabled.
            if active_project and active_project.guid() == project.guid():
                project_item.expanded = True
                project_item.checked = True
            elif active_project:
                # there is an active project, but this isn't it. collapse and
                # disable this item
                project_item.expanded = False
                project_item.checked = False

            # store the template on the item for use by publish plugins. we
            # can't evaluate the fields here because there's no guarantee the
            # current session path won't change once the item has been created.
            # the attached publish plugins will need to resolve the fields at
            # execution time.
            if work_template:
                project_item.properties["work_template"] = work_template
                self.logger.debug(
                    "Work template defined for NukeStudio collection."
                )

    def collect_node_outputs(self, parent_item):
        """
        Scan known output node types in the session and see if they reference
        files that have been written to disk.

        :param parent_item: The parent item for any nodes collected
        """

        # Write nodes managed by tk-nuke-writenode are collected, with full
        # metadata and its published-status check, by collect_sg_writenodes().
        # They are plain "Write" nodes now, so without this skip they were
        # ALSO collected here as a second, bare item for the same render
        # (confirmed on a live run) - which shows up as a duplicate entry
        # in the publish UI and bypasses the already-published check.
        managed_write_nodes = set()
        sg_writenode_app = self.parent.engine.apps.get("tk-nuke-writenode")
        if sg_writenode_app:
            managed_write_nodes = set(sg_writenode_app.get_all_write_nodes())

        # iterate over all the known output types
        for node_type in _NUKE_OUTPUTS:

            # get all the instances of the node type
            all_nodes_of_type = [
                n for n in nuke.allNodes() if n.Class() == node_type
            ]

            # iterate over each instance
            for node in all_nodes_of_type:

                if node.name() in managed_write_nodes:
                    continue

                param_name = _NUKE_OUTPUTS[node_type]

                # evaluate the output path parameter which may include frame
                # expressions/format
                file_path = node[param_name].evaluate()

                if not file_path or not os.path.exists(file_path):
                    # no file or file does not exist, nothing to do
                    continue

                self.logger.info(
                    "Processing %s node: %s" % (node_type, node.name())
                )

                # file exists, let the basic collector handle it
                item = super()._collect_file(
                    parent_item, file_path, frame_sequence=True
                )

                # the item has been created. update the display name to include
                # the nuke node to make it clear to the user how it was
                # collected within the current session.
                item.name = "%s (%s)" % (item.name, node.name())

    def collect_sg_writenodes(self, parent_item):
        """
        Collect any rendered sg write nodes in the session.

        :param parent_item:  The parent item for any sg write nodes collected
        """

        publisher = self.parent
        engine = publisher.engine

        sg_writenode_app = engine.apps.get("tk-nuke-writenode")
        if not sg_writenode_app:
            self.logger.debug(
                "The tk-nuke-writenode app is not installed. "
                "Will not attempt to collect those nodes."
            )
            return

        first_frame = int(nuke.root()["first_frame"].value())
        last_frame = int(nuke.root()["last_frame"].value())

        for name in sg_writenode_app.get_all_write_nodes():
            node = nuke.toNode(name)
            if node is None:
                continue
            # one odd node (path edited by hand, template gone) must not stop
            # the other renders from being collected
            try:
                self._collect_sg_writenode(
                    parent_item, sg_writenode_app, node, first_frame, last_frame
                )
            except Exception as exc:
                self.logger.warning(
                    "Write node %s was not collected: %s" % (name, exc)
                )

    def _collect_sg_writenode(
        self, parent_item, sg_writenode_app, node, first_frame, last_frame
    ):
        """One rendered, unpublished pipeline write node -> one item: an
        image sequence, or a single file (the review category's MOV)."""
        publisher = self.parent
        render_path = node["file"].value()
        if not render_path:
            return

        render_template = sg_writenode_app.get_node_render_template(node)
        publish_template = sg_writenode_app.get_node_publish_template(node)
        if render_template is None:
            self.logger.warning(
                "Write node %s has no render template; not collected."
                % node.name()
            )
            return

        render_path_fields = render_template.validate_and_get_fields(render_path)
        if render_path_fields is None:
            self.logger.warning(
                "Write node %s renders to %s, which is not where the pipeline "
                "puts its renders (was the path edited by hand?); not collected."
                % (node.name(), render_path)
            )
            return

        is_sequence = "%" in render_path or "#" in render_path
        if is_sequence:
            sequence_files = self._rendered_frames(render_path)
        else:
            sequence_files = (
                [render_path] if os.path.isfile(render_path) else []
            )
        if not sequence_files:
            # nothing rendered yet
            return

        if sg_writenode_app.get_published_status(node):
            return

        item_info = super(NukeSessionCollector, self)._get_item_info(
            render_path
        )
        if is_sequence:
            item_type = "%s.sequence" % (item_info["item_type"],)
            type_display = "%s Sequence" % (item_info["type_display"],)
        else:
            item_type = item_info["item_type"]
            type_display = item_info["type_display"]

        # the render path may carry no output part (the studio's
        # Output/exr/<Shot>_<Step>_OS_v###.####.exr does not): then the output
        # is what the write node says it is
        output_name = render_path_fields.get("output")
        if not output_name:
            output_knob = node.knob("sg_output")
            output_name = output_knob.value() if output_knob else node.name()

        display_name = "%s (%s)" % (output_name, node.name())
        item = parent_item.create_item(item_type, type_display, display_name)
        item.set_icon_from_path(item_info["icon_path"])

        if is_sequence:
            # an image: the frame is the thumbnail
            item.set_thumbnail_from_path(sequence_files[0])
            item.thumbnail_enabled = False

        item.properties["path"] = render_path
        if is_sequence:
            item.properties["sequence_paths"] = sequence_files
        item.properties["publish_name"] = publisher.util.get_publish_name(
            render_path, sequence=is_sequence
        )
        item.properties["publish_version"] = render_path_fields.get("version")
        item.properties["publish_template"] = publish_template
        item.properties["work_template"] = render_template
        item.properties["colorspace"] = sg_writenode_app.get_colorspace(node)
        item.properties["first_frame"] = first_frame
        item.properties["last_frame"] = last_frame
        item.properties["sg_writenode"] = node
        # name too: nuke.toNode gives a new wrapper each call, so code that
        # looks for "the item of this node" compares names
        item.properties["sg_writenode_name"] = node.name()
        item.properties["sg_writenode_output"] = output_name
        # main / prerender / review: what Submit for Review ticks by default
        category_knob = node.knob("sg_category") or node.knob("category")
        item.properties["sg_writenode_category"] = (
            category_knob.value() if category_knob else None
        )

        # we have a publish template so disable context change. This is a
        # temporary measure until the publisher handles context switching
        # natively.
        item.context_change_allowed = False

        self.logger.info("Collected file: %s" % (render_path,))
        return item

    def _rendered_frames(self, render_path):
        """The frame files on disk of the sequence ``render_path`` (a %04d /
        #### pattern), in frame order; [] when none."""
        render_path = render_path.replace(os.sep, "/")
        for pattern, files in self.parent.util.get_frame_sequences(
            os.path.dirname(render_path)
        ):
            if pattern.replace(os.sep, "/") == render_path:
                return sorted(f.replace(os.sep, "/") for f in files)
        return []

    def _get_node_colorspace(self, node):
        """
        Get the colorspace for the specified nuke node

        :param node:    The nuke node to find the colorspace for
        :returns:       The string representing the colorspace for the node
        """
        cs_knob = node.knob("colorspace")
        if not cs_knob:
            return

        cs = cs_knob.value()
        # handle default value where cs would be something like: 'default (linear)'
        if cs.startswith("default (") and cs.endswith(")"):
            cs = cs[9:-1]
        return cs


def _session_path():
    """
    Return the path to the current session
    :return:
    """
    root_name = nuke.root().name()
    return None if root_name == "Root" else root_name
