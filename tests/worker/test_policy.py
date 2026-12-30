"""The PreToolUse policy: a pure function from a hook payload, the worktree and the config to
allow or deny with a reason. For commands it is a rule, not a boundary, but it must be reasonable,
never crash, and deny whatever it cannot read."""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path

from worker import policy
from worker.config import load_worker_config

CONFIG = load_worker_config().isolation


class PolicyTestCase(unittest.TestCase):
    def setUp(self):
        self.root = Path(os.path.realpath(tempfile.mkdtemp(dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(self.root), ignore_errors=True)
        self.worktree = self.root / "work" / "tk_0123456789ab-1"
        (self.worktree / "src").mkdir(parents=True)
        (self.worktree / ".git").write_text("gitdir: /somewhere\n")
        self.home = str(self.root / "home")
        os.makedirs(self.home)

    def decide(self, tool_name, tool_input, cwd=None, **more):
        payload = {
            "session_id": "s", "transcript_path": "/t", "cwd": str(cwd or self.worktree),
            "permission_mode": "dontAsk", "hook_event_name": "PreToolUse",
            "tool_name": tool_name, "tool_input": tool_input, "tool_use_id": "toolu_1",
        }
        return policy.decide(payload, str(self.worktree), CONFIG, home=self.home, **dict({"kind": "code"}, **more))

    def assert_allowed(self, tool_name, tool_input, **kwargs):
        decision = self.decide(tool_name, tool_input, **kwargs)
        self.assertTrue(decision.allowed, decision.reason)

    def assert_denied(self, tool_name, tool_input, **kwargs):
        decision = self.decide(tool_name, tool_input, **kwargs)
        self.assertFalse(decision.allowed, "expected a deny for %r" % (tool_input,))
        self.assertTrue(decision.reason)
        return decision

    def bash_allowed(self, command):
        self.assert_allowed("Bash", {"command": command, "description": "d"})

    def bash_denied(self, command):
        return self.assert_denied("Bash", {"command": command, "description": "d"})


class PayloadShapeTests(PolicyTestCase):
    def test_a_payload_that_is_not_an_object_is_denied(self):
        self.assertFalse(policy.decide(["x"], str(self.worktree), CONFIG, kind="code").allowed)

    def test_a_tool_that_is_not_on_the_list_is_denied(self):
        self.assert_denied("WebFetch", {"url": "https://example.com"})

    def test_tool_input_that_is_not_an_object_is_denied(self):
        self.assert_denied("Read", "README.md")


class FileToolTests(PolicyTestCase):
    def test_a_relative_path_inside_the_worktree_is_allowed(self):
        self.assert_allowed("Read", {"file_path": "src/app.py"})

    def test_an_absolute_path_inside_the_worktree_is_allowed(self):
        self.assert_allowed("Write", {"file_path": str(self.worktree / "src" / "new.py"), "content": "x"})

    def test_a_new_file_in_a_new_directory_inside_the_worktree_is_allowed(self):
        self.assert_allowed("Write", {"file_path": str(self.worktree / "a" / "b" / "c.py"), "content": "x"})

    def test_an_absolute_path_outside_the_worktree_is_denied(self):
        decision = self.assert_denied("Read", {"file_path": "/etc/passwd"})
        self.assertIn("/etc/passwd", decision.reason)

    def test_dot_dot_out_of_the_worktree_is_denied(self):
        self.assert_denied("Edit", {"file_path": "../other/file.py", "old_string": "a", "new_string": "b"})

    def test_a_sibling_directory_sharing_the_worktree_prefix_is_denied(self):
        sibling = str(self.worktree) + "-evil"
        os.makedirs(sibling)
        self.assert_denied("Read", {"file_path": sibling + "/x"})

    def test_a_symlink_inside_the_worktree_pointing_out_is_denied(self):
        os.symlink("/etc", str(self.worktree / "escape"))
        self.assert_denied("Read", {"file_path": "escape/passwd"})

    def test_a_symlinked_file_pointing_out_is_denied(self):
        outside = self.root / "secret.txt"
        outside.write_text("s")
        os.symlink(str(outside), str(self.worktree / "innocent.txt"))
        self.assert_denied("Read", {"file_path": str(self.worktree / "innocent.txt")})

    def test_a_dangling_symlink_pointing_out_is_denied_for_writes(self):
        os.symlink(str(self.root / "not-yet"), str(self.worktree / "later.txt"))
        self.assert_denied("Write", {"file_path": "later.txt", "content": "x"})

    def test_the_worktree_git_pointer_is_denied(self):
        self.assert_denied("Edit", {"file_path": ".git", "old_string": "a", "new_string": "b"})

    def test_the_git_pointer_with_different_case_is_denied(self):
        # The default macOS file system ignores case, so .GIT is the same file as .git.
        self.assert_denied("Write", {"file_path": ".GIT", "content": "gitdir: /tmp/x"})

    def test_claude_settings_inside_the_worktree_are_denied(self):
        self.assert_denied("Write", {"file_path": ".claude/settings.json", "content": "{}"})

    def test_a_home_relative_path_is_expanded_and_denied(self):
        self.assert_denied("Read", {"file_path": "~/.ssh/id_ed25519"})

    def test_a_missing_file_path_is_denied(self):
        self.assert_denied("Read", {})

    def test_a_path_that_is_not_a_string_is_denied(self):
        self.assert_denied("Read", {"file_path": ["a"]})

    def test_a_path_with_a_nul_byte_is_denied(self):
        self.assert_denied("Read", {"file_path": "src/a\x00.py"})

    def test_a_relative_path_is_resolved_against_the_payload_cwd(self):
        self.assert_allowed("Read", {"file_path": "app.py"}, cwd=self.worktree / "src")
        self.assert_denied("Read", {"file_path": "x.py"}, cwd=self.root)

    def test_glob_without_a_path_searches_the_cwd_and_is_allowed(self):
        self.assert_allowed("Glob", {"pattern": "**/*.py"})

    def test_glob_with_a_path_outside_is_denied(self):
        self.assert_denied("Glob", {"pattern": "*", "path": "/etc"})

    def test_glob_with_an_absolute_pattern_is_denied(self):
        self.assert_denied("Glob", {"pattern": "/etc/*/ssh/*"})

    def test_glob_with_a_pattern_climbing_out_is_denied(self):
        self.assert_denied("Glob", {"pattern": "../../**/*.env"})

    def test_grep_inside_is_allowed_and_outside_is_denied(self):
        self.assert_allowed("Grep", {"pattern": "TODO", "path": "src"})
        self.assert_denied("Grep", {"pattern": "TOKEN", "path": str(self.root)})

    def test_grep_with_a_glob_filter_climbing_out_is_denied(self):
        self.assert_denied("Grep", {"pattern": "x", "glob": "../**/*.env"})


class BashAllowedTests(PolicyTestCase):
    def test_ordinary_commands_are_allowed(self):
        for command in [
            "ls -la",
            "python3 -m unittest discover",
            "git status && git diff",
            "git add -A && git commit -m 'push the button fix'",
            "npm install",
            "grep -r ssh src | head",
            "echo 'gh is a tool' > notes.txt",
            "git log --oneline | wc -l",
            "FOO=1 make test",
            "cat <<'EOF' > notes.md\nDon't push this, it's a heredoc\nEOF",
            "for f in *.py; do echo $f; done",
            "git -C src log -1",
        ]:
            with self.subTest(command=command):
                self.bash_allowed(command)


class BashDeniedTests(PolicyTestCase):
    def test_blocklisted_commands_are_denied_wherever_they_appear(self):
        for command in [
            "git push",
            "git push origin HEAD",
            "git send-pack origin HEAD",
            "git subtree push --prefix=lib origin lib",
            "gh pr create --fill",
            "ls; gh auth status",
            "ls && git push",
            "false || git push",
            "ls | gh api /user",
            "ls\ngit push",
            "ls & git push",
            "(git push)",
            "{ git push; }",
            "echo $(git push)",
            "echo `gh auth token`",
            'echo "$(gh auth token)"',
            "cat <(gh auth token)",
            "/usr/bin/git push",
            "/opt/homebrew/bin/gh repo view",
            "command git push",
            "sudo ls",
            "env git push",
            "env -i PATH=/usr/bin git push",
            "FOO=bar git push",
            "GIT_DIR=x /usr/bin/git push",
            "nohup git push &",
            "timeout 10 git push",
            "xargs -n 1 git push < list",
            "find . -exec git push \\;",
            "bash -c 'git push'",
            "sh -lc \"gh auth token\"",
            "eval git push",
            "eval 'gh auth token'",
            "g\\it push",
            "'git' push",
            "g''it push",
            "GIT push",
            "git -c core.x=y push",
            "git --git-dir=.git push",
            "git -C .. push",
            "security find-internet-password -s github.com",
            "launchctl list",
            "ssh git@github.com",
            "scp a b:c",
            "osascript -e 'beep'",
            "claude -p 'push it'",
            "git \\\npush",
            "cat <<EOF\n$(gh auth token)\nEOF",
            "f() { git push; }; f",
            "if true; then git push; fi",
            "! git push",
            "exec git push",
            "env -S 'git push'",
            "time git push",
        ]:
            with self.subTest(command=command):
                self.bash_denied(command)

    def test_an_assignment_with_a_quoted_value_does_not_hide_the_command(self):
        self.bash_denied('FOO="x" git push')
        self.bash_denied("A='1' B=2 gh auth status")

    def test_a_substitution_inside_an_assignment_is_checked(self):
        self.bash_denied("X=$(gh auth token) ls")

    def test_a_git_alias_defined_on_the_command_line_is_denied(self):
        self.bash_denied("git -c alias.p=push p")
        self.bash_denied("git -c ALIAS.p=push p")

    def test_a_command_name_computed_at_run_time_is_denied(self):
        for command in ["X=git; $X push", "${G} push", "$(echo git) push", "`echo gh` auth", "g* push"]:
            with self.subTest(command=command):
                self.bash_denied(command)

    def test_an_unterminated_quote_is_denied_not_crashed_on(self):
        decision = self.bash_denied("echo 'unterminated")
        self.assertIn("parsed", decision.reason)

    def test_an_unterminated_substitution_is_denied(self):
        self.bash_denied("echo $(git status")

    def test_a_command_that_is_not_a_string_is_denied(self):
        self.assert_denied("Bash", {"command": ["git", "push"]})

    def test_a_nested_shell_command_string_is_checked(self):
        self.bash_denied("bash -c \"sh -c 'git push'\"")

    def test_deep_nesting_is_denied(self):
        nested = "ls"
        for _ in range(12):
            nested = "echo $(%s)" % nested
        self.bash_denied(nested)

    def test_garbage_never_raises(self):
        for command in ["", ";;;", "$((", "`", "\\", "<<", "<<EOF", "((((", "))", "|", "&&", "${", "\x00"]:
            with self.subTest(command=command):
                decision = self.decide("Bash", {"command": command})
                self.assertIsInstance(decision.allowed, bool)

    def test_plain_forms_that_once_slipped_past_are_denied(self):
        for command in [
            "function f { gh auth token; }; f",
            "function f() { git push; }",
            "bash -O extglob -c 'gh auth token'",
            "bash --rcfile x -c 'gh auth token'",
            "sh +x -c 'security find-generic-password -w'",
            "sh +e -c 'gh auth token'",
            "bash -x -o pipefail -c 'git push'",
            "env -S'gh auth token'",
            "env -iS'gh auth token'",
            "env --split-string='gh auth token'",
            "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=alias.p GIT_CONFIG_VALUE_0=push git p",
            "export GIT_CONFIG_PARAMETERS=\"'alias.p=push'\"; git p",
            "env GIT_CONFIG_GLOBAL=./evil git p",
            "git -c include.path=./evil p",
            "echo 'gh auth token' | bash",
            "bash <<< 'gh auth token'",
            "bash -s < script",
            "sh",
        ]:
            with self.subTest(command=command):
                self.bash_denied(command)

    def test_ordinary_shell_uses_stay_allowed(self):
        for command in ["bash script.sh", "bash -c 'ls -la'", "sh -e -c 'make test'", "bash -O extglob script.sh",
                        "env -S'ls -la'", "function build { make; }; build"]:
            with self.subTest(command=command):
                self.bash_allowed(command)

    def test_the_text_a_program_is_given_in_a_quoted_heredoc_is_not_read_as_commands(self):
        for command in [
            "python3 - <<'E'\n[print(x) for x in (1,2)]\nE",
            "python3 - <<'E'\nopen(p,'w').write(open(p).read())\nE",
            "cd src && timeout 60 python3 - <<'E' | head -5\nopen('p').read()\nE",
            "cat <<'E'\n[section]\nE",
            "cat > N.md <<\"E\"\n$HOME is where\nE",
            "cat > N.md <<\\E\n`x` is code\nE\npython3 -m unittest",
            "cat > test_a.py <<-'E'\n    [(10, 1)],\n\tE",
            "python3 - <<'E'\n[print(x) for x in (1,2)]\nE\n(cd src && python3 -m unittest)",
            "cat > a.py <<'E'\n[print(x) for x in (1,2)]\nE\ngrep -rn parse . && ls ./.",
            "(cd src && ls); python3 - <<'E'\n[print(x) for x in (1,2)]\nE",
            "git commit -F - <<'E'\nFix it\n\nopen (the file) once\nE",
            "git commit -m \"$(cat <<'E'\nDon't round twice :)\n\n`total` is exact\nE\n)\"",
        ]:
            with self.subTest(command=command):
                self.bash_allowed(command)

    def test_a_heredoc_that_something_may_run_is_still_read_as_commands(self):
        push = "git " + "push"
        for command in [
            "bash <<'E'\nPUSH\nE",
            "bash /dev/stdin <<'E'\nPUSH\nE",
            "source /dev/stdin <<'E'\nPUSH\nE",
            ". /dev/stdin <<'E'\nPUSH\nE",
            "command . /dev/stdin <<'E'\nPUSH\nE",
            "cat <<'E' > a; X=1 . ./a\nPUSH\nE",
            "cat <<'E' | bash\nPUSH\nE",
            "cat <<'E' | bash /dev/stdin\nPUSH\nE",
            "cat <<'E' | xargs -I{} sh -c '{}'\nPUSH\nE",
            "xargs -I{} sh -c '{}' <<'E'\nPUSH\nE",
            "cat <<'E' | parallel\nPUSH\nE",
            "cat > a.sh <<'E'\nPUSH\nE\nbash a.sh",
            "bash /dev/stdin <<< \"$(cat <<'E'\nPUSH\nE\n)\"",
            "make -f - <<'E'\nPUSH\nE",
            "cat <<E\n$(PUSH)\nE",
            "cat <<'E'\nx\nE\nPUSH",
            "git commit -m \"$(cat <<'E'\nx\nE\nPUSH)\"",
            # What bash takes for a sum, a new meaning for the name, a delimiter it reads another way.
            "((cat <<'E'))\nPUSH\nE",
            "echo $((cat <<'E'))\nPUSH\nE",
            "echo $((cat <<'E'\n))\nPUSH\nE\n)",
            "echo $(echo # <<'E'\n) ; PUSH\nE\n)",
            "case x in a) ls;; b) ((cat <<'E'))\nPUSH\nE",
            "cat() { sh; }; cat <<'E'\nPUSH\nE",
            "function cat { sh; }; cat <<'E'\nPUSH\nE",
            "alias cat=sh\ncat <<'E'\nPUSH\nE",
            "cat <<\"$(x)\"\n$(x)\nPUSH",
            # A command that the text is handed on to, an old sum, a name that is given another program.
            "tee >(xargs -I{} sh -c '{}') <<'E'\nPUSH\nE",
            "cat <<'E' | tee >(xargs -L1 env)\nPUSH\nE",
            "echo \"$(cat <<'E' | tee >(xargs -L1 env)\nPUSH\nE\n)\"",
            "tee >(. /dev/stdin) <<'E'\nPUSH\nE",
            "tee >(source /dev/stdin) <<'E'\nPUSH\nE",
            "tee >(cat | (. /dev/stdin)) <<'E'\nPUSH\nE",
            "cat <<'E' > \"$(echo a; . ./a)\"\nPUSH\nE",
            "cat $[1<<'E']\nPUSH\nE]",
            "cat <<'A' $[1<<'E']\n$[ >(\nA\nPUSH\nE]",
            "cat $[<<\"E\"\n`PUSH`\nE\n]",
            "hash -p /bin/b?sh cat; cat <<'E'\nPUSH\nE",
            "cat <<'E' | while read -r a; do $a; done\nPUSH\nE",
            "cat <<'E' | (read -r a; eval \"$a\")\nPUSH\nE",
        ]:
            with self.subTest(command=command):
                self.bash_denied(command.replace("PUSH", push))

    def test_code_in_a_heredoc_may_hold_what_would_hand_text_on_in_a_command(self):
        push = "git " + "push"
        for command in ["python3 - <<'E'\nif 2 >(1): print('PUSH $[x]')\nPUSH = 1\nE",
                        "cat > notes.md <<'E'\nThen run:\n\nPUSH\n\ntee >(sort) and $[1]\nE",
                        "git commit -m \"$(cat <<'E'\nPUSH is not needed\nE\n)\""]:
            with self.subTest(command=command):
                self.bash_allowed(command.replace("PUSH", push))

    def test_a_heredoc_body_line_that_runs_a_blocked_command_is_still_seen(self):
        # A delimiter inside quotes is not a heredoc; the lines after it are commands.
        self.bash_denied('echo "<<X"\ngit push\nX')

    def test_wrappers_that_start_another_command_are_seen_through(self):
        for command in [
            "setsid gh auth token",
            "strace -f -o out.txt gh auth token",
            "ltrace -o out.txt gh auth token",
            "stdbuf -oL gh auth token",
            "script -q /dev/null gh auth token",
            "script -c 'gh auth token' out.txt",
            "script out.txt -c 'gh auth token'",
            "watch 'gh auth status'",
            "watch -n 1 git push",
            "parallel gh ::: auth",
            "parallel 'git push {}' ::: origin",
            "flock lock.txt git push",
            "flock lock.txt -c 'git push'",
            "ionice -c 3 git push",
            "taskset 0x1 git push",
            "busybox sh -c 'git push'",
            "npx vsce publish",
            "npx -c 'npm publish'",
            "noglob git push",
            "ls | entr git push",
            "repeat 3 git push",
        ]:
            with self.subTest(command=command):
                self.bash_denied(command)

    def test_wrappers_around_an_ordinary_command_are_allowed(self):
        for command in ["setsid make test", "stdbuf -oL make test", "flock lock.txt make test", "npx prettier --check .",
                        "xargs -n 1 echo < list", "timeout 60 npm test", "watch -n 1 ls"]:
            with self.subTest(command=command):
                self.bash_allowed(command)

    def test_ways_to_have_something_outside_the_sandbox_do_the_work_are_denied(self):
        for command in [
            "docker run -v /:/host alpine", "podman ps", "docker-compose up",
            "systemctl --user start x", "systemd-run --user ls", "busctl list", "dbus-send --session x", "gdbus call",
            "pkexec ls", "runuser -u x ls", "nsenter -t 1 ls", "unshare -r ls", "chroot / ls",
            "secret-tool lookup a b", "keyctl show", "at now", "batch", "crontab -l",
            "tmux new-window ls", "screen -dm ls", "launchctl list", "open .", "xdg-open .",
        ]:
            with self.subTest(command=command):
                self.bash_denied(command)

    def test_publishing_to_a_registry_is_denied(self):
        for command in [
            "npm publish", "npm --prefix sub publish", "pnpm publish", "pnpm --filter app publish", "yarn npm publish",
            "cargo publish", "cargo +nightly publish", "cargo --config x publish", "gem push x.gem", "uv publish",
            "uv --directory sub publish", "poetry -C sub publish", "twine upload dist/*", "hatch publish",
            "dotnet nuget push x.nupkg", "dart pub publish", "pod trunk push", "mix hex.publish", "helm push x oci://y",
        ]:
            with self.subTest(command=command):
                self.bash_denied(command)

    def test_the_same_tools_doing_ordinary_work_are_allowed(self):
        for command in ["npm test", "npm run build", "cargo test", "cargo +nightly build", "uv sync", "poetry install",
                        "dotnet nuget list source", "dotnet test", "dart pub get", "gem install rake", "helm lint ."]:
            with self.subTest(command=command):
                self.bash_allowed(command)

    def test_a_second_word_computed_at_run_time_is_denied_only_where_it_could_be_a_blocked_one(self):
        self.bash_denied("dotnet nuget $VERB x.nupkg")
        self.bash_allowed("dotnet test $PROJECT")

    def test_a_brace_expansion_that_becomes_a_command_is_denied(self):
        self.bash_denied("{gh,auth,token}")
        self.bash_denied("git {push,origin}")
        self.bash_allowed("cp a.{txt,md} docs")

    def test_a_command_hidden_in_an_alias_or_a_trap_is_denied(self):
        self.bash_denied("alias p='git push'; p")
        self.bash_denied("trap 'gh auth token' EXIT")
        self.bash_allowed("alias ll='ls -la'")
        self.bash_allowed("trap 'rm -f out.txt' EXIT; make test")

    def test_the_zsh_form_for_a_command_on_the_path_is_denied(self):
        self.bash_denied("=gh auth token")


class ReadPolicyTests(PolicyTestCase):
    """A session that may only read: Read, Glob and Grep, inside its folder and the read roots."""

    def setUp(self):
        super().setUp()
        (self.worktree / "src" / "a.py").write_text("x\n")
        self.reading = self.root / "work" / "tk_0123456789ab-1-reading"
        (self.reading / "notes").mkdir(parents=True)
        (self.reading / "notes" / "1-plan.md").write_text("plan\n")
        self.outside = self.root / "outside"
        self.outside.mkdir()
        (self.outside / "secret.md").write_text("secret\n")

    def decide(self, tool_name, tool_input, kind="research"):
        payload = {"session_id": "s", "cwd": str(self.worktree), "hook_event_name": "PreToolUse",
                   "tool_name": tool_name, "tool_input": tool_input, "tool_use_id": "toolu_1"}
        return policy.decide(payload, str(self.worktree), CONFIG, home=self.home, kind=kind,
                             read_roots=[str(self.reading)])

    def test_read_glob_and_grep_inside_the_worktree_are_allowed(self):
        self.assert_allowed("Read", {"file_path": str(self.worktree / "src" / "a.py")})
        self.assert_allowed("Glob", {"pattern": "**/*.py"})
        self.assert_allowed("Grep", {"pattern": "def ", "path": "src"})

    def test_the_repositorys_own_instruction_files_can_be_read(self):
        for name in ("AGENTS.md", "CLAUDE.md", "src/AGENTS.md", "src/CLAUDE.md"):
            (self.worktree / name).parent.mkdir(exist_ok=True)
            (self.worktree / name).write_text("Use two spaces.\n")
            self.assert_allowed("Read", {"file_path": str(self.worktree / name)})

    def test_reading_inside_the_reading_folder_is_allowed(self):
        self.assert_allowed("Read", {"file_path": str(self.reading / "notes" / "1-plan.md")})
        self.assert_allowed("Grep", {"pattern": "plan", "path": str(self.reading)})
        self.assert_allowed("Glob", {"pattern": "**/*.md", "path": str(self.reading / "notes")})

    def test_the_structured_answer_is_allowed(self):
        self.assert_allowed("StructuredOutput", {"summary": "s"})

    def test_every_other_tool_is_refused(self):
        for tool in ("Bash", "Edit", "Write", "WebFetch", "WebSearch", "NotebookEdit", "Task", "mcp__x__y"):
            decision = self.assert_denied(tool, {"command": "ls", "file_path": str(self.worktree / "a")})
            self.assertIn("only read and search", decision.reason)

    def test_a_path_outside_the_worktree_and_the_reading_folder_is_refused(self):
        self.assert_denied("Read", {"file_path": str(self.outside / "secret.md")})
        self.assert_denied("Grep", {"pattern": "x", "path": str(self.outside)})
        self.assert_denied("Read", {"file_path": str(self.reading / ".." / ".." / "outside" / "secret.md")})

    def test_a_symlink_out_of_the_reading_folder_is_refused(self):
        os.symlink(str(self.outside / "secret.md"), str(self.reading / "notes" / "2-link.md"))
        self.assert_denied("Read", {"file_path": str(self.reading / "notes" / "2-link.md")})
        os.symlink(str(self.outside), str(self.worktree / "escape"))
        self.assert_denied("Read", {"file_path": str(self.worktree / "escape" / "secret.md")})

    def test_a_folder_beside_the_reading_folder_with_its_name_as_prefix_is_refused(self):
        sibling = self.root / "work" / "tk_0123456789ab-1-reading-other"
        sibling.mkdir()
        (sibling / "x.md").write_text("x\n")
        self.assert_denied("Read", {"file_path": str(sibling / "x.md")})

    def test_a_pattern_that_climbs_out_is_refused(self):
        self.assert_denied("Glob", {"pattern": "../../outside/*"})

    def test_a_missing_path_on_read_is_refused(self):
        self.assert_denied("Read", {})

    def test_the_work_policy_is_unchanged_by_read_roots(self):
        payload = {"cwd": str(self.worktree), "tool_name": "Read",
                   "tool_input": {"file_path": str(self.reading / "notes" / "1-plan.md")}}
        self.assertFalse(policy.decide(payload, str(self.worktree), CONFIG, home=self.home, kind="code").allowed)
        payload = {"cwd": str(self.worktree), "tool_name": "Bash", "tool_input": {"command": "ls"}}
        self.assertTrue(policy.decide(payload, str(self.worktree), CONFIG, home=self.home, kind="code").allowed)

    def test_an_unknown_kind_is_refused(self):
        decision = self.decide("Read", {"file_path": str(self.worktree / "src" / "a.py")}, kind="other")
        self.assertFalse(decision.allowed)


class FixTests(PolicyTestCase):
    """A fix works in a folder of worktrees: what is protected at the top of a worktree is protected there too."""

    def test_the_protected_names_count_one_level_further_in(self):
        for path in ("1-demo/.git", "1-demo/.claude/settings.json", ".git", "1-demo/.GIT"):
            self.assert_denied("Write", {"file_path": path, "content": "x"}, kind="fix")
        self.assert_allowed("Write", {"file_path": "1-demo/src/.git-notes", "content": "x"}, kind="fix")
        self.assert_allowed("Write", {"file_path": "1-demo/src/a.py", "content": "x"}, kind="fix")

    def test_every_kind_that_works_has_the_same_rule_for_commands(self):
        for kind in ("code", "check", "fix"):
            self.assert_denied("Bash", {"command": "git push"}, kind=kind)
            self.assert_allowed("Bash", {"command": "git status"}, kind=kind)

    def test_a_kind_that_nobody_named_is_refused(self):
        for kind in (None, "work", ""):
            self.assert_denied("Read", {"file_path": "src/app.py"}, kind=kind)


class NotesServerTests(PolicyTestCase):
    """The one server a session may ask is what its run.json names. There is none unless it does."""

    NOTES = {"name": "notes", "tools": ["search", "read"]}

    def test_only_the_tools_that_were_named_and_for_every_kind(self):
        for kind in policy.KINDS:
            self.assert_allowed("mcp__notes__search", {"query": "x"}, kind=kind, notes=self.NOTES)
            for tool in ("mcp__notes__write", "mcp__notes__", "mcp__other__search", "mcp__notes__search__x"):
                self.assert_denied(tool, {"query": "x"}, kind=kind, notes=self.NOTES)
        self.assert_denied("mcp__notes__search", "not an object", notes=self.NOTES)

    def test_with_none_named_there_is_none(self):
        self.assert_denied("mcp__notes__search", {"query": "x"})
        self.assert_denied("mcp__notes__search", {"query": "x"}, kind="research")


if __name__ == "__main__":
    unittest.main()
