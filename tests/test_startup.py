# Copyright (c) 2013 Shotgun Software Inc.
#
# CONFIDENTIAL AND PROPRIETARY
#
# This work is provided "AS IS" and subject to the Shotgun Pipeline Toolkit
# Source Code License included in this distribution package. See LICENSE.
# By accessing, using, copying or modifying this work you indicate your
# agreement to the Shotgun Pipeline Toolkit Source Code License. All rights
# not expressly granted therein are reserved by Shotgun Software Inc.

from __future__ import with_statement
from __future__ import print_function
import os
import sys

from tank_test.tank_test_base import TankTestBase
from tank_test.tank_test_base import setUpModule  # noqa
from tank_vendor import six

import sgtk

import mock
import contextlib


repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
print("tk-nuke repository root found at %s." % repo_root)


class TestStartup(TankTestBase):
    """
    Tests the startup logic for Nuke.
    """

    # Mocked folder hierarchies: the Nuke releases this engine supports
    # (VERSION_OLDEST_COMPATIBLE in startup.py is 14.0v1; 15.2v1 is the
    # studio's) and one below it, which must not be offered.
    _mac_mock_hierarchy = {
        "Applications": {
            "Nuke16.0v1": [
                "Hiero16.0v1.app",
                "HieroPlayer16.0v1.app",
                "Nuke16.0v1 Non-commercial.app",
                "Nuke16.0v1.app",
                "NukeAssist16.0v1.app",
                "NukeStudio16.0v1 Non-commercial.app",
                "NukeStudio16.0v1.app",
                "NukeX16.0v1 Non-commercial.app",
                "NukeX16.0v1.app",
            ],
            "Nuke15.2v1": [
                "Hiero15.2v1.app",
                "HieroPlayer15.2v1.app",
                "Nuke15.2v1 Non-commercial.app",
                "Nuke15.2v1.app",
                "NukeAssist15.2v1.app",
                "NukeStudio15.2v1 Non-commercial.app",
                "NukeStudio15.2v1.app",
                "NukeX15.2v1 Non-commercial.app",
                "NukeX15.2v1.app",
            ],
            "Nuke14.0v1": [
                "Hiero14.0v1.app",
                "HieroPlayer14.0v1.app",
                "Nuke14.0v1 Non-commercial.app",
                "Nuke14.0v1.app",
                "NukeAssist14.0v1.app",
                "NukeStudio14.0v1 Non-commercial.app",
                "NukeStudio14.0v1.app",
                "NukeX14.0v1 Non-commercial.app",
                "NukeX14.0v1.app",
            ],
            "Nuke13.2v9": [
                "Hiero13.2v9.app",
                "HieroPlayer13.2v9.app",
                "Nuke13.2v9 Non-commercial.app",
                "Nuke13.2v9.app",
                "NukeAssist13.2v9.app",
                "NukeStudio13.2v9 Non-commercial.app",
                "NukeStudio13.2v9.app",
                "NukeX13.2v9 Non-commercial.app",
                "NukeX13.2v9.app",
            ],
        }
    }

    # Mocked folder hierarchy for Windows.
    _windows_mock_hiearchy = {
        "C:\\": {
            "Program Files": {
                "Nuke16.0v1": ["Nuke16.0.exe"],
                "Nuke15.2v1": ["Nuke15.2.exe"],
                "Nuke14.0v1": ["Nuke14.0.exe"],
                "Nuke13.2v9": ["Nuke13.2.exe"],
            }
        }
    }

    # Mocked folder hierarchy for Linux.
    _linux_mock_hierarchy = {
        "usr": {
            "local": {
                "Nuke16.0v1": ["Nuke16.0"],
                "Nuke15.2v1": ["Nuke15.2"],
                "Nuke14.0v1": ["Nuke14.0"],
                "Nuke13.2v9": ["Nuke13.2"],
            }
        }
    }

    def setUp(self):
        """
        Prepares the environment for unit tests.
        """
        super(TestStartup, self).setUp()

        # Add an environment variable that will allow the Toolkit environment to pick up the
        # engine's code.
        patch = mock.patch.dict("os.environ", {"TK_NUKE_REPO_ROOT": repo_root})
        self.addCleanup(patch.stop)
        patch.start()

        # Setup the fixture. This will take the configuration at fixtures/config inside this
        # repo.
        self.setup_fixtures()

        # Update the mocked hierarchy to contain the user folder on Linux.
        if sgtk.util.is_linux():
            full_path = os.path.expanduser("~")
            current_folder = self._linux_mock_hierarchy
            for t in self._recursive_split(full_path):
                current_folder[t] = {}
                current_folder = current_folder[t]
            current_folder.update(self._linux_mock_hierarchy["usr"]["local"])

        # clear any pre existing nuke startup environment variables
        os.environ.pop("NUKE_PATH", None)
        os.environ.pop("HIERO_PLUGIN_PATH", None)

    def _recursive_split(self, path):
        """
        Splits a path into several tokens such as there is no / in the tokens and no empty
        strings.
        """
        if path == "/":
            return []
        elif path.endswith(":\\"):
            return [path]
        else:
            directory, basename = os.path.split(path)
            return self._recursive_split(directory) + [basename]

    def _glob_wrapper39(self, directory, *args):  # (dironly) on 3.9, (dir_fd, dironly) on 3.10+
        """
        This is a mocked implementation of glob._iterdir for Python >= 3.9.
        This method fakes a folder hierarchy.
        """
        tokens = self._recursive_split(directory)
        # Start at the root of the mocked file system
        current_depth = self._get_os_neutral_hierarchy()
        for t in tokens:
            # Unit test should not be asking for folders outside of the DCC hierarchy.
            self.assertIn(t, current_depth)
            # Remember where we are in the current hierarchy.
            current_depth = current_depth[t]
        current_depth_gen = (file for file in current_depth)

        # We've reached the folder we wanted, build a list.
        # We're using dicts for intermediary folders and lists for leaf folders so iterate
        # on the items to get all the names.
        return current_depth_gen

    def _fake_glob(self, pattern, *args, **kwargs):
        """glob.glob over the mocked folder hierarchy: dicts are folders,
        lists hold the files of a leaf folder."""
        import fnmatch

        tokens = self._recursive_split(pattern)
        found = [([], self._get_os_neutral_hierarchy())]
        for token in tokens:
            matches = []
            for parts, node in found:
                if not isinstance(node, (dict, list)):
                    continue
                for name in node:
                    if fnmatch.fnmatchcase(name, token):
                        child = node[name] if isinstance(node, dict) else None
                        matches.append((parts + [name], child))
            found = matches
        return [os.path.join(os.sep if pattern.startswith(os.sep) else "", *parts)
                for parts, _node in found]

    def _glob_wrapper(self, directory, dironly):
        """
        This is a mocked implementation of glob._iterdir.
        This method fakes a folder hierarchy.
        """

        tokens = self._recursive_split(directory)
        # Start at the root of the mocked file system
        current_depth = self._get_os_neutral_hierarchy()
        # Ensure we are getting back the right variations.

        for t in tokens:
            # Unit test should not be asking for folders outside of the DCC hierarchy.
            self.assertIn(t, current_depth)
            # Remember where we are in the current hierarchy.
            current_depth = current_depth[t]

        # We've reached the folder we wanted, build a list.
        # We're using dicts for intermediary folders and lists for leaf folders so iterate
        # on the items to get all the names.
        return iter(current_depth)

    def _os_listdir_wrapper(self, directory):
        """
        This is a mocked implementation of os.listdir.
        This method fakes a folder hierarchy.
        """
        # The output from glob_wrapper for the purposes of this test
        # is the same as os.listdir
        return list(self._glob_wrapper(directory, False))

    def test_nuke16(self):
        """
        Ensures we are returning the right variants for Nuke 16.
        """
        self._test_nuke(
            ["Nuke 16.0v1", "NukeX 16.0v1", "NukeStudio 16.0v1", "NukeAssist 16.0v1"],
            "16.0v1",
        )

    def test_nuke15_2(self):
        """
        Ensures we are returning the right variants for Nuke 15.2 (the studio's).
        """
        self._test_nuke(
            ["Nuke 15.2v1", "NukeX 15.2v1", "NukeStudio 15.2v1", "NukeAssist 15.2v1"],
            "15.2v1",
        )

    def test_nuke14(self):
        """
        Ensures the oldest compatible release (14.0v1) is offered.
        """
        self._test_nuke(
            ["Nuke 14.0v1", "NukeX 14.0v1", "NukeStudio 14.0v1", "NukeAssist 14.0v1"],
            "14.0v1",
        )

    def test_nuke13(self):
        """
        Ensures releases older than VERSION_OLDEST_COMPATIBLE are not returned.
        """
        self._test_nuke([], "13.2v9")

    @contextlib.contextmanager
    def _mock_folder_listing(self):
        """
        Mocks folder listing so that the startup code can be unit tested even on machines that
        don't have Nuke installed.
        """
        # When this environment variable is set, do not mock folders and rely on the real
        # filesystem data. This is useful when adding support for a new version of Nuke.
        if "TK_NO_FOLDER_MOCKING" not in os.environ:
            # In Python 3 glob doesn't use os.listdir to help iterate over the folders
            # It uses it's own _iterdir method, which still produces the same output.

            if sys.version_info[0:2] >= (3, 9):
                # glob's private helpers change between Python versions
                # (3.10 added dir_fd, 3.11+ reworked _glob0), so the launcher's
                # glob.glob itself is faked over the mocked hierarchy
                with mock.patch("glob.glob", side_effect=self._fake_glob):
                    yield

            elif six.PY3:
                with mock.patch("glob._iterdir", wraps=self._glob_wrapper):
                    yield

            else:
                with mock.patch("os.listdir", wraps=self._os_listdir_wrapper):
                    yield
        else:
            yield

    @classmethod
    def _get_os_neutral_hierarchy(cls):
        """
        Returns the correct hierarchy associated with the currently running OS.
        """
        # This will be used to feed our mocked os.listdir so that we can unit tests the launcher
        # even if DCCs are not installed locally.
        if sgtk.util.is_windows():
            return cls._windows_mock_hiearchy
        elif sgtk.util.is_linux():
            return cls._linux_mock_hierarchy
        elif sgtk.util.is_macos():
            return cls._mac_mock_hierarchy

    def _get_plugin_environment(
        self,
        dcc_path,
    ):
        """
        Returns the expected environment variables dictionary for a plugin.
        """
        expected = {
            "SHOTGUN_ENGINE": "tk-nuke",
            "SHOTGUN_PIPELINE_CONFIGURATION_ID": str(self.sg_pc_entity["id"]),
            "SHOTGUN_SITE": sgtk.util.shotgun.get_associated_sg_base_url(),
            dcc_path: os.path.join(repo_root, "plugins", "basic"),
        }
        return expected

    def _get_classic_environment(self, dcc_path):
        """
        Returns the expected environment variables dictionary for a Toolkit classic launch.
        """
        expected = {
            "TANK_CONTEXT": sgtk.context.create_empty(self.tk).serialize(),
            "TANK_ENGINE": "tk-nuke-classic",
            dcc_path: os.path.join(repo_root, "classic_startup"),
        }
        return expected

    def _get_hiero_environment(self, is_classic=True):
        """
        Returns the expected environment variables dictionary for Hiero or Nuke Studio
        """
        if is_classic:
            env = self._get_classic_environment("HIERO_PLUGIN_PATH")
        else:
            env = self._get_plugin_environment("HIERO_PLUGIN_PATH")
        return env

    def _get_nuke_environment(self, is_classic=True):
        """
        Returns the expected environment variables dictionary for Nuke
        """
        if is_classic:
            env = self._get_classic_environment("NUKE_PATH")
        else:
            env = self._get_plugin_environment("NUKE_PATH")
        return env

    def _get_engine_configurations(self):
        """
        Returns the different engine instance name and whether they are using Toolkit Classic or not
        from the fixture.
        """
        return [("tk-nuke", False), ("tk-nuke-classic", True)]

    def test_nuke_studio(self):
        """
        Ensures Nuke Studio LaunchInformation is correct.
        """
        for engine_instance, is_classic in self._get_engine_configurations():
            self._test_launch_information(
                engine_instance,
                "NukeStudio.app",
                "",
                None,
                self._get_hiero_environment(is_classic=is_classic),
            )

            self._test_launch_information(
                engine_instance,
                "Nuke.exe",
                "--studio",
                None,
                self._get_hiero_environment(is_classic=is_classic),
            )

    def test_nuke(self):
        """
        Ensures Nuke LaunchInformation is correct.
        """
        for engine_instance, is_classic in self._get_engine_configurations():

            self._test_launch_information(
                engine_instance,
                "Nuke.app",
                "",
                "/file/to/open",
                self._get_nuke_environment(is_classic=is_classic),
            )

            self._test_launch_information(
                engine_instance,
                "Nuke.exe",
                "",
                "/file/to/open",
                self._get_nuke_environment(is_classic=is_classic),
            )

    def test_nukex(self):
        """
        Ensures NukeX LaunchInformation is correct.
        """
        for engine_instance, is_classic in self._get_engine_configurations():

            self._test_launch_information(
                engine_instance,
                "NukeX.app",
                "",
                "/file/to/open",
                self._get_nuke_environment(is_classic=is_classic),
            )

            self._test_launch_information(
                engine_instance,
                "Nuke.exe",
                "--nukex",
                "/file/to/open",
                self._get_nuke_environment(is_classic=is_classic),
            )

    def test_nukeassist(self):
        """
        Ensures Nuke Assist LaunchInformation is correct.
        """
        for engine_instance, is_classic in self._get_engine_configurations():

            self._test_launch_information(
                engine_instance,
                "NukeAssist.app",
                "",
                "/file/to/open",
                self._get_nuke_environment(is_classic=is_classic),
            )

            self._test_launch_information(
                engine_instance,
                "Nuke.exe",
                "--nukeassist",
                "/file/to/open",
                self._get_nuke_environment(is_classic=is_classic),
            )

    def test_hiero(self):
        """
        Ensures Hiero LaunchInformation is correct.
        """
        self._test_launch_information(
            "tk-nuke-classic",
            "Hiero.app",
            "",
            None,
            self._get_hiero_environment(is_classic=True),
        )

        self._test_launch_information(
            "tk-nuke-classic",
            "Nuke.exe",
            "--hiero",
            None,
            self._get_hiero_environment(is_classic=True),
        )

    def _test_launch_information(
        self, engine_name, dcc_path, args, file_to_open, expected_env
    ):
        """
        Validates that a given DCC has the right LaunchInformation.

        :param str engine_name: Name of the engine instance name to create a launcher for.
        :param str dcc_path: Path to the DCC. Doesn't have to be a real one.
        :param str file_to_open: Path to a file to open.
        :param str expected_env: Expected environment variables.
        """
        nuke_launcher = sgtk.platform.create_engine_launcher(
            self.tk, sgtk.context.create_empty(self.tk), engine_name, ["10.0v5"]
        )

        launch_info = nuke_launcher.prepare_launch(dcc_path, args, file_to_open)

        self.assertEqual(
            # Maybe there's no args, in which case we need to strip.
            # Also, maybe there's no file to open, so substitute for an empty string.
            ("%s %s" % (file_to_open or "", args)).strip(),
            launch_info.args,
        )

        # Ensure the environment variables from the LaunchInfo are the same as the expected ones.
        self.assertListEqual(
            sorted(expected_env.keys()), sorted(launch_info.environment.keys())
        )

        # Ensure each environment variable's value is the same as they expected ones.
        for key, value in expected_env.items():
            self.assertIn(key, launch_info.environment)
            self.assertEqual(launch_info.environment[key], value)

    def _test_nuke(self, expected_variations, expected_version):
        """
        Ensures the right number of variations is returned, with the right names and the right icons.

        On Windows, it ensures that the right arguments are also specified.
        """
        self._nuke_launcher = sgtk.platform.create_engine_launcher(
            self.tk, sgtk.context.create_empty(self.tk), "tk-nuke", [expected_version]
        )

        # On linux, we are expecting twice as many hits since Nuke can be installed by default
        # at two different location, so expect twice as many results.
        platform_multiplier = 2 if sgtk.util.is_linux() else 1

        with self._mock_folder_listing():
            # Ensure we are getting back the right variations.
            software_versions = self._nuke_launcher.scan_software()

        expected_variations = set(expected_variations)
        found_variations = set(x.display_name for x in software_versions)
        self.assertSetEqual(found_variations, expected_variations)
        # It is possible that due to a bug, the sets are the same, but the number of elements are not, so make sure
        # we built the set with the right number of arguments in the first place.
        self.assertEqual(
            len(software_versions), len(expected_variations) * platform_multiplier
        )

        # Ensure the icon is correct.
        for version in software_versions:
            self.assertEqual(os.path.exists(version.icon), True)
            file_name = os.path.basename(version.icon)
            if "studio" in version.display_name.lower():
                self.assertEqual(file_name, "icon_nukestudio_256.png")
            elif "hiero" in version.display_name.lower():
                self.assertEqual(file_name, "icon_hiero_256.png")
            elif "nukex" in version.display_name.lower():
                self.assertEqual(file_name, "icon_x_256.png")
            else:
                self.assertEqual(file_name, "icon_256.png")

        if not sgtk.util.is_macos():
            # Ensures that not only the expect arguments are present, but that there are no more of them.
            for version in software_versions:
                expected_arguments = []
                for token in ["studio", "nukeassist", "nukex", "hiero"]:
                    if token in version.display_name.lower():
                        expected_arguments.append("--%s" % token)

                # And that they are the same.
                self.assertSetEqual(set(expected_arguments), set(version.args))
                # Ensure there are as many tokens.
                self.assertEqual(len(expected_arguments), len(version.args))
