"""What the parts share must not lean on a part, or on the next thing that shares it."""

import ast
import os
import unittest

import lightkeeper

ALLOWED = {"common": {"lightkeeper.common"}, "settings": {"lightkeeper.common", "lightkeeper.settings"}}
PARTS = {"queue_service", "worker", "ui", "cli", "connector", "lightkeeper"}


def imported(path):
    with open(path, encoding="utf-8") as handle:
        for node in ast.walk(ast.parse(handle.read(), path)):
            if isinstance(node, ast.Import):
                yield from (alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                yield node.module
            elif isinstance(node, ast.ImportFrom) and node.level > 1:
                yield "lightkeeper"  # `from ..x`: say the whole name, so that this test can read it


class SharedCodeStandsAlone(unittest.TestCase):
    def test_it_imports_the_standard_library_and_itself(self):
        found = []
        for package, allowed in ALLOWED.items():
            folder = os.path.join(os.path.dirname(lightkeeper.__file__), package)
            for name in sorted(os.listdir(folder)):
                if name.endswith(".py"):
                    found += ["%s/%s imports %s" % (package, name, module) for module in imported(os.path.join(folder, name))
                              if module.split(".")[0] in PARTS and ".".join(module.split(".")[:2]) not in allowed]
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
