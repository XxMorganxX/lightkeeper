"""The docs say one thing: the division between what is public and what is one person's own stands word for word in every
place that has it, links lead somewhere, and old words are gone."""

import json
import os
import re
import subprocess
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REFERENCE = "docs/public-and-private.md"
WITH_DIVISION = ("README.md", "SPEC.md", "CONTRIBUTING.md", "AGENTS.md", REFERENCE)

DIVISION = re.compile(r"^<!-- division -->\n(.*?)^<!-- /division -->$", re.S | re.M)
RETIRED = ("the laptop", "source agent", "approver token", "worker token")


def read(path):
    with open(os.path.join(REPO_ROOT, path), encoding="utf-8") as handle:
        return handle.read()


def tracked_docs():
    if not os.path.exists(os.path.join(REPO_ROOT, ".git")):
        raise unittest.SkipTest("not a git checkout")
    environ = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    listed = subprocess.run(["git", "-C", REPO_ROOT, "ls-files", "-z", "--", "*.md"], env=environ, stdout=subprocess.PIPE, check=True)
    paths = [path for path in listed.stdout.decode("utf-8").split("\0") if path]
    # private/ of a private copy is one person's: its pages are not held to these rules.
    return [path for path in paths if os.path.exists(os.path.join(REPO_ROOT, path)) and not path.startswith("private/")]


def without_code(text):
    return re.sub(r"^```.*?^```$", "", text, flags=re.S | re.M)


def anchors(path):
    """The anchors GitHub gives the headings of a page."""
    found = set()
    for heading in re.findall(r"^#+ (.+)$", without_code(read(path)), flags=re.M):
        words = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading.strip().lower())
        found.add(re.sub(r"[^\w\- ]", "", words).replace(" ", "-"))
    return found


class TheDivision(unittest.TestCase):
    def test_it_stands_word_for_word_in_every_place_that_has_it(self):
        reference = DIVISION.findall(read(REFERENCE))
        self.assertEqual(len(reference), 1)
        for path in WITH_DIVISION:
            with self.subTest(path=path):
                self.assertEqual(DIVISION.findall(read(path)), reference)

    def test_every_place_that_has_it_links_to_the_whole_text(self):
        for path in WITH_DIVISION:
            if path != REFERENCE:
                with self.subTest(path=path):
                    self.assertIn("](%s" % REFERENCE, read(path))

    def test_the_whole_text_explains_every_rule_of_the_check(self):
        for rule in json.loads(read("tools/boundary.json"))["instead"]:
            with self.subTest(rule=rule):
                self.assertIn("`%s`" % rule, read(REFERENCE))


class AllDocs(unittest.TestCase):
    def test_links_lead_somewhere_in_this_repository(self):
        broken = []
        for path in tracked_docs():
            for link in re.findall(r"\]\(([^)\s]+)\)", without_code(read(path))):
                if re.match(r"^[a-z][a-z0-9+.-]*:", link):
                    continue
                name, _, anchor = link.partition("#")
                target = os.path.normpath(os.path.join(os.path.dirname(path), name)) if name else path
                if target.startswith("..") or not os.path.exists(os.path.join(REPO_ROOT, target)) \
                        or anchor and anchor not in anchors(target):
                    broken.append("%s -> %s" % (path, link))
        self.assertEqual(broken, [])

    def test_no_doc_uses_a_retired_word(self):
        found = ["%s: %s" % (path, word) for path in tracked_docs() for word in RETIRED
                 if re.search(r"\b%s" % re.escape(word), read(path), re.I)]
        self.assertEqual(found, [])

    def test_claude_code_reads_the_same_rules_as_every_other_agent(self):
        self.assertEqual(read("CLAUDE.md"), "@AGENTS.md\n")


class GettingStartedTests(unittest.TestCase):
    def test_a_job_written_on_the_page_is_said_to_be_saved_on_hold(self):
        """Create and run starts an agent in the same press, so the guide must not promise a wait after it."""
        page = " ".join(read("docs/getting-started.md").split())
        self.assertIn("**Save on hold**", page)
        self.assertIn("**Create and run**", page)


if __name__ == "__main__":
    unittest.main()
