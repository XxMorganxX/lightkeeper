"""SPEC.md lists every call of the API, with who may make it, and no call that is not there."""

import itertools
import os
import re
import unittest

from queue_service.api import ROUTES
from queue_service.keys import READS_RESULTS, ROLES

SPEC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "SPEC.md")
ROW = re.compile(r"^\| `(GET|POST|PUT|PATCH|DELETE) (/[^ `?]*)` \| ([^|]+) \|", re.M)
SHORT = {"readers": ("approver", "sender", "reader"), "every key": ROLES + (READS_RESULTS,)}
# server.py answers this one before it looks at any key, so it is in no table.
WITHOUT_A_KEY = ("GET", "/healthz")


def in_the_spec():
    """{(method, path): roles}. What stands in braces is only a name, so it is left out."""
    found = {}
    with open(SPEC, encoding="utf-8") as handle:
        for method, path, roles in ROW.findall(handle.read()):
            named = [role.strip() for role in roles.split(",")]
            call = method, re.sub(r"\{[a-z_]+\}", "{}", path)
            if call in found:
                raise AssertionError("SPEC.md lists %s %s twice" % call)
            found[call] = set(itertools.chain.from_iterable(SHORT.get(role, (role,)) for role in named))
    return found


def in_the_code():
    found = {WITHOUT_A_KEY: {"nobody"}}
    for method, pattern, roles, _ in ROUTES:
        # A group of fixed words is as many calls. Any other group is a part of the path that varies.
        choices = [words.split("|") if re.fullmatch(r"[a-z_]+(\|[a-z_]+)+", words) else ["{}"]
                   for words in re.findall(r"\(\?P<\w+>([^()]*)\)", pattern)]
        path = re.sub(r"\(\?P<\w+>[^()]*\)", "\0", pattern)
        for chosen in itertools.product(*choices):
            parts = iter(chosen)
            found[method, re.sub("\0", lambda _: next(parts), path)] = set(roles)
    return found


class TheCallsInTheSpec(unittest.TestCase):
    def test_every_call_in_the_code_is_in_the_spec(self):
        self.assertEqual(sorted(set(in_the_code()) - set(in_the_spec())), [])

    def test_every_call_in_the_spec_is_in_the_code(self):
        self.assertEqual(sorted(set(in_the_spec()) - set(in_the_code())), [])

    def test_the_roles_are_the_same(self):
        spec, code = in_the_spec(), in_the_code()
        for call in sorted(set(spec) & set(code)):
            with self.subTest(call=" ".join(call)):
                self.assertEqual(spec[call], code[call])


if __name__ == "__main__":
    unittest.main()
