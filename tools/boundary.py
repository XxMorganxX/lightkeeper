#!/usr/bin/env python3
"""Keeps one person's own things out of this public repository. Run it before every commit; the hooks do that for you.
In a private copy of it (the folder private/, with its marker file) private/ may hold them, and nothing may leave.

    python3 tools/boundary.py install            run it by itself on every commit and push of this clone
    python3 tools/boundary.py                    everything tracked, contents and names
    python3 tools/boundary.py --staged           what this commit adds
    python3 tools/boundary.py --range A..B       what each commit in the range adds, with its message
    python3 tools/boundary.py --history          the same for every commit up to this one, before a repository is made public
    python3 tools/boundary.py --message FILE     one commit message

Ends with 0 when clean, 1 when it found something, 2 when it could not check, which counts as a failure.

It knows kinds of private things (home paths, keys, addresses), listed in boundary.json. Words that are private only to
you go in a list outside this repository: ~/.config/lightkeeper/private-words.txt, one regular expression a line. The
list's words are never printed, and no finding shows more than the first characters of what it found, because what this
prints may end up in a public log. A note is for you to read and does not fail the check. See docs/public-and-private.md.
"""

import argparse
import bisect
import collections
import fnmatch
import getpass
import ipaddress
import json
import os
import posixpath
import re
import shutil
import socket
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
RULES_FILE = os.path.join(HERE, "boundary.json")
ALLOW_PATH = "tools/boundary-allow.txt"
HOOKS_PATH = "tools/hooks"
HOOK_NAMES = ("pre-commit", "commit-msg", "pre-push")
# In a private copy a checkout must not be able to take the hooks away: a branch without this file would then be pushed
# with all of private/ in its history. So they are written where no checkout reaches, with a copy of this check.
KEPT_FOLDER = "lightkeeper-check"
KEPT_FILES = ("boundary.py", "boundary.json")
OUR_HOOK = "# Written by tools/boundary.py install. It is written again on the next install."
WORDS_DEFAULT = "~/.config/lightkeeper/private-words.txt"
WORDS_VARIABLE = "LIGHTKEEPER_PRIVATE_WORDS"
# A private copy (docs/public-and-private.md): this repository plus one folder with everything of one person's.
PRIVATE_FOLDER = "private"
PRIVATE = PRIVATE_FOLDER + "/"
MARKER = PRIVATE + "private-copy.json"
PRIVATE_WORDS = PRIVATE + "checks/private-words.txt"
KEY_RULES = ("private-key", "api-key")   # no repository may hold these, a private one neither
SQLITE = b"SQLite format 3\0"
LOGIN, HOST = "this computer's login name", "this computer's name"
NO_COMMIT = re.compile(r"^0+$")
TRAILER = re.compile(r"^(?:Co-authored-by|Signed-off-by|Reviewed-by|Acked-by|Tested-by|Reported-by|Helped-by): ", re.I)
PLACEHOLDER = re.compile(r"\$\{[^}]*\}?|\$\w+|\{[^}]*\}?|%[sd]|[*+]")
NUMERIC_HOST = re.compile(r"^(?:0x[0-9a-f]+|\d+)(?:\.(?:0x[0-9a-f]+|\d+))*$")   # the ip rule judges the usual ones
SCISSORS = re.compile(r"^. -+ >8 -+$", re.M)

Finding = collections.namedtuple("Finding", "where line rule excerpt")
Item = collections.namedtuple("Item", "path mode data old_datas")   # old_datas: the versions this one replaces


class CannotCheck(Exception):
    """Something kept the check from looking. Never treated as clean."""


# Git

class Git:
    def __init__(self, folder):
        self.folder = folder
        self.root = self.text("rev-parse", "--show-toplevel").rstrip("\n")
        self.folder = self.root

    def run(self, *args, **options):
        try:
            done = subprocess.run(["git", "-C", self.folder] + list(args), input=options.get("input"),
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except OSError as error:
            raise CannotCheck("git could not be started: %s" % error.strerror)
        if done.returncode not in options.get("fine", (0,)):
            raise CannotCheck("git %s failed: %s" % (args[0], done.stderr.decode("utf-8", "replace").strip()[:200]))
        return done

    def text(self, *args, **options):
        return self.run(*args, **options).stdout.decode("utf-8", "surrogateescape")

    def config(self, *args):
        return self.text("config", *args, fine=(0, 1)).strip()

    def blobs(self, shas):
        """The contents of many blobs with one git process."""
        shas = sorted(set(shas))
        if not shas:
            return {}
        out, found, at = self.run("cat-file", "--batch", input=("\n".join(shas) + "\n").encode()).stdout, {}, 0
        for sha in shas:
            end = out.index(b"\n", at)
            words = out[at:end].split()
            if words[-1] == b"missing":
                raise CannotCheck("git does not have object %s. Is this a shallow clone?" % sha[:12])
            size = int(words[2])
            found[sha] = out[end + 1:end + 1 + size]
            at = end + size + 2
        return found

    def has_commit(self, name):
        return self.run("cat-file", "-e", name + "^{commit}", fine=(0, 1, 128)).returncode == 0

    def tracked(self):
        items = []
        for entry in self.text("ls-files", "-s", "-z").split("\0"):
            if not entry:
                continue
            about, path = entry.split("\t", 1)
            mode, sha, _ = about.split()
            items.append(Item(path, mode, self._on_disk(path, mode, sha), ()))
        return items

    def _on_disk(self, path, mode, sha):
        """The file as it is now, and as it was added when it is not on the disk."""
        full = os.path.join(self.root, path)
        if mode == "160000":
            return b""
        try:
            if mode == "120000":
                return os.fsencode(os.readlink(full))
            with open(full, "rb") as handle:
                return handle.read()
        except OSError:
            return self.blobs([sha])[sha]

    def staged(self):
        head = "HEAD" if self.has_commit("HEAD") else self.text("hash-object", "-t", "tree", "--stdin", input=b"").strip()
        return self._changed(self.text("diff-index", "--cached", "--raw", "-r", "-z", "--no-abbrev", "--no-renames", head))

    def added_by(self, commit):
        """What a commit adds. For a merge, only what none of its parents had."""
        return self._changed(self.text("diff-tree", "--root", "--raw", "-r", "-c", "-z", "--no-abbrev", "--no-renames",
                                       "--no-commit-id", commit))

    def _changed(self, raw):
        fields, changes = raw.split("\0"), []
        for about, path in zip(fields[::2], fields[1::2]):
            parents = len(about) - len(about.lstrip(":"))
            words = about[parents:].split()
            modes, shas = words[:parents + 1], words[parents + 1:2 * parents + 2]
            if modes[-1] == "000000":
                continue
            old = [sha for sha, mode in zip(shas[:-1], modes[:-1]) if mode not in ("000000", "160000")]
            changes.append((path, modes[-1], shas[-1], old))
        wanted = [sha for _, mode, sha, old in changes for sha in old + ([sha] if mode != "160000" else [])]
        blobs = self.blobs(wanted)
        return [Item(path, mode, blobs.get(sha, b""), tuple(blobs[one] for one in old)) for path, mode, sha, old in changes]

    def commits(self, *names):
        return self.text("rev-list", "--reverse", *names).split()

    def shipped(self):
        """The commit everybody else already has: the main branch of where this clone came from. None when that is unknown."""
        for name in ("refs/remotes/upstream/HEAD", "refs/remotes/origin/HEAD", "refs/remotes/origin/main"):
            if self.has_commit(name):
                return name
        return None

    def contents_at(self, commit):
        """Path to content of every file in a commit."""
        shas = {}
        for entry in self.text("ls-tree", "-r", "-z", commit).split("\0"):
            about, tab, path = entry.partition("\t")
            if tab and about.split()[1] == "blob":
                shas[path] = about.split()[2]
        blobs = self.blobs(shas.values())
        return {path: blobs[sha] for path, sha in shas.items()}

    def people(self, commit):
        """Everybody a commit names for good, as (name, email): who wrote it and who committed it."""
        fields = self.text("show", "-s", "--no-show-signature", "--format=%an%x00%ae%x00%cn%x00%ce", commit).rstrip("\n").split("\0")
        return list(dict.fromkeys(zip(fields[::2], fields[1::2])))

    def people_of_the_next_commit(self):
        found = []
        for name in ("GIT_AUTHOR_IDENT", "GIT_COMMITTER_IDENT"):
            # Without a name set, git itself refuses the commit and says how to set one.
            match = re.match(r"(.*?) ?<([^>]*)>", self.text("var", name, fine=(0, 1, 128)))
            found += [match.groups()] if match else []
        return list(dict.fromkeys(found))

    def message(self, commit):
        return self.text("log", "-1", "--format=%B", commit)

    def all_private(self, *args):
        """Whether a change touches private/ and nothing else. A change that touches nothing is not known to."""
        paths = [path for path in self.text(*args).split("\0") if path.strip("\n")]
        return bool(paths) and all(path.lstrip("\n").startswith(PRIVATE) for path in paths)

    def staged_is_all_private(self):
        return self.has_commit("HEAD") and self.all_private("diff", "--cached", "--name-only", "--no-renames", "-z", "HEAD")

    def commit_is_all_private(self, commit):
        """Against the first parent, so that a merge counts for all it brings."""
        return self.all_private("log", "-1", "--diff-merges=first-parent", "--name-only", "--no-renames", "--format=", "-z",
                                commit)

    def remotes(self):
        """{name: address} of the remotes of this clone."""
        found = {}
        for line in self.config("--get-regexp", r"^remote\..*\.url$").splitlines():
            key, _, url = line.partition(" ")
            found.setdefault(key[len("remote."):-len(".url")], url)
        return found

    def marker(self, commit=None):
        """(mode, content) of the marker file as git tracks it, in the index or in a commit. None when it is not there."""
        listed = self.text("ls-tree", "-z", commit, "--", MARKER) if commit else self.text("ls-files", "-s", "-z", "--", MARKER)
        about = listed.partition("\t")[0].split()
        if not about:
            return None
        sha = about[2] if commit else about[1]
        return about[0], self.blobs([sha])[sha]

    def commits_with_the_marker(self, also, where="--all"):
        """Every commit of any branch here, or of what is being pushed, that added or changed the marker. Newest first."""
        return self.text("log", where, *also, "--format=%H", "--diff-filter=AMT", "--", MARKER).split()


# A private copy

def repository_of(url, root):
    """(server, path) of an address, so that the ways to write one repository are one. ("", folder) for a folder."""
    url = url.strip()
    match = re.match(r"^([A-Za-z][A-Za-z0-9+.-]*)://(?:[^/@]*@)?([^/]*)(/.*)?$", url)
    if match and match.group(1).lower() != "file":
        server, path = match.group(2).lower(), match.group(3) or ""
    elif match:
        server, path = "", match.group(3) or ""
    else:
        match = re.match(r"^(?:[^/@:]+@)?([^/:@]{2,}):(?!//)(.*)$", url)
        server, path = (match.group(1).lower(), match.group(2)) if match else ("", url)
    if not server:
        return "", os.path.realpath(os.path.join(root, os.path.expanduser(path)))
    server = {"ssh.github.com:443": "github.com", "ssh.github.com": "github.com", "www.github.com": "github.com"}.get(server, server)
    server = re.sub(r":(?:22|443)$", "", server)
    path = re.sub(r"\.git$", "", path.strip("/"), flags=re.I)
    return server, path.lower() if server == "github.com" else path


def is_public(url, rules, root):
    """Whether this may be the public repository. A name that ssh knows a server by, without a dot, could be any."""
    server, path = repository_of(url, root)
    for one in rules.data["public_repositories"]:
        public_server, public_path = repository_of(one, root)
        if path.lower() == public_path.lower() and (server.split(":")[0] == public_server or public_server and "." not in server
                                                    and server):
            return True
    return False


def address_in_marker(found, rules, root):
    """(the address of the private repository, None), or (None, why the marker is not believed)."""
    mode, data = found
    if not mode.startswith("100"):
        return None, "it is not a plain file"
    try:
        value = json.loads(data.decode("utf-8"))
    except ValueError:
        value = None
    if not isinstance(value, dict) or value.get("private_copy") != 1 or not isinstance(value.get("remote"), str) \
            or not value["remote"].strip():
        return None, 'it does not read {"private_copy": 1, "remote": "the address of your private repository"}'
    if is_public(value["remote"], rules, root):
        return None, "the address in it is the public repository"
    return value["remote"].strip(), None


def private_copy(git, rules):
    """(the address of the private repository, None) in a private copy. (None, None) elsewhere. (None, a note) when there
    is a marker that is not believed: then this clone is checked as a public one."""
    found = git.marker()
    if found is None:
        return None, None
    address, why = address_in_marker(found, rules, git.root)
    origin = git.remotes().get("origin")
    if address and origin and is_public(origin, rules, git.root):
        address, why = None, "origin is the public repository here, so this is a public clone"
    if address:
        return address, None
    return None, "%s does not count, and this clone is checked as a public one: %s." % (MARKER, why)


# The rules

class Rules:
    def __init__(self, path=RULES_FILE):
        with open(path, encoding="utf-8") as handle:
            self.data = json.load(handle)
        self.patterns = {name: [(needed, re.compile(one)) for needed, one in many] for name, many in self.data["patterns"].items()}
        self.instead = self.data["instead"]
        self.networks = [ipaddress.ip_network(one) for one in self.data["ip_allowed"]]
        self.embedded = [(needed, re.compile(one)) for needed, one in self.data["embedded_file"]]
        self.commit_email = re.compile(self.data["commit_email"], re.I)
        self.lower = {key: {word.lower() for word in self.data[key]} for key in
                      ("invented_people", "invented_hosts", "invented_passwords", "code_not_hosts", "known_domains", "customer_domains")}

    # Text. Each of these yields (rule, position, matched text).

    def in_text(self, text):
        yield from self.certain_in_text(text)
        for name in ("volume", "url-password"):
            for match in self._all(name, text):
                if name == "volume":
                    yield "volume", match.start(), match.group()
                elif not self._is_placeholder(match.group(1)):
                    yield "api-key", match.start(1), match.group(1)
        for match in self._all("email", text):
            if not self._inside_url(text, match.start()) and not self._email_is_fine(match):
                yield "email", match.start(), match.group()
        yield from self._hosts(text)
        for match in self._all("ipv4", text):
            if self._address_is_private(match.group(1)):
                yield "ip", match.start(), match.group()
        for match in self._all("ipv6", text):
            if self._address_is_private(match.group(1)):
                yield "ip", match.start(), match.group()

    def certain_in_text(self, text):
        """The rules exact enough to be used on a file that is not text, such as a picture with a path in its notes."""
        for match in self._all("home-path", text):
            if match.group(1).rstrip(".").lower() not in self.lower["invented_people"]:
                yield "home-path", match.start(), match.group()
        for rule in ("private-key", "api-key"):
            for match in self._all(rule, text):
                yield rule, match.start(), match.group()

    def _all(self, name, text):
        for needed, pattern in self.patterns[name]:
            if needed in text:
                yield from pattern.finditer(text)

    def _is_placeholder(self, word):
        port = word.isdigit() and len(word) <= 5
        return port or word.lower() in self.lower["invented_passwords"] or bool(re.search(r"[${}%<>()\[\]\\*]", word))

    @staticmethod
    def _inside_url(text, start):
        before = re.split(r"[\s'\"`<>]", text[max(0, start - 120):start])[-1]
        return re.search(r"://[^/]*$", before) is not None

    def _email_is_fine(self, match):
        person, domain = match.group().split("@")[0].lower(), match.group(1).lower()
        labels = domain.split(".")
        if len(labels) == 2 and labels[1] in self.data["file_endings_not_domains"] or self._is_reserved(domain):
            return True
        return person in ("git", "noreply", "no-reply") and self._is_known(domain)

    @staticmethod
    def _is_reserved(domain):
        """Names that can never be a real place: example.com and the like, and .test, .example, .invalid."""
        labels = domain.lower().rstrip(".").split(".")
        return labels[-1] in ("example", "test", "invalid", "localhost") or (len(labels) > 1 and labels[-2] == "example")

    def _is_known(self, domain):
        """The longest name listed decides. Of a site where every customer has a name of their own, only the bare site is known."""
        labels = domain.lower().rstrip(".").split(".")
        for at in range(len(labels)):
            name = ".".join(labels[at:])
            if name in self.lower["customer_domains"]:
                return at == 0
            if name in self.lower["known_domains"]:
                return True
        return False

    def _hosts(self, text):
        for match in self._all("url", text):
            host = PLACEHOLDER.sub("*", match.group(1).replace("\\", "")).rsplit("@", 1)[-1]
            # The part after a placeholder still tells: https://${name}.corp.example
            host = re.split(r"[:(\[?#]", host)[0].split("*")[-1].strip(".").lower()
            if not re.match(r"^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$", host) or NUMERIC_HOST.match(host):
                continue
            if "." not in host and (host in self.lower["invented_hosts"] or len(host) < 3):
                continue
            if not self._is_reserved(host) and not self._is_known(host):
                yield "host", match.start(1), host
        for match in self._all("private-page", text):
            yield "host", match.start(), match.group()
        for match in self._all("private-network-name", text):
            name = match.group(1).lower()
            if name not in self.lower["code_not_hosts"] and name.split(".")[0] not in self.lower["invented_hosts"]:
                yield "host", match.start(), match.group(1)
        for match in self._all("ssh-target", text):
            if match.group(1).lower() not in self.lower["invented_people"] \
                    and match.group(2).lower() not in self.lower["invented_hosts"]:
                yield "host", match.start(1), "%s@%s" % match.groups()

    def _address_is_private(self, text):
        try:
            address = ipaddress.ip_address(text)
        except ValueError:
            return False
        return not any(address in network for network in self.networks if network.version == address.version)

    def files_packed_in(self, text):
        """The start of every picture or other file that is packed into this text: (position, matched text)."""
        for needed, pattern in self.embedded:
            if needed in text:
                for match in pattern.finditer(text):
                    yield match.start(), match.group()

    # Names

    def in_name(self, path):
        """The rule a path breaks by its name alone, or None."""
        folders, name = path.lower().split("/")[:-1], path.lower().split("/")[-1]
        if set(folders) & set(self.data["folders_refused"]) or folders[:1] and folders[0] in self.data["root_folders_refused"]:
            return "file-name"
        fine = self.data["names_fine"] + (self.data["names_fine_in_tests"] if folders[:1] == ["tests"] else [])
        if self._matches(name, fine):
            return None
        return "file-name" if self._matches(name, self.data["names_refused"]) else None

    def in_private_name(self, path):
        """The same for a path under private/ of a private copy: only what no repository may hold."""
        folders, name = path.lower().split("/")[1:-1], path.lower().split("/")[-1]
        if set(folders) & set(self.data["private_folders_refused"]):
            return "file-name"
        if self._matches(name, self.data["names_fine"]):
            return None
        return "file-name" if self._matches(name, self.data["private_names_refused"]) else None

    @staticmethod
    def _matches(name, patterns):
        return any(fnmatch.fnmatchcase(name, pattern) for pattern in patterns)

    def is_picture(self, path):
        return path.lower().rsplit(".", 1)[-1] in self.data["image_endings"]

    def may_be_unreadable(self, path):
        return path.startswith(tuple(self.data["unreadable_fine_in"]))


# Words that are private to one person

class PrivateWords:
    """Regular expressions with the name of the list each comes from. The expressions themselves are never shown."""

    def __init__(self, entries=()):
        self.entries = list(entries)

    def in_text(self, text, own_names=True):
        for source, pattern, is_own_name in self.entries:
            if is_own_name and not own_names:
                continue
            for match in pattern.finditer(text):
                yield source, match.start()

    def hide(self, text):
        for _, pattern, _ in self.entries:
            text = pattern.sub("[private]", text)
        return text

    def in_binary(self, text):
        """Only plain names: a short expression from a list would match the noise of a picture."""
        for source, pattern, is_own_name in self.entries:
            if is_own_name and pattern.search(text):
                yield source


def read_word_lists(root, environ, private=False):
    named = environ.get(WORDS_VARIABLE)
    paths = [os.path.expanduser(one) for one in (named.split(os.pathsep) if named else [WORDS_DEFAULT]) if one]
    # The list of a private copy is found by itself. Where the copy is not believed, it only makes the check stricter.
    own = os.path.join(root, PRIVATE_WORDS)
    if os.path.lexists(own):
        paths = [path for path in paths if os.path.realpath(path) != os.path.realpath(own)] + [own]
    entries = []
    for path in paths:
        if is_inside(path, root) and path != own and not (private and is_inside(path, os.path.join(root, PRIVATE_FOLDER))):
            raise CannotCheck("your list of private words lies inside this checkout. Keep it outside, such as at %s" % WORDS_DEFAULT)
        try:
            with open(path, encoding="utf-8") as handle:
                lines = handle.read().splitlines()
        except FileNotFoundError:
            if named:
                raise CannotCheck("%s names a list that is not there" % WORDS_VARIABLE)
            if os.path.islink(path):   # somebody put it there, so they count on it
                raise CannotCheck("your list of private words is a link to a file that is not there")
            continue
        except (OSError, UnicodeDecodeError):
            raise CannotCheck("your list of private words could not be read")
        for number, line in enumerate(lines, 1):
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            try:
                pattern = re.compile(line.strip(), re.I | re.M)
            except re.error:
                raise CannotCheck("line %d of your list of private words is not a regular expression" % number)
            if pattern.search(""):
                raise CannotCheck("line %d of your list of private words matches everything" % number)
            entries.append(("a word from your list %s" % os.path.basename(path), pattern, False))
    return entries


def settings_folder(environ):
    """The folder named in the environment, or the usual one. The state folder can name another, but it is never read."""
    if environ.get("LIGHTKEEPER_SETTINGS"):
        return os.path.expanduser(environ["LIGHTKEEPER_SETTINGS"])
    return os.path.join(home_folder(environ), "settings")


def home_folder(environ):
    return os.path.expanduser(environ.get("LIGHTKEEPER_HOME") or "~/.lightkeeper")


def names_of_this_machine(git, rules, environ, private=False):
    """What would give this person away even without a list. Not in CI, where login and host are nobody's."""
    if environ.get("CI"):
        return []
    try:
        login = getpass.getuser()
    except (KeyError, OSError, ImportError):
        login = ""
    names = [(LOGIN, login), (HOST, socket.gethostname().split(".")[0]),
             ("your git email", git.config("user.email"))]
    names += [("a name from your settings", name) for name in names_in_all_settings(git.root, environ, private) or ()
              if not is_this_repository(git, name)]
    common = {word.lower() for word in rules.data["words_too_common"]}
    return [(source, re.compile(r"(?<![A-Za-z0-9])%s(?![A-Za-z0-9])" % re.escape(name), re.I), True) for source, name in names
            if len(name) >= rules.data["word_min_chars"] and name.lower() not in common]


def names_in_all_settings(root, environ, private):
    """Those of the settings folder, and of private/ in a private copy, which is one. None when neither is there."""
    folders = [settings_folder(environ)] + ([os.path.join(root, PRIVATE_FOLDER)] if private else [])
    found = [names for names in map(names_in_settings, folders) if names is not None]
    return [name for names in found for name in names] if found else None


def names_in_settings(folder):
    """Machine names, ssh targets and repositories. The settings file is the only file read, never the state folder.
    None when there is no such file."""
    try:
        with open(os.path.join(folder, "settings.json"), encoding="utf-8") as handle:
            settings = json.load(handle)
    except (FileNotFoundError, NotADirectoryError):
        return None
    except (OSError, ValueError):
        raise CannotCheck("your settings.json could not be read, so the names in it cannot be looked for")
    if not isinstance(settings, dict):
        return []
    names = []
    machines = settings.get("machines")
    for name, machine in (machines.items() if isinstance(machines, dict) else ()):
        names.append(name)
        if isinstance(machine, dict):
            names += [machine["ssh"]] if isinstance(machine.get("ssh"), str) else []
            names += [repo for repo in (machine.get("repos") or {}) if isinstance(repo, str)]
    projects = settings.get("projects")
    names += [name for name in (projects if isinstance(projects, dict) else ()) if "/" in name]
    return [name for name in names if name != "//"]


def is_this_repository(git, name):
    remotes = git.config("--get-regexp", r"^remote\..*\.url$").lower()
    return "/" in name and re.search(r"[/:]%s(?:\.git)?$" % re.escape(name.lower()), remotes, re.M) is not None


def is_inside(path, folder):
    path, folder = os.path.realpath(path), os.path.realpath(folder)
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


# What may stay

def read_allowed(root, rules):
    """The entries of boundary-allow.txt: (rule, path, text) and the line each is on."""
    try:
        with open(os.path.join(root, ALLOW_PATH), encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except FileNotFoundError:
        return {}
    entries = {}
    for number, line in enumerate(lines, 1):
        if not line.strip() or line.startswith("#"):
            continue
        entry, _, reason = line.partition(" # ")
        fields = re.split(r"\s{2,}", entry.strip())
        if len(fields) != 3 or not reason.strip():
            raise CannotCheck("%s line %d is not: rule  path  text  # reason" % (ALLOW_PATH, number))
        if fields[0] in rules.data["never_allowed"]:
            raise CannotCheck("%s line %d allows %s, which can never be allowed" % (ALLOW_PATH, number, fields[0]))
        if fields[0] not in rules.instead:
            raise CannotCheck("%s line %d names a rule that does not exist" % (ALLOW_PATH, number))
        if fields[0] == "ip" and is_private_network(fields[2]) \
                and not fields[1].startswith(tuple(rules.data["private_ip_allowed_in"])):
            raise CannotCheck("%s line %d allows an address of a private network outside tests and docs" % (ALLOW_PATH, number))
        entries[tuple(fields)] = number
    return entries


def is_private_network(text):
    try:
        return ipaddress.ip_address(text).is_private
    except ValueError:
        return False


# The check

class Check:
    def __init__(self, git, environ, rules=None):
        self.git, self.environ, self.rules = git, environ, rules or Rules()
        self.allowed = read_allowed(git.root, self.rules)
        address, note = private_copy(git, self.rules)
        self.private = address is not None
        self.words = PrivateWords(read_word_lists(git.root, environ, self.private)
                                  + names_of_this_machine(git, self.rules, environ, self.private))
        self.used, self.findings, self.look_at, self.notes, self.shipped = set(), [], [], [note] if note else [], {}
        if not environ.get("CI") and names_in_all_settings(git.root, environ, self.private) is None:
            self.notes.append("The names in your settings were not looked for: no settings.json in the usual folder. "
                              "If yours is somewhere else, name the folder in LIGHTKEEPER_SETTINGS.")

    def add(self, where, line, rule, matched, path=None):
        """Keep a finding unless it is allowed. An allowed text may also stand in the list that allows it."""
        entry = (rule, path, matched or "-")
        if entry in self.allowed:
            self.used.add(entry)
            return
        if path == ALLOW_PATH and any(rule == one[0] and matched == one[2] for one in self.allowed):
            return
        self.findings.append(Finding(self.words.hide(where), line, rule, self._excerpt(matched)))

    def _excerpt(self, matched):
        """The start of what was found, or nothing when even that would show a private word."""
        if not matched or self.words.hide(matched) != matched:
            return ""
        return matched[:min(self.rules.data["excerpt_chars"], len(matched) // 2)] + "..."

    def items(self, items, prefix="", new=False):
        for item in items:
            self.item(item, prefix, new)

    def item(self, item, prefix, new):
        path, where = item.path, prefix + item.path
        if self.private and path.startswith(PRIVATE):
            self.private_item(item, where)
            return
        rule = self.rules.in_name(path)
        if rule:
            self.add(where, 0, rule, None, path)
        self._words_and_rules(path, where, path, None, in_name=True)
        if item.mode == "160000":
            self.add(where, 0, "link", None, path)
            return
        if len(item.data) > self.rules.data["max_bytes"]:
            self.add(where, 0, "size", None, path)
        if item.mode == "120000" and leaves_the_repository(item):
            self.add(where, 0, "link", None, path)
        text = as_text(item.data)
        if self.rules.is_picture(path) or text is None:
            if not self.rules.may_be_unreadable(path):
                self.add(where, 0, "image", None, path)
            elif new:
                self.look_at.append(where)
        if text is None:
            noise = item.data.replace(b"\0", b"").decode("latin-1")
            for rule, _, matched in self.rules.certain_in_text(noise):
                self.add(where, 0, rule, matched, path)
            for source in self.words.in_binary(noise):
                if source in (LOGIN, HOST) and self.shipped.get(path) == item.data:
                    self.note_shipped_name(source)
                else:
                    self.add_word(where, 0, source)
            return
        old_texts = [as_text(data) or "" for data in item.old_datas]
        for position, matched in self.rules.files_packed_in(text):
            if any(matched in old for old in old_texts):
                continue
            if not self.rules.may_be_unreadable(path):
                self.add(where, text.count("\n", 0, position) + 1, "image", None, path)
            elif new and where not in self.look_at:
                self.look_at.append(where)
        old_lines = {line for old in old_texts for line in old.split("\n")}
        self._words_and_rules(text, where, path, old_lines)

    def private_item(self, item, where):
        """Under private/ of a private copy: it is one person's, so only what no repository may hold counts."""
        path = item.path
        rule = self.rules.in_private_name(path) or ("file-name" if item.data.startswith(SQLITE) else None)
        if rule:
            self.add(where, 0, rule, None, path)
        self._keys(path, where, path, set(), in_name=True)
        if item.mode == "160000" or item.mode == "120000" and leaves_the_repository(item):
            self.add(where, 0, "link", None, path)
        if item.mode == "160000":
            return
        text = as_text(item.data)
        if text is None:
            text = item.data.replace(b"\0", b"").decode("latin-1")
        old_lines = {line for data in item.old_datas for line in (as_text(data) or "").split("\n")}
        self._keys(text, where, path, old_lines)

    def _keys(self, text, where, path, old_lines, in_name=False):
        lines = text.split("\n")
        for rule, position, matched in self.rules.in_text(text):
            number = text.count("\n", 0, position)
            if rule in KEY_RULES and lines[number] not in old_lines:
                self.add(where, 0 if in_name else number + 1, rule, matched, path)

    def _words_and_rules(self, text, where, path, old_lines, in_name=False, own_names=True):
        """Look through a text. Lines that an older version also had are not what this change adds."""
        starts = [0] + [match.end() for match in re.finditer("\n", text)]

        def line_of(position):
            number = bisect.bisect_right(starts, position)
            if old_lines:
                end = text.find("\n", position)
                if text[starts[number - 1]:end if end >= 0 else len(text)] in old_lines:
                    return None
            return 0 if in_name else number

        for rule, position, matched in self.rules.in_text(text):
            line = line_of(position)
            if line is not None and path not in self.rules.data["skip"].get(rule, ()):
                self.add(where, line, rule, matched, path)
        for source, position in self.words.in_text(text, own_names):
            line = line_of(position)
            if line is None:
                continue
            if source in (LOGIN, HOST) and self._is_shipped(path, None if in_name else self._line_at(text, position)):
                self.note_shipped_name(source)
            else:
                self.add_word(where, line, source)

    @staticmethod
    def _line_at(text, position):
        end = text.find("\n", position)
        return text[text.rfind("\n", 0, position) + 1:end if end >= 0 else len(text)]

    def _is_shipped(self, path, line):
        """Whether everybody who has this repository already has this file, or this line of it. Only filled for a look at
        the whole tree: what a commit adds is always judged."""
        return path in self.shipped and (line is None or line in (as_text(self.shipped[path]) or "").split("\n"))

    def note_shipped_name(self, source):
        note = "Something here is the same as %s. It was in this repository before, so it says nothing about you." % source
        if note not in self.notes:
            self.notes.append(note)

    def people(self, people, where):
        """The name and email on a commit are public for good. They are somebody's own, so only the list of words counts."""
        for name, email in people:
            for source, _ in self.words.in_text("%s <%s>" % (name, email), own_names=False):
                self.add_word(where, 0, source)
            note = "An email address on a commit is not a noreply address of GitHub. Whoever can see the commit can see it, " \
                   "for good. To change yours: git config user.email"
            if not self.rules.commit_email.match(email) and note not in self.notes:
                self.notes.append(note)

    def add_word(self, where, line, source):
        finding = Finding(self.words.hide(where), line, "private-word", self.words.hide(source))
        if finding not in self.findings:
            self.findings.append(finding)

    def message(self, text, where, private_only=False):
        """A commit message. People sign with their real name and address, so those lines may hold their own.
        `private_only`: of a commit of private things in a private copy, which never leaves for the public."""
        if private_only:
            self._keys(text, where, None, set())
            return
        lines = text.split("\n")
        signed = [bool(TRAILER.match(line)) for line in lines]
        self._message_part(lines, [not one for one in signed], where, own_names=True)
        self._message_part(lines, signed, where, own_names=False)

    def _message_part(self, lines, keep, where, own_names):
        text = "\n".join(line if kept else "" for line, kept in zip(lines, keep))
        if own_names:
            self._words_and_rules(text, where, None, None)
            return
        text = re.sub(r"<[^<>\s]+@[^<>\s]+>", "", text)
        self._words_and_rules(text, where, None, None, own_names=False)

    def folders(self):
        """A settings folder or a state folder in the checkout is one `git add -f` from being public, tracked or not."""
        root = self.git.root
        if is_inside(home_folder(self.environ), root):
            self.add("LIGHTKEEPER_HOME", 0, "state-folder", None)
        settings = settings_folder(self.environ)
        allowed = self.private and os.path.realpath(settings) == os.path.join(os.path.realpath(root), PRIVATE_FOLDER)
        if is_inside(settings, root) and not allowed:
            self.add("LIGHTKEEPER_SETTINGS", 0, "settings-folder", None)
        for folder, folders, names in os.walk(root):
            where = os.path.relpath(folder, root)
            if os.path.basename(folder) == ".lightkeeper" or os.path.basename(folder) == "state" \
                    and set(self.rules.data["state_marks"]) & set(folders + names):
                self.add(where + "/", 0, "state-folder", None)
                folders[:] = []
                continue
            if "settings.json" in names and not (self.private and (where.replace(os.sep, "/") + "/").startswith(PRIVATE)):
                self.add(where + "/", 0, "settings-folder", None)
            folders[:] = [one for one in folders if one == ".lightkeeper"
                          or not one.startswith(".") and one not in ("node_modules", "venv")]

    # The ways to run it

    def whole_tree(self):
        self.folders()
        own = any(source in (LOGIN, HOST) for source, _, _ in self.words.entries)
        shipped = self.shipped_commit() if own else None
        self.shipped = self.git.contents_at(shipped) if shipped else {}
        self.items(self.git.tracked())
        for entry, number in self.allowed.items():
            if entry not in self.used:
                self.add(ALLOW_PATH, number, "stale-allow", None)

    def public_remotes(self):
        return [name for name, url in self.git.remotes().items() if is_public(url, self.rules, self.git.root)]

    def shipped_commit(self):
        """What everybody else already has. The origin of a private copy is one person's, so there it is the public one."""
        if not self.private:
            return self.git.shipped()
        for name in self.public_remotes():
            for ref in ("refs/remotes/%s/HEAD" % name, "refs/remotes/%s/main" % name):
                if self.git.has_commit(ref):
                    return ref
        return None

    def staged(self):
        self.folders()
        self.items(self.git.staged(), new=True)
        if not (self.private and self.git.staged_is_all_private()):
            self.people(self.git.people_of_the_next_commit(), "the name and email on this commit")

    def commits(self, commits):
        for commit in commits:
            short = "commit %s " % commit[:10]
            private_only = self.private and self.git.commit_is_all_private(commit)
            self.items(self.git.added_by(commit), short, new=True)
            self.message(self.git.message(commit), short + "message", private_only)
            if not private_only:
                self.people(self.git.people(commit), short + "name and email")

    def range(self, text):
        first, dots, last = text.partition("..")
        if not dots or not first or not last or last.startswith("."):
            raise CannotCheck("a range looks like A..B")
        for name in (first, last):
            if name.startswith("-") or not self.git.has_commit(name):
                raise CannotCheck("this clone does not have one end of the range. Is it a shallow clone?")
        self.commits(self.git.commits("%s..%s" % (first, last)))

    def push(self, remote, url, lines):
        """What git tells a pre-push hook: the remote and its address, then local name, local commit, remote name, remote
        commit, one line each."""
        refs = [fields for fields in (line.split() for line in lines) if len(fields) == 4 and not NO_COMMIT.match(fields[1])]
        if not self.may_go_to(remote, url, [fields[1] for fields in refs]):
            return
        public = ["--remotes=%s" % name for name in self.public_remotes()] if self.private else []
        for _, ours, name, theirs in refs:
            if not self.private:
                self._words_and_rules(name, "the branch or tag name", None, None, in_name=True)
                for path in self.git.text("ls-tree", "-r", "-z", "--name-only", ours, "--", PRIVATE_FOLDER).split("\0"):
                    if path:
                        self.add(path, 0, "file-name", None, path)
            if self.git.text("cat-file", "-t", ours).strip() == "tag":
                message = self.git.text("cat-file", "tag", ours).partition("\n\n")[2]
                self.message(message, "the tag's message", self.private)
            if NO_COMMIT.match(theirs) or not self.git.has_commit(theirs):
                known = "--remotes=%s" % remote if self.git.config("--get", "remote.%s.url" % remote) else "--remotes"
                self.commits(self.git.commits(ours, "--not", known, *public))
            else:
                self.commits(self.git.commits(ours, "--not", theirs, *public))

    def may_go_to(self, remote, url, ours):
        """A private copy is pushed to the address in its marker and nowhere else, whatever is in the push: its history
        goes along. It is one when any branch here has had the marker, also while another branch is checked out."""
        with_marker = self.git.commits_with_the_marker(ours)
        found = self.git.marker()
        if found is None and not with_marker:
            return True
        address = None
        # The address is taken from the person's own branches, and what they push. A branch that was only fetched is
        # somebody else's writing.
        own = self.git.commits_with_the_marker(ours, "--branches")
        for one in ([found] if found else []) + [self.git.marker(commit) for commit in own]:
            if one:
                address = address_in_marker(one, self.rules, self.git.root)[0]
            if address:
                break
        if url:
            urls = [url]
        else:  # a hook of the person's own that gives the name only
            asked = self.git.text("remote", "get-url", "--push", "--all", remote, fine=(0, 2, 128)).split()
            urls = asked or [remote]
        root = self.git.root
        if address is None or any(is_public(one, self.rules, root) or repository_of(one, root) != repository_of(address, root)
                                  for one in urls):
            self.findings.append(Finding("this push", 0, "private-remote", ""))
            return False
        if not self.private:
            self.private = True
        return True


def leaves_the_repository(link):
    target = os.fsdecode(link.data)
    return target.startswith("/") or posixpath.normpath(posixpath.join(posixpath.dirname(link.path), target)).split("/")[0] == ".."


def as_text(data):
    """The text of a file, or None when it is not text."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", "replace")
    return None if b"\0" in data[:8000] else data.decode("utf-8", "replace")


# The commands

def install(git):
    """Run the check on every commit and push of this clone. Hooks somebody already uses are left alone."""
    private = git.marker() is not None or bool(git.commits_with_the_marker([]))
    current = git.config("--get", "core.hooksPath")
    chain = "\n".join("  %s: python3 -I \"$(git rev-parse --show-toplevel)/tools/boundary.py\" %s" % pair for pair in
                      zip(HOOK_NAMES, ("--staged", '--message "$1"', '--push "$1" "$2"')))
    if current == HOOKS_PATH and not private:
        print("Already installed.")
        return 0
    common = os.path.join(git.root, git.text("rev-parse", "--git-common-dir").strip())
    folder = os.path.join(common, "hooks")
    present = [name for name in (os.listdir(folder) if os.path.isdir(folder) else []) if not name.endswith(".sample")]
    own = [name for name in present if not (private and name in HOOK_NAMES and is_our_hook(os.path.join(folder, name)))]
    if current not in ("", HOOKS_PATH) or own:
        print("This clone already uses other git hooks, and git runs only one folder of them.\n"
              "Add one line to each of yours, and stop there if it fails:\n" + chain, file=sys.stderr)
        return 2
    if private:
        write_kept_hooks(common)
        if current:
            git.run("config", "--local", "--unset", "core.hooksPath")
    else:
        git.run("config", "--local", "core.hooksPath", HOOKS_PATH)
    print("Installed. Every commit and push of this clone is now checked.")
    return 0


def is_our_hook(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return OUR_HOOK in handle.read()
    except OSError:
        return False


def write_kept_hooks(common):
    """The hooks of a private copy. A commit is checked by the tool of the checkout, and by the kept copy when the
    checkout has none. A push is checked by the kept copy always, because a checkout may hold an older tool."""
    kept, hooks = os.path.join(common, KEPT_FOLDER), os.path.join(common, "hooks")
    os.makedirs(kept, exist_ok=True)
    os.makedirs(hooks, exist_ok=True)
    for name in KEPT_FILES:
        source, place = os.path.join(HERE, name), os.path.join(kept, name)
        if os.path.realpath(source) != os.path.realpath(place):
            shutil.copyfile(source, place)
    start = ("#!/bin/sh\n%s\ntop=$(git rev-parse --show-toplevel) || exit 1\n"
             "kept=$(git rev-parse --git-common-dir)/%s/boundary.py\n"
             "tool=$top/tools/boundary.py\n" % (OUR_HOOK, KEPT_FOLDER))
    either = '[ -f "$tool" ] || tool=$kept\n'
    scripts = {
        "pre-commit": either + 'python3 -I "$tool" --staged || exit 1\n'
                      "# The person's own check, when they have one.\n"
                      'if [ -x "$top/private/hooks/pre-commit" ]; then\n'
                      "  unset GIT_DIR GIT_WORK_TREE\n"
                      '  exec "$top/private/hooks/pre-commit"\n'
                      "fi\n",
        "commit-msg": either + 'exec python3 -I "$tool" --message "$1"\n',
        "pre-push": "refs=$(cat)\n"
                    "printf '%s\\n' \"$refs\" | python3 -I \"$kept\" --push \"$1\" \"$2\" || exit 1\n"
                    '[ -f "$tool" ] || exit 0\n'
                    "printf '%s\\n' \"$refs\" | python3 -I \"$tool\" --push \"$1\" \"$2\"\n",
    }
    for name, script in scripts.items():
        path = os.path.join(hooks, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(start + script)
        os.chmod(path, 0o755)


def report(check):
    if not check.private and any(finding.where.split(" ")[-1].startswith(PRIVATE) for finding in check.findings):
        check.notes.append("private/ belongs in a private copy only, never in the public repository: "
                           "docs/public-and-private.md")
    for name in check.look_at:
        print("%s  look at it yourself: nothing here can see what a picture shows" % check.words.hide(name))
    for note in check.notes:
        print("Note: " + note, file=sys.stderr)
    for finding in check.findings:
        where = finding.where + (":%d" % finding.line if finding.line else "")
        excerpt = " (%s)" % finding.excerpt if finding.excerpt else ""
        text = "%s  %s%s  %s" % (where, finding.rule, excerpt, check.rules.instead[finding.rule])
        print(text.encode("utf-8", "backslashreplace").decode("utf-8").replace("\n", " "))
    if check.findings:
        print("\n%d found. What belongs here and what is yours: docs/public-and-private.md" % len(check.findings))
    return 1 if check.findings else 0


def main(arguments=None, environ=None, folder=None, stdin=None):
    parser = argparse.ArgumentParser(description="Keeps one person's own things out of this public repository.")
    parser.add_argument("command", nargs="?", choices=["install"], help="check every commit and push of this clone")
    one = parser.add_mutually_exclusive_group()
    one.add_argument("--staged", action="store_true", help="what this commit adds")
    one.add_argument("--range", metavar="A..B", help="what each commit in the range adds, with its message")
    one.add_argument("--history", action="store_true", help="every commit up to this one, with its message")
    one.add_argument("--message", metavar="FILE", help="one commit message")
    one.add_argument("--push", nargs="+", metavar=("REMOTE", "ADDRESS"), help="what a push would send; for the pre-push hook")
    options = parser.parse_args(arguments)
    environ = os.environ if environ is None else environ
    try:
        git = Git(folder or os.getcwd())
        if options.command == "install":
            return install(git)
        check = Check(git, environ)
        if options.staged:
            check.staged()
        elif options.range is not None:
            check.range(options.range)
        elif options.history:
            check.commits(git.commits("HEAD"))
        elif options.message is not None:
            try:
                with open(options.message, encoding="utf-8", errors="replace") as handle:
                    text = SCISSORS.split(handle.read())[0]
            except OSError:
                raise CannotCheck("the commit message could not be read")
            # Git takes these lines out of a message written in an editor. Where it does not, the push is checked.
            check.message("\n".join("" if line.startswith("#") else line for line in text.split("\n")), "commit message",
                          check.private and git.staged_is_all_private())
        elif options.push is not None:
            remote, url = (options.push + [None])[:2]
            check.push(remote, url, (stdin or sys.stdin).read().splitlines())
        else:
            check.whole_tree()
        return report(check)
    except CannotCheck as problem:
        print("Could not check: %s" % problem, file=sys.stderr)
        return 2
    except Exception as problem:  # A check that broke has checked nothing. Its message could hold private text.
        print("Could not check: %s in tools/boundary.py" % type(problem).__name__, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
