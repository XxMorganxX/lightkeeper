"""tools/boundary.py against scratch repositories. Every private-looking text is put together while the test runs, so
that this file holds none and passes the check itself."""

import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPT = os.path.join(REPO_ROOT, "tools", "boundary.py")
spec = importlib.util.spec_from_file_location("lightkeeper_boundary", SCRIPT)
boundary = importlib.util.module_from_spec(spec)
spec.loader.exec_module(boundary)

AT = "@"
URL = "https:" + "//"
MAIL = "1+you" + AT + "users.noreply.github.com"
PACKED = "iVBOR" + "w0KGgoAAAA" * 60
HEX = "0123456789abcdef"
LETTERS = "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8s9T0"
PERSON = "ro" + "wan"
HOME = "/Us" + "ers/" + PERSON
PEM = "-----BEGIN " + "RSA PRIV" + "ATE KEY-----"
OUR_KEY = "lk" + "_" + HEX * 4


class BoundaryTest(unittest.TestCase):
    def setUp(self):
        self.folder = os.path.realpath(tempfile.mkdtemp(prefix="lk-boundary-"))
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        # A test run started by a git hook has that hook's repository in its environment.
        clean = {key: value for key, value in os.environ.items() if not key.startswith(("GIT_", "LIGHTKEEPER_"))}
        clean.update({"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "HOME": os.path.join(self.folder, "home")})
        patcher = mock.patch.dict(os.environ, clean, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.repo = os.path.join(self.folder, "repo")
        os.mkdir(self.repo)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "You")
        self.git("config", "user.email", MAIL)
        # CI is set so that the names of the machine the tests run on play no part, except where a test says so.
        self.environ = {"CI": "true", "LIGHTKEEPER_HOME": os.path.join(self.folder, "lk")}

    def git(self, *args, **options):
        done = subprocess.run(["git", "-C", options.get("folder", self.repo)] + list(args), stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, universal_newlines=True)
        if options.get("check", True) and done.returncode:
            raise AssertionError(done.stdout)
        return done if not options.get("check", True) else done.stdout.strip()

    def write(self, path, content="", folder=None):
        full = os.path.join(folder or self.repo, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as handle:
            handle.write(content if isinstance(content, bytes) else content.encode("utf-8"))
        return full

    def add(self, path, content=""):
        self.write(path, content)
        self.git("add", "-f", "--", path)

    def commit(self, message="A change"):
        self.git("commit", "-q", "--allow-empty", "--no-verify", "-m", message)
        return self.git("rev-parse", "HEAD")

    def check(self, *args, **options):
        """Run the check. Gives its exit code and everything it printed."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = boundary.main(list(args), dict(self.environ), self.repo, io.StringIO(options.get("stdin", "")))
        return code, out.getvalue() + err.getvalue()

    def assert_found(self, rule, text, path="notes.md"):
        """The text is caught by this rule, on its own line, without being printed."""
        self.add(path, "first line\n%s\n" % text)
        code, said = self.check()
        self.assertEqual(code, 1, "not found: %s" % rule)
        self.assertIn("%s:2  %s" % (path, rule), said)
        return said

    def assert_clean(self, *args, **options):
        code, said = self.check(*args, **options)
        self.assertEqual((code, said), (0, ""))

    def assert_fine(self, *texts):
        for text in texts:
            with self.subTest(text=text):
                self.add("notes.md", text + "\n")
                self.assert_clean()


class Texts(BoundaryTest):
    def test_a_home_path_is_found_on_every_system(self):
        for text in (HOME + "/code", "/ho" + "me/%s/code" % PERSON, "C:" + "\\Users\\" + PERSON,
                     '"C:' + '\\\\Users\\\\%s"' % PERSON, "file://" + HOME, "-Us" + "ers-%s-code" % PERSON):
            with self.subTest(text=text):
                self.assertNotIn(PERSON, self.assert_found("home-path", text))

    def test_a_home_path_with_an_invented_name_is_fine(self):
        self.assert_fine("/Users/you/code", "/home/you", "/Users/me", "~/code", "/home/runner/work", "$HOME/code", "C:\\Users\\you",
                         "https://example.com/home/page")

    def test_another_volume_is_found(self):
        for text in ("/Vol" + "umes/Backup/keys", "/med" + "ia/%s/usb" % PERSON):
            with self.subTest(text=text):
                self.assert_found("volume", text)

    def test_the_folder_that_holds_volumes_is_fine(self):
        self.assert_fine('["/Volumes", "/mnt", "/media", "/run/media"]')

    def test_a_private_key_is_found(self):
        for text in (PEM, PEM.replace("RSA ", ""), PEM.replace("RSA", "OPENSSH"), PEM.replace("RSA", "PGP").replace("KEY", "KEY BLOCK"),
                     "AGE-SECRET-" + "KEY-1" + "Q" * 58):
            with self.subTest(text=text):
                self.assert_found("private-key", text)

    def test_a_public_key_header_is_fine(self):
        self.assert_fine("-----BEGIN PUBLIC KEY-----", "-----BEGIN CERTIFICATE-----")

    def test_api_keys_are_found(self):
        keys = {
            "ours": OUR_KEY,
            "Anthropic": "sk-" + "ant-api03-" + LETTERS,
            "OpenAI": "sk-" + "proj-" + LETTERS,
            "GitHub": "gh" + "p_" + LETTERS,
            "GitHub app": "gh" + "s_" + LETTERS,
            "GitHub fine-grained": "github" + "_pat_" + LETTERS,
            "GitLab": "glpat" + "-" + LETTERS[:20],
            "AWS": "AK" + "IA" + "ABCDEFGH12345678",
            "Slack": "xox" + "b-" + "123456789012-" + LETTERS,
            "Slack webhook": URL + "hooks.slack" + ".com/services/T0AAAA/B0BBBB/" + LETTERS[:24],
            "Stripe": "sk" + "_live_" + LETTERS[:24],
            "Linear": "lin" + "_api_" + LETTERS,
            "Google": "AI" + "za" + LETTERS[:35],
            "npm": "np" + "m_" + LETTERS[:36],
            "PyPI": "py" + "pi-" + LETTERS + LETTERS,
            "Hugging Face": "h" + "f_" + LETTERS[:34],
            "SendGrid": "S" + "G." + LETTERS[:22] + "." + LETTERS,
            "Tailscale": "ts" + "key-auth-" + LETTERS,
            "Telegram": "123456789" + ":AA" + LETTERS[:33],
            "signed token": "ey" + "J" + LETTERS + ".ey" + "J" + LETTERS + "." + LETTERS,
            "password in an address": "postgres:" + "//admin:" + LETTERS[:12] + AT + "db.example.com/app",
        }
        for owner, key in keys.items():
            with self.subTest(owner=owner):
                said = self.assert_found("api-key", "KEY=%s" % key)
                self.assertNotIn(key[:9], said)

    def test_the_start_of_a_key_and_a_made_up_password_are_fine(self):
        self.assert_fine("a key looks like lk_...", "it starts with sk-ant-", "ghp_xxx", "https://user:secret@github.com/octo/demo",
                         "https://${name}:${password}@example.com", "class=\"task-with-a-very-long-name-in-it\"",
                         "class=\"sk" + "-a-spinner-with-a-long-name\"")

    def test_an_email_address_is_found(self):
        self.assertNotIn(PERSON, self.assert_found("email", "ask %s%sfastmail.com" % (PERSON, AT)))

    def test_an_address_of_an_account_at_github_is_found_too(self):
        self.assert_found("email", "1234+%s%susers.noreply.github.com" % (PERSON, AT))

    def test_an_invented_address_is_fine(self):
        self.assert_fine("you@example.com", "a@b.example", "a@mail.test", "git@github.com:octo/demo.git", "noreply@github.com",
                         "icon@2x.png", "actions/checkout@v4", "import x from '@octo/demo.js'", "lightkeeper@.service")

    def test_a_host_name_is_found(self):
        site = PERSON + "-labs.com"
        for text in (URL + "queue.%s/x" % site, "ssh:" + "//git" + AT + site + "/repo", URL + "${name}.%s" % site, "http:" + "//homenas:8123",
                     "connect to box.%s now" % ("l" + "an"), "Host: %s-mac.%s" % (PERSON, "lo" + "cal"),
                     "%s.tail1234.%s" % (PERSON, "ts" + ".net"), "https://github.com" + AT + site,
                     "abc.cfargo" + "tunnel.com", "ssh -p 22 %s%sotherbox" % (PERSON, AT),
                     URL + "claude" + ".ai/code/session_01abc", "https:\\/\\/" + "x." + site.replace(".", "\\.")):
            with self.subTest(text=text):
                self.assertNotIn(site, self.assert_found("host", text))

    def test_public_and_invented_hosts_are_fine(self):
        self.assert_fine("https://github.com/octo/demo", "https://docs.github.com/x", "https://queue.example.com:8080", "http://evil.example",
                         "http://localhost:8748", "http://127.0.0.1:${port}/", "http://${host}:${port}/", "http://buildbox:3000", "oci://y",
                         "http://0x7f.0.0.1:8748", "http://127.0.0.1:8748@example.com",
                         "cache = threading.local()", "ssh you@buildbox", "buildbox.local", "settings.local.json",
                         "https://github\\.com/", "file://$work/icon.html")

    def test_where_every_customer_has_a_name_only_the_bare_site_is_fine(self):
        self.assert_fine(URL + "atlassian.net", URL + "${site}.atlassian.net/browse", URL + "slack.com/help")
        for name in ("acme-corp", "your-site"):
            self.assert_found("host", URL + name + ".atlassian" + ".net/browse/X-1")
        self.assertIn("your-site.example.com", self.assert_found("host", URL + "acme.slack" + ".com"))

    def test_a_customers_name_is_found_even_when_the_site_is_a_known_domain_too(self):
        rules = boundary.Rules()
        rules.lower["known_domains"].add("atlassian.net")
        self.assertEqual([rules._is_known(one) for one in ("atlassian.net", "acme.atlassian.net", "api.github.com")], [True, False, True])

    def test_an_ip_address_is_found(self):
        for text in ("192.168" + ".1.20", "10.20" + ".30.40", "ssh 172.16" + ".4.4", "http://100.101" + ".102.103:80", "8.8" + ".4.4", "fd7a:115c:a1e0" + "::1",
                     "2a00:1450:4001:81b:0:0:0" + ":200e"):
            with self.subTest(text=text):
                self.assert_found("ip", text)

    def test_addresses_kept_for_examples_versions_and_times_are_fine(self):
        self.assert_fine("127.0.0.1", "0.0.0.0", "203.0.113.5", "198.51.100.7", "::1", "2001:db8::7", "2.1.357", "300.1.2.3", "2026:12:25",
                         "M1.5.2.7 3")

    def test_a_long_line_does_not_hold_the_check_up(self):
        self.assert_fine("a" * 400000, "a." * 200000)

    def test_text_in_utf_16_is_read_too(self):
        self.add("notes.txt", ("first\n%s/x\n" % HOME).encode("utf-16"))
        self.assertIn("notes.txt:2  home-path", self.check()[1])

    def test_at_most_four_characters_of_a_find_are_shown(self):
        self.assertIn("api-key (%s...)" % OUR_KEY[:4], self.assert_found("api-key", OUR_KEY))


class Files(BoundaryTest):
    def test_settings_state_and_key_files_are_found_by_name(self):
        for path in ("settings.json", "docs/settings.json", ".claude/settings.local.json", ".env", ".env.local", "keys/page.env", "worker.env",
                     "lightkeeper.sqlite3", "x/service.sqlite3-wal", "app.db", "server.pem", "id_ed25519", "machine.json", "identity.json",
                     "queue.sock", "session.jsonl", "up.log", "CLAUDE.local.md", ".mcp.json", ".netrc", ".npmrc", "private-words.txt",
                     "state/notes.md", "a/state/up.json", "private/plan.md", "transcripts/1.txt", "tasks/idea.md", "settings/prompts/x.md",
                     "SETTINGS.JSON", "settings.old.json", "docs/my-settings.json", "settings.json.bak", "settings copy.json", ".envrc",
                     "deploy.env.bak"):
            with self.subTest(path=path):
                self.git("rm", "-rfq", "--cached", "--ignore-unmatch", ".")
                shutil.rmtree(self.repo + "/docs", ignore_errors=True)
                self.add(path, "x\n")
                code, said = self.check("--staged")
                self.assertEqual(code, 1)
                self.assertIn("%s  file-name" % path, said)
                os.remove(os.path.join(self.repo, path))

    def test_code_and_examples_with_names_like_those_are_fine(self):
        for path in (".env.example", "lightkeeper/settings/schema.json", "lightkeeper/settings/settings.example.json", "queue_service/keys.py",
                     "queue_service/task_sources/store.py", "worker/config.json", "tests/worker/fixtures/session.jsonl", "ui/web/state.js",
                     "docs/settings.md"):
            self.add(path, "x\n")
        self.assert_clean()

    def test_a_picture_is_found_outside_the_folders_for_pictures(self):
        for path in ("shot.png", "ui/design/plan.JPG", "docs/film.mp4", "tests/page.pdf"):
            self.add(path, b"\x89PNG\0\0")
        said = self.check()[1]
        self.assertEqual(said.count("  image  "), 4)

    def test_a_picture_packed_inside_a_text_file_is_found(self):
        uri = "data:image/png;base64," + PACKED
        for path, text in (("docs/plan.svg", '<svg>\n<image href="%s"/></svg>' % uri), ("docs/report.html", '<p>\n<img src="%s">' % uri),
                           ("docs/a.ipynb", '{"data": {\n"image/png": "%s"}}' % PACKED),
                           ("docs/b.ipynb", '{"data": {\n"image/png": [\n  "%s\\n",\n  "%s"]}}' % (PACKED[:76], PACKED))):
            with self.subTest(path=path):
                self.add(path, text)
                self.assertIn("%s:2  image" % path, self.check("--staged")[1])
                self.assertIn("%s:2  image" % path, self.check()[1])

    def test_a_small_icon_inside_a_page_is_fine(self):
        self.assert_fine('<img src="data:image/png;base64,%s">' % PACKED[:200])

    def test_a_picture_packed_inside_a_drawing_of_the_docs_must_be_looked_at_and_a_new_one_beside_an_old_one_counts(self):
        self.add("docs/images/plan.svg", "data:image/png;base64," + PACKED)
        self.assertIn("docs/images/plan.svg  look at it yourself", self.check("--staged")[1])
        self.add("page.html", "data:image/png;base64,%s\n" % PACKED)
        self.commit()
        self.add("page.html", "more\ndata:image/png;base64,%s\n" % PACKED)
        self.assert_clean("--staged")
        self.add("page.html", "data:image/png;base64,%s\ndata:image/png;base64,QQ%s\n" % (PACKED, PACKED))
        self.assertIn("page.html:2  image", self.check("--staged")[1])

    def test_a_file_nobody_can_read_is_found_whatever_its_name(self):
        self.add("data.txt", b"PK\0\0\1\2")
        self.assertIn("data.txt  image", self.check()[1])

    def test_a_picture_in_its_folder_is_fine_and_a_new_one_must_be_looked_at(self):
        self.add("docs/images/page.png", b"\x89PNG\0\0")
        code, said = self.check("--staged")
        self.assertEqual(code, 0)
        self.assertIn("docs/images/page.png  look at it yourself", said)
        self.assert_clean()

    def test_a_home_path_and_a_key_inside_a_picture_are_found(self):
        self.add("docs/images/page.png", b"\x89PNG\0\0" + (HOME + "/shot " + OUR_KEY).encode())
        said = self.check()[1]
        self.assertIn("docs/images/page.png  home-path", said)
        self.assertIn("docs/images/page.png  api-key", said)

    def test_a_link_that_leaves_the_repository_is_found(self):
        for target in ("/etc/hosts", "../elsewhere", "a/../../b"):
            with self.subTest(target=target):
                path = os.path.join(self.repo, "docs")
                if os.path.lexists(path):
                    os.remove(path)
                os.symlink(target, path)
                self.git("add", "docs")
                self.assertIn("docs  link", self.check()[1])

    def test_a_link_inside_the_repository_is_fine(self):
        self.add("a/one.md", "x\n")
        os.symlink("../a/one.md", os.path.join(self.repo, "a", "two.md"))
        os.symlink("a", os.path.join(self.repo, "b"))
        self.git("add", ".")
        self.assert_clean()

    def test_a_repository_inside_the_repository_is_found(self):
        self.commit()
        self.git("update-index", "--add", "--cacheinfo", "160000,%s,vendor/thing" % self.git("rev-parse", "HEAD"))
        self.assertIn("vendor/thing  link", self.check()[1])
        self.assertIn("vendor/thing  link", self.check("--staged")[1])

    def test_a_large_file_is_found(self):
        self.add("big.txt", "word word\n" * 100001)
        self.add("fine.txt", "word word\n" * 99999)
        said = self.check()[1]
        self.assertIn("big.txt  size", said)
        self.assertNotIn("fine.txt", said)

    def test_a_private_thing_in_a_file_name_is_found(self):
        self.add("notes for %s%sfastmail.com.md" % (PERSON, AT), "x\n")
        self.assertIn("  email", self.check()[1])

    def test_a_file_taken_off_the_disk_is_still_checked(self):
        self.add("notes.md", HOME + "\n")
        os.remove(os.path.join(self.repo, "notes.md"))
        self.assertIn("notes.md:1  home-path", self.check()[1])


class FoldersInTheCheckout(BoundaryTest):
    def test_a_settings_or_state_folder_named_in_the_environment_may_not_be_in_the_checkout(self):
        self.commit()
        for variable, rule in (("LIGHTKEEPER_HOME", "state-folder"), ("LIGHTKEEPER_SETTINGS", "settings-folder")):
            for args in ((), ("--staged",)):
                with self.subTest(variable=variable, args=args):
                    before = dict(self.environ)
                    self.environ[variable] = os.path.join(self.repo, "mine")
                    code, said = self.check(*args)
                    self.environ = before
                    self.assertEqual(code, 1)
                    self.assertIn("%s  %s" % (variable, rule), said)

    def test_a_link_to_the_checkout_does_not_get_round_it(self):
        os.symlink(self.repo, os.path.join(self.folder, "link"))
        self.environ["LIGHTKEEPER_SETTINGS"] = os.path.join(self.folder, "link", "mine")
        self.assertIn("settings-folder", self.check()[1])

    def test_an_ignored_settings_folder_in_the_checkout_is_refused(self):
        self.write(".gitignore", "mine/\n")
        self.write("mine/settings.json", "{}")
        self.assertIn("mine/  settings-folder", self.check()[1])
        self.assertIn("mine/  settings-folder", self.check("--staged")[1])

    def test_an_ignored_state_folder_in_the_checkout_is_refused(self):
        self.write("x/state/keys/page.env", "")
        self.write(".lightkeeper/work/x", "")
        said = self.check()[1]
        self.assertIn("x/state/  state-folder", said)
        self.assertIn(".lightkeeper/  state-folder", said)

    def test_the_settings_of_an_editor_and_of_packages_are_not_ours(self):
        for path in (".vscode/settings.json", "ui/node_modules/thing/settings.json", "ui/web/state/tide.js"):
            self.write(path, "{}")
        self.assert_clean()

    def test_settings_elsewhere_are_fine_and_the_state_folder_is_never_read(self):
        home = self.environ["LIGHTKEEPER_HOME"]
        self.write("state/keys/page.env", "x", folder=home)
        self.write("settings/settings.json", "{}", folder=home)
        self.environ.pop("CI")
        opened, listed, real_open, real_walk = [], [], open, os.walk
        with mock.patch("builtins.open", side_effect=lambda path, *a, **k: (opened.append(str(path)), real_open(path, *a, **k))[1]), \
                mock.patch("os.walk", side_effect=lambda path, *a, **k: (listed.append(str(path)), real_walk(path, *a, **k))[1]):
            self.assertEqual(self.check()[0], 0)
        self.assertIn(os.path.join(home, "settings", "settings.json"), opened)
        self.assertEqual([path for path in opened + listed if path.startswith(os.path.join(home, "state"))], [])


class PrivateWords(BoundaryTest):
    WORD = "zeb" + "rafish"

    def setUp(self):
        super().setUp()
        self.list = self.write("words.txt", "# mine\n\n%s\n\\bacme-\\d+\\b\n" % self.WORD, folder=self.folder)
        self.environ["LIGHTKEEPER_PRIVATE_WORDS"] = self.list

    def test_a_word_from_the_list_is_found_and_never_printed(self):
        self.add("notes.md", "one\nThe %s project\n" % self.WORD.upper())
        code, said = self.check()
        self.assertEqual(code, 1)
        self.assertIn("notes.md:2  private-word", said)
        self.assertIn("words.txt", said + self.check()[1])
        self.assertNotIn(self.WORD, said.lower())

    def test_the_finding_says_which_list(self):
        other = self.write("work.txt", "falcon\n", folder=self.folder)
        self.environ["LIGHTKEEPER_PRIVATE_WORDS"] = os.pathsep.join((self.list, other))
        self.add("notes.md", "a falcon\n")
        said = self.check()[1]
        self.assertIn("work.txt", said)
        self.assertNotIn("falcon", said)

    def test_a_word_in_a_path_is_found_and_the_path_hides_it(self):
        self.add("docs/%s/plan.md" % self.WORD, HOME + "\n")
        said = self.check()[1]
        self.assertIn("docs/[private]/plan.md  private-word", said)
        self.assertIn("docs/[private]/plan.md:1  home-path", said)
        self.assertNotIn(self.WORD, said)

    def test_no_start_of_a_find_is_shown_when_a_private_word_is_in_it(self):
        self.add("notes.md", URL + "%s.com\n" % self.WORD)
        said = self.check()[1]
        self.assertIn("host  ", said)
        self.assertNotIn(self.WORD[:4], said)

    def test_a_word_in_a_picture_folder_name_or_a_branch_is_hidden_too(self):
        self.add("docs/images/%s.png" % self.WORD, b"\0")
        self.assertNotIn(self.WORD, self.check("--staged")[1])
        head = self.commit()
        self.git("remote", "add", "origin", self.folder)
        line = "refs/heads/%s %s refs/heads/%s %s\n" % (self.WORD, head, self.WORD, "0" * 40)
        code, said = self.check("--push", "origin", stdin=line)
        self.assertEqual(code, 1)
        self.assertIn("the branch or tag name  private-word", said)
        self.assertNotIn(self.WORD, said)

    def test_a_list_inside_the_checkout_is_refused(self):
        self.environ["LIGHTKEEPER_PRIVATE_WORDS"] = self.write("words.txt", "x1\n")
        code, said = self.check()
        self.assertEqual(code, 2)
        self.assertIn("inside this checkout", said)

    def test_a_bad_line_stops_the_check_without_being_shown(self):
        for line in ("(%s" % self.WORD, "%s|" % self.WORD):
            with self.subTest(line=line):
                self.write("words.txt", "fine\n%s\n" % line, folder=self.folder)
                code, said = self.check()
                self.assertEqual(code, 2)
                self.assertIn("line 2", said)
                self.assertNotIn(self.WORD, said)

    def test_a_named_list_that_is_missing_stops_the_check_and_no_list_at_all_does_not(self):
        self.environ["LIGHTKEEPER_PRIVATE_WORDS"] = os.path.join(self.folder, "gone.txt")
        self.assertEqual(self.check()[0], 2)
        del self.environ["LIGHTKEEPER_PRIVATE_WORDS"]
        self.assert_clean()

    def test_the_list_in_its_usual_place_is_used_without_being_named(self):
        del self.environ["LIGHTKEEPER_PRIVATE_WORDS"]
        self.write(".config/lightkeeper/private-words.txt", "falcon\n", folder=os.environ["HOME"])
        self.add("notes.md", "a falcon\n")
        self.assertIn("private-words.txt", self.check()[1])

    def test_a_private_word_cannot_be_put_on_the_allow_list(self):
        self.write("tools/boundary-allow.txt", "private-word  notes.md  x  # because\n")
        self.assertEqual(self.check()[0], 2)


class NamesOfThisMachine(BoundaryTest):
    def setUp(self):
        super().setUp()
        for name, value in (("getpass.getuser", PERSON), ("socket.gethostname", "owlery.example")):
            patcher = mock.patch(name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def settings(self, content):
        self.write("settings/settings.json", content if isinstance(content, str) else json.dumps(content),
                   folder=self.environ["LIGHTKEEPER_HOME"])

    def test_login_host_and_email_count_here_and_not_in_ci(self):
        self.git("config", "user.email", PERSON + "a@example.com")
        self.add("notes.md", "%s\non OWLERY\n%sa@example.com\n%ss\n" % (PERSON, PERSON, PERSON))
        self.assert_clean()
        del self.environ["CI"]
        said = self.check()[1]
        for line in (1, 2, 3):
            self.assertIn("notes.md:%d  private-word" % line, said)
        self.assertNotIn("notes.md:4", said)
        self.assertNotIn(PERSON, said)

    def test_names_in_the_settings_file_count(self):
        del self.environ["CI"]
        self.settings({"//": "mine", "machines": {"heron": {"ssh": "heron-lan", "repos": {"acme/storefront": {}}}, "desk": {}},
                       "projects": {"acme/ledger": {}, "ledger": {}}})
        self.add("notes.md", "heron\nheron-lan\nacme/storefront\nacme/ledger\nledger\nthe desk\n")
        said = self.check()[1]
        self.assertEqual([line in said for line in ("md:1 ", "md:2 ", "md:3 ", "md:4 ", "md:5 ", "md:6 ")], [True] * 4 + [False] * 2)

    def test_this_repository_itself_is_not_private_when_somebody_works_on_it_with_the_app(self):
        del self.environ["CI"]
        self.git("remote", "add", "origin", "https://github.com/acme/ledger.git")
        self.settings({"projects": {"acme/ledger": {}}})
        self.add("notes.md", "clone acme/ledger\n")
        self.assert_clean()

    def test_settings_that_cannot_be_read_stop_the_check(self):
        del self.environ["CI"]
        self.settings("{")
        code, said = self.check()
        self.assertEqual(code, 2)
        self.assertIn("settings.json could not be read", said)

    def test_it_says_so_when_there_is_no_settings_file_to_take_names_from(self):
        self.assert_clean()
        del self.environ["CI"]
        code, said = self.check()
        self.assertEqual(code, 0)
        self.assertIn("LIGHTKEEPER_SETTINGS", said)
        self.settings({})
        self.assert_clean()

    def test_a_settings_folder_named_in_the_environment_is_used(self):
        del self.environ["CI"]
        self.environ["LIGHTKEEPER_SETTINGS"] = os.path.join(self.folder, "mine")
        self.write("settings.json", json.dumps({"machines": {"rosebud": {}}}), folder=self.environ["LIGHTKEEPER_SETTINGS"])
        self.add("n.md", "The run on rosebud failed\n")
        code, said = self.check("--staged")
        self.assertEqual(code, 1)
        self.assertIn("n.md:1  private-word", said)
        self.assertNotIn("Note:", said)

    def shipped(self, text):
        """A clone whose main branch, as everybody has it, holds this text."""
        del self.environ["CI"]
        self.settings({"machines": {"heron": {}}})
        self.add("notes.md", text)
        self.git("update-ref", "refs/remotes/origin/main", self.commit())

    def test_a_login_or_host_name_that_the_repository_already_used_is_a_note(self):
        self.shipped("the %s\nan owlery\n" % PERSON)
        code, said = self.check()
        self.assertEqual(code, 0)
        self.assertIn("Note: Something here is the same as this computer's login name", said)
        self.assertIn("Note: Something here is the same as this computer's name", said)
        self.assertNotIn(PERSON, said)

    def test_the_same_name_on_a_new_line_is_refused(self):
        self.shipped("the %s\n" % PERSON)
        self.add("notes.md", "the %s\nrun by %s\n" % (PERSON, PERSON))
        for how in ((), ("--staged",)):
            code, said = self.check(*how)
            self.assertEqual(code, 1)
            self.assertIn("notes.md:2  private-word", said)
            self.assertNotIn("notes.md:1", said)

    def test_a_name_from_the_settings_or_the_list_is_refused_wherever_it_was(self):
        self.shipped("the heron\n")
        self.assertIn("notes.md:1  private-word", self.check()[1])

    def test_without_a_known_main_branch_an_old_name_is_refused(self):
        self.shipped("the %s\n" % PERSON)
        self.git("update-ref", "-d", "refs/remotes/origin/main")
        self.assertEqual(self.check()[0], 1)

    def test_a_common_or_short_name_is_no_private_word(self):
        del self.environ["CI"]
        self.settings({})
        for name in ("worker", "you", "admin"):
            with mock.patch("getpass.getuser", return_value=name):
                self.add("notes.md", name + "\n")
                self.assert_clean()


class Changes(BoundaryTest):
    def test_staged_looks_only_at_what_the_commit_adds(self):
        self.add("notes.md", "one\n%s\n" % HOME)
        self.commit()
        self.add("notes.md", "zero\none\n%s\n" % HOME)
        self.assert_clean("--staged")
        self.add("notes.md", "zero\none\n%s\n%s/new\n" % (HOME, HOME))
        said = self.check("--staged")[1]
        self.assertIn("notes.md:4", said)
        self.assertNotIn("notes.md:3", said)

    def test_staged_looks_at_what_is_added_and_not_at_the_disk(self):
        self.add("notes.md", HOME + "\n")
        self.write("notes.md", "clean\n")
        self.assertEqual(self.check("--staged")[0], 1)
        self.assert_clean()

    def test_staged_works_before_the_first_commit_and_with_nothing_staged(self):
        self.assert_clean("--staged")
        self.add("notes.md", HOME + "\n")
        self.assertEqual(self.check("--staged")[0], 1)

    def test_taking_a_leak_out_is_not_a_finding(self):
        self.add("notes.md", HOME + "\n")
        self.add("settings.json", "{}\n")
        self.commit()
        self.add("notes.md", "clean\n")
        self.git("rm", "-qf", "settings.json")
        self.assert_clean("--staged")

    def test_a_range_finds_what_one_commit_added_and_a_later_one_took_out(self):
        first = self.commit("Start")
        self.add("notes.md", "%s\n" % OUR_KEY)
        leaky = self.commit("Oops")
        self.add("notes.md", "clean\n")
        self.commit("Better")
        self.assert_clean()
        code, said = self.check("--range", "%s..HEAD" % first)
        self.assertEqual(code, 1)
        self.assertIn("commit %s notes.md:1  api-key" % leaky[:10], said)
        self.assertEqual(said.count("api-key"), 1)

    def test_the_history_holds_the_very_first_commit_too(self):
        self.add("notes.md", OUR_KEY + "\n")
        first = self.commit("Start for " + HOME)
        self.add("notes.md", "clean\n")
        self.commit("Better")
        said = self.check("--history")[1]
        self.assertIn("commit %s notes.md:1  api-key" % first[:10], said)
        self.assertIn("commit %s message:1  home-path" % first[:10], said)

    def test_a_range_reads_the_messages(self):
        first = self.commit("Start")
        self.commit("Works on\n\n%s/code" % HOME)
        self.assertIn("message:3  home-path", self.check("--range", "%s..HEAD" % first)[1])

    def test_a_merge_is_judged_by_what_it_adds_itself(self):
        self.add("a.md", "a\n")
        self.commit("Start")
        self.git("checkout", "-q", "-b", "side")
        self.add("b.md", "b\n")
        side = self.commit("Side")
        self.git("checkout", "-q", "main")
        self.add("old.md", HOME + "\n")
        self.commit("An old leak on main")
        self.git("checkout", "-q", "side")
        self.git("merge", "-q", "--no-commit", "main")
        self.git("commit", "-q", "-m", "Merge")
        self.assertEqual(self.check("--range", "main..side")[1], "")
        self.git("reset", "-q", "--hard", side)
        self.git("merge", "-q", "--no-commit", "main")
        self.add("b.md", "b\n%s\n" % OUR_KEY)
        self.git("commit", "-q", "-m", "Merge with more")
        self.assertIn("b.md:2  api-key", self.check("--range", "main..side")[1])

    def test_a_range_that_cannot_be_read_is_no_pass(self):
        self.commit()
        for text in ("HEAD", "gone..HEAD", "..HEAD", "HEAD..", "a...b", "--all..HEAD"):
            with self.subTest(range=text):
                self.assertEqual(self.check("--range=" + text)[0], 2)

    def test_a_message_is_checked(self):
        path = self.write("message", "Fix it for %s%sfastmail.com\n" % (PERSON, AT), folder=self.folder)
        code, said = self.check("--message", path)
        self.assertEqual(code, 1)
        self.assertIn("commit message:1  email", said)

    def test_people_may_sign_a_message_with_their_own_name_and_address(self):
        signed = "Fix it\n\nCo-Authored-By: Rowan Oak <%s%sfastmail.com>\n" % (PERSON, AT)
        path = self.write("message", signed, folder=self.folder)
        self.environ.pop("CI")
        self.write("settings/settings.json", "{}", folder=self.environ["LIGHTKEEPER_HOME"])
        with mock.patch("getpass.getuser", return_value=PERSON):
            self.assert_clean("--message", path)
            self.write("message", signed + "Signed-off-by: %s\n" % OUR_KEY, folder=self.folder)
            self.assertIn("api-key", self.check("--message", path)[1])

    def test_lines_git_takes_out_of_a_message_do_not_count(self):
        path = self.write("message", "Fix it\n# On branch %s\n# ------------------------ >8 ------------------------\n+%s\n"
                          % (HOME, HOME), folder=self.folder)
        self.assert_clean("--message", path)

    def test_a_private_word_in_the_name_or_email_of_a_commit_is_refused(self):
        self.environ["LIGHTKEEPER_PRIVATE_WORDS"] = self.write("words.txt", "bramblewick\n", folder=self.folder)
        first = self.commit()
        for key, value in (("user.name", "Kim Bramblewick"), ("user.email", "1+bramblewick" + AT + "users.noreply.github.com")):
            with self.subTest(key=key):
                self.git("config", "user.name", "You")
                self.git("config", "user.email", MAIL)
                self.git("config", key, value)
                code, said = self.check("--staged")
                self.assertEqual(code, 1)
                self.assertIn("the name and email on this commit  private-word", said)
                made = self.commit()
                for how in (("--range", first + ".." + made), ("--history",)):
                    code, said = self.check(*how)
                    self.assertEqual(code, 1)
                    self.assertIn("commit %s name and email  private-word" % made[:10], said)
                    self.assertNotIn("ramblewick", said)

    def test_an_email_that_is_no_noreply_address_is_a_warning_and_not_shown(self):
        self.git("config", "user.email", "kim" + AT + "bramblewick.co")
        first = self.commit()
        self.commit()
        for how in (("--staged",), ("--range", first + "..HEAD"), ("--history",)):
            code, said = self.check(*how)
            self.assertEqual(code, 0)
            self.assertEqual(said.count("not a noreply address"), 1)
            self.assertNotIn("bramblewick", said)

    def test_a_message_that_is_missing_is_no_pass(self):
        self.assertEqual(self.check("--message", os.path.join(self.folder, "gone"))[0], 2)

    def test_outside_a_repository_nothing_passes(self):
        self.repo = os.path.join(self.folder, "home")
        os.mkdir(self.repo)
        self.assertEqual(self.check()[0], 2)


class AllowList(BoundaryTest):
    TEXT = "/Vol" + "umes/Demo"

    def allow(self, *lines):
        self.add("tools/boundary-allow.txt", "# rule  path  text  # reason\n" + "".join(line + "\n" for line in lines))

    def test_an_entry_allows_one_text_in_one_file(self):
        self.allow("volume  a.md  %s  # a made-up drive" % self.TEXT)
        self.add("a.md", self.TEXT + "/x\n")
        self.assert_clean()
        self.assert_clean("--staged")
        self.add("b.md", self.TEXT + "/x\n")
        self.add("a.md", self.TEXT + "/x\n" + self.TEXT + "2\n")
        said = self.check()[1]
        self.assertIn("b.md:1  volume", said)
        self.assertIn("a.md:2  volume", said)

    def test_the_list_may_not_carry_a_leak_of_its_own(self):
        self.allow("volume  a.md  %s  # a made-up drive on %s" % (self.TEXT, HOME))
        self.add("a.md", self.TEXT + "\n")
        self.assertIn("tools/boundary-allow.txt:2  home-path", self.check()[1])

    def test_an_address_of_a_private_network_can_be_allowed_in_tests_and_docs_only(self):
        address = "10.1" + ".2.3"
        self.allow("ip  tests/a.py  %s  # invented" % address, "ip  docs/a.md  %s  # invented" % address)
        self.add("tests/a.py", address + "\n")
        self.add("docs/a.md", address + "\n")
        self.assert_clean()
        self.allow("ip  worker/a.py  %s  # invented" % address)
        code, said = self.check()
        self.assertEqual(code, 2)
        self.assertIn("outside tests and docs", said)

    def test_an_entry_that_allows_nothing_must_go(self):
        self.allow("volume  a.md  %s  # gone" % self.TEXT)
        self.assertIn("tools/boundary-allow.txt:2  stale-allow", self.check()[1])

    def test_a_picture_can_be_allowed(self):
        self.allow("image  tests/tiny.png  -  # four bytes, made by a test")
        self.add("tests/tiny.png", b"\x89PNG\0")
        self.assert_clean()

    def test_keys_and_private_files_can_never_be_allowed(self):
        for rule in ("api-key", "private-key", "file-name", "private-word", "settings-folder", "state-folder"):
            with self.subTest(rule=rule):
                self.allow("%s  a.md  x  # please" % rule)
                self.assertEqual(self.check()[0], 2)

    def test_an_entry_needs_a_reason_and_a_rule_that_exists(self):
        for line in ("volume  a.md  x", "volume  a.md  x  # ", "volume a.md x # one space", "made-up  a.md  x  # why"):
            with self.subTest(line=line):
                self.allow(line)
                code, said = self.check()
                self.assertEqual(code, 2)
                self.assertIn("line 2", said)


class Hooks(BoundaryTest):
    """The real thing: the hooks as git runs them, in a clone that has the tools."""

    def setUp(self):
        super().setUp()
        os.environ["LIGHTKEEPER_HOME"] = self.environ["LIGHTKEEPER_HOME"]
        os.environ["CI"] = "true"
        shutil.copytree(os.path.join(REPO_ROOT, "tools"), os.path.join(self.repo, "tools"), ignore=shutil.ignore_patterns("__pycache__"))
        self.write("tools/boundary-allow.txt", "")
        self.git("add", ".")
        self.commit("Start")
        self.remote = os.path.join(self.folder, "remote.git")
        self.git("init", "-q", "--bare", "-b", "main", self.remote)
        self.git("remote", "add", "origin", self.remote)
        self.git("push", "-q", "origin", "main")

    def install(self):
        done = subprocess.run([sys.executable, "-I", os.path.join(self.repo, "tools", "boundary.py"), "install"], cwd=self.repo,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
        return done.returncode, done.stdout

    def test_a_leak_is_stopped_at_the_commit(self):
        self.assertEqual(self.install()[0], 0)
        self.add("notes.md", HOME + "\n")
        done = self.git("commit", "-m", "Notes", check=False)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("notes.md:1  home-path", done.stdout)
        self.add("notes.md", "~/code\n")
        self.git("commit", "-q", "-m", "Notes")

    def test_a_commit_of_one_path_is_checked_too(self):
        self.install()
        self.add("notes.md", "fine\n")
        self.git("commit", "-q", "-m", "Notes")
        self.write("notes.md", HOME + "\n")
        self.assertNotEqual(self.git("commit", "-m", "Notes", "notes.md", check=False).returncode, 0)

    def test_a_leak_in_the_message_is_stopped(self):
        self.install()
        done = self.git("commit", "--allow-empty", "-m", "For " + HOME, check=False)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("commit message:1  home-path", done.stdout)

    def test_a_push_is_stopped_for_a_leak_that_a_later_commit_took_out(self):
        self.add("notes.md", OUR_KEY + "\n")
        self.commit("Oops")
        self.add("notes.md", "clean\n")
        self.commit("Better")
        self.install()
        for branch in ("main", "main:new-branch"):
            with self.subTest(branch=branch):
                done = self.git("push", "origin", branch, check=False)
                self.assertNotEqual(done.returncode, 0)
                self.assertIn("notes.md:1  api-key", done.stdout)

    def test_a_clean_push_a_deleted_branch_and_a_tag_go_through(self):
        self.install()
        self.add("notes.md", "clean\n")
        self.git("commit", "-q", "-m", "Notes")
        self.git("push", "-q", "origin", "main", "main:other")
        self.git("push", "-q", "origin", ":other")
        self.git("tag", "-a", "v1", "-m", "The first")
        self.git("push", "-q", "origin", "v1")

    def test_a_leak_in_the_message_of_a_tag_is_stopped(self):
        self.install()
        self.git("tag", "-a", "v1", "-m", "From " + HOME)
        self.assertIn("the tag's message:1  home-path", self.git("push", "origin", "v1", check=False).stdout)

    def test_the_hooks_work_in_a_second_worktree(self):
        self.install()
        other = os.path.join(self.folder, "other")
        self.git("worktree", "add", "-q", "-b", "side", other)
        self.write("notes.md", HOME + "\n", folder=other)
        self.git("add", ".", folder=other)
        self.assertNotEqual(self.git("commit", "-m", "Notes", folder=other, check=False).returncode, 0)

    def test_installing_twice_is_fine(self):
        self.assertEqual(self.install()[0], 0)
        self.assertEqual(self.install(), (0, "Already installed.\n"))

    def test_other_hooks_are_left_alone_and_the_way_to_add_ours_is_said(self):
        self.write(".git/hooks/pre-commit", "#!/bin/sh\n")
        code, said = self.install()
        self.assertEqual(code, 2)
        self.assertIn("--staged", said)
        os.remove(os.path.join(self.repo, ".git/hooks/pre-commit"))
        self.git("config", "core.hooksPath", "elsewhere")
        self.assertEqual(self.install()[0], 2)
        self.assertEqual(self.git("config", "core.hooksPath"), "elsewhere")


class Failures(BoundaryTest):
    def test_a_fault_in_the_check_itself_is_no_pass_and_shows_nothing_private(self):
        with mock.patch.object(boundary.Check, "whole_tree", side_effect=RuntimeError(HOME)):
            code, said = self.check()
        self.assertEqual(code, 2)
        self.assertNotIn(HOME, said)


if __name__ == "__main__":
    unittest.main()
