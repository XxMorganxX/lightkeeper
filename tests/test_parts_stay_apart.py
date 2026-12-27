"""The parts talk over the HTTP API only, and need nothing but Python, Node and each other's shared code: a part can then
run on another machine, be replaced, or be read alone."""

import ast
import os
import re
import sys
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Each part, and what of this repository it may import besides itself.
SHARED = ("lightkeeper.common", "lightkeeper.settings")
MAY_IMPORT = {
    "queue_service": SHARED,
    "worker": SHARED,
    "lightkeeper.control": SHARED,
    "lightkeeper.settings": ("lightkeeper.common",),
    "lightkeeper.common": (),
}
# What the page's server may load from outside ui/.
JAVASCRIPT_SHARED = ("lightkeeper/settings/", "lightkeeper/common/")
JAVASCRIPT_PACKAGES = ("electron",)


def files(folder, endings):
    for at, folders, names in os.walk(os.path.join(REPO_ROOT, folder)):
        folders[:] = [name for name in folders if name not in ("node_modules", "__pycache__")]
        for name in sorted(names):
            if name.endswith(endings):
                yield os.path.relpath(os.path.join(at, name), REPO_ROOT)


def imported(path):
    """The full names of the modules a Python file imports. A relative import is resolved against the file's place."""
    with open(os.path.join(REPO_ROOT, path), encoding="utf-8") as handle:
        tree = ast.parse(handle.read(), path)
    package = os.path.dirname(path).split(os.sep)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name
        elif isinstance(node, ast.ImportFrom):
            base = package[:len(package) - (node.level - 1)] if node.level else []
            base = base + (node.module.split(".") if node.module else [])
            for alias in node.names:
                yield ".".join(base + [alias.name])


def is_in(name, package):
    return name == package or name.startswith(package + ".")


def is_ours(name):
    first = name.split(".")[0]
    return any(os.path.exists(os.path.join(REPO_ROOT, first + ending)) for ending in ("", ".py"))


def python_offences(part, may_import):
    standard = getattr(sys, "stdlib_module_names", None)   # Python 3.10 and newer
    for path in files(part.replace(".", os.sep), ".py"):
        for name in imported(path):
            if name == "lightkeeper":
                continue
            if is_ours(name):
                if not any(is_in(name, one) for one in (part,) + tuple(may_import)):
                    yield "%s imports %s" % (path, name)
            elif standard and name.split(".")[0] not in standard:
                yield "%s imports %s, which is not in the standard library" % (path, name)


def javascript_offences():
    names = re.compile(r"""^\s*(?:import|export)\b(?:[^'";=()]*?\bfrom)?\s*['"]([^'"\n]+)['"]|\b(?:import|require)\(\s*['"]([^'"\n]+)['"]\s*\)""", re.M)
    for path in files("ui", (".js", ".mjs", ".cjs")):
        if path.startswith(os.path.join("ui", "design") + os.sep):
            continue
        with open(os.path.join(REPO_ROOT, path), encoding="utf-8") as handle:
            found = [one or other for one, other in names.findall(handle.read())]
        for name in found:
            if name.startswith("."):
                target = os.path.normpath(os.path.join(os.path.dirname(path), name)).replace(os.sep, "/")
                if not target.startswith(("ui/",) + JAVASCRIPT_SHARED):
                    yield "%s imports %s" % (path, target)
            elif not name.startswith(("node:", "/")) and name not in JAVASCRIPT_PACKAGES:
                yield "%s imports the package %s" % (path, name)


class PartsStayApart(unittest.TestCase):
    def test_a_python_part_imports_only_itself_and_what_is_shared(self):
        self.assertEqual([one for part, shared in MAY_IMPORT.items() for one in python_offences(part, shared)], [])

    def test_the_page_imports_only_itself_and_what_is_shared(self):
        self.assertEqual(list(javascript_offences()), [])

    def test_this_test_would_see_an_import_of_another_part(self):
        """The tests themselves import every part, so they serve as the bad example."""
        self.assertTrue([one for one in python_offences("tests", ()) if " imports worker" in one])


if __name__ == "__main__":
    unittest.main()
