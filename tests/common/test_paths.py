import json
import os
import shutil
import tempfile
import unittest

from lightkeeper.common import paths


class HomeTests(unittest.TestCase):
    def setUp(self):
        self.folder = os.path.realpath(tempfile.mkdtemp(prefix="lkw.", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.folder)

    def test_every_place_is_where_the_shared_list_says(self):
        with open(os.path.join(os.path.dirname(paths.__file__), "cases.json"), encoding="utf-8") as handle:
            places = json.load(handle)["places"]
        home = paths.Home(self.folder)
        self.assertEqual({name: os.path.relpath(getattr(home, name), self.folder) for name in places}, places)
        properties = {name for name, value in vars(paths.Home).items() if isinstance(value, property)}
        self.assertEqual(properties, set(places))

    def test_the_folder_comes_from_the_environment_or_is_the_usual_one(self):
        self.assertEqual(paths.Home.find({"LIGHTKEEPER_HOME": self.folder}).root, self.folder)
        self.assertEqual(paths.Home.find({}).root, os.path.realpath(os.path.expanduser("~/.lightkeeper")))

    def test_a_link_to_the_folder_is_followed(self):
        os.mkdir(os.path.join(self.folder, "real"))
        os.symlink("real", os.path.join(self.folder, "link"))
        self.assertEqual(paths.Home(os.path.join(self.folder, "link")).root, os.path.join(self.folder, "real"))

    def test_a_folder_that_depends_on_where_you_stand_is_refused(self):
        for root in ("lightkeeper", "./x", "~someone/x"):
            with self.subTest(root), self.assertRaises(ValueError):
                paths.Home.find({"LIGHTKEEPER_HOME": root})

    def test_another_machines_folder_is_taken_as_it_is(self):
        self.assertEqual(paths.Home.elsewhere("/home/you/.lightkeeper").service_socket,
                         "/home/you/.lightkeeper/state/service/queue.sock")

    def test_a_key_file_stays_in_its_folder(self):
        home = paths.Home(self.folder)
        self.assertEqual(home.key_file("worker"), os.path.join(home.keys, "worker.env"))
        self.assertEqual(home.issued_key_file("home-tasks"), os.path.join(home.issued_keys, "home-tasks.env"))
        for name in ("../worker", "a/b", "", ".hidden", "a\n"):
            with self.subTest(name), self.assertRaises(ValueError):
                home.key_file(name)

    def test_the_service_is_reached_at_its_own_socket_or_at_the_one_ssh_made(self):
        home = paths.Home(self.folder)
        os.mkdir(home.state)
        self.assertEqual(home.service_address(), "unix:" + home.service_socket)
        for role, socket_path in (("host", home.service_socket), ("joined", home.forwarded_socket)):
            with open(home.identity_file, "w") as handle:
                json.dump({"name": "desk", "role": role}, handle)
            self.assertEqual(home.service_address(), "unix:" + socket_path, role)
        os.remove(home.identity_file)
        with open(home.owner_file, "w"):
            pass
        self.assertEqual(home.service_address(), "unix:" + home.forwarded_socket)

    def test_a_version_of_the_code_is_named_by_its_hash(self):
        home = paths.Home(self.folder)
        self.assertEqual(home.code_version("ab" * 32), os.path.join(home.code, "ab" * 32))
        with self.assertRaises(ValueError):
            home.code_version("../state")

    def test_a_socket_path_the_system_would_cut_is_refused(self):
        paths.check_socket_path("/" + "a" * 102)
        with self.assertRaisesRegex(ValueError, "LIGHTKEEPER_HOME"):
            paths.check_socket_path("/" + "a" * 103)


if __name__ == "__main__":
    unittest.main()
