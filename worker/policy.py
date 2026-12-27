"""The rule for one tool call: payload, worktree and config in; allow or deny out, with a reason.

Pure: no I/O beyond resolving paths (`realpath` reads links), so it is easy to test.

File tools are checked by where the path really lands: `~` expanded, relative paths taken against the
payload's cwd (as Claude Code does), links followed. Anything outside the worktree, and the worktree's
own `.git` pointer and `.claude/`, is denied.

Bash is checked against a blocklist. This is a rule, not a boundary: a determined command can always be
disguised, and what stands behind it is the sandbox and the credentials a session does not have. So the
aim is to catch the obvious and the lightly disguised (separators, subshells, substitutions, env
prefixes, absolute paths, wrappers like `command`, `env`, `xargs`, shells with -c, eval), and to deny
anything it cannot read.
"""

from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple


class Decision:
    def __init__(self, allowed: bool, reason: str = ""):
        self.allowed = allowed
        self.reason = reason

    def __repr__(self) -> str:
        return "Decision(%r, %r)" % (self.allowed, self.reason)


ALLOW = Decision(True)


def _deny(config: Mapping[str, Any], key: str, **values: Any) -> Decision:
    return Decision(False, config["policy_messages"][key].format(**values))


KIND_CODE = "code"
KIND_RESEARCH = "research"
KIND_CHECK = "check"
KIND_FIX = "fix"
KINDS = (KIND_CODE, KIND_RESEARCH, KIND_CHECK, KIND_FIX)
# The kinds that work: they have a shell and may write. For each, how many levels down the protected names
# count. A fix works in a folder of worktrees, so what is protected at the top of a worktree is one level
# further in. Every other kind only reads.
WORK_LEVELS = {KIND_CODE: 1, KIND_CHECK: 1, KIND_FIX: 2}


def notes_prefix(notes: Mapping[str, Any]) -> str:
    return "mcp__%s__" % notes["name"]


def is_notes_tool(tool: Any, notes: Optional[Mapping[str, Any]]) -> bool:
    return notes is not None and isinstance(tool, str) and tool.startswith(notes_prefix(notes))


def decide(payload: Any, worktree: str, config: Mapping[str, Any], home: Optional[str] = None,
           kind: Optional[str] = None, read_roots: Sequence[str] = (),
           notes: Optional[Mapping[str, Any]] = None) -> Decision:
    """Never raises, for any payload: whatever it cannot read is a deny, and so is a kind of session nobody
    named. `config` is the rules in force (policy.json of the run). `read_roots` are further folders that a
    reading session may read. `notes` is the one server a session may ask, `{"name", "tools"}`, or None."""
    try:
        home = home or os.path.expanduser("~")
        if kind not in KINDS:
            return _deny(config, "hook_failed", problem="unknown kind of session")
        if isinstance(payload, dict) and is_notes_tool(payload.get("tool_name"), notes):
            return _decide_notes(payload, notes, config)
        if kind in WORK_LEVELS:
            return _decide_work(payload, worktree, config, home, WORK_LEVELS[kind])
        return _decide_read(payload, worktree, list(read_roots), config, home)
    except Exception as error:  # noqa: BLE001 - a policy that crashes must deny
        return _deny(config, "hook_failed", problem=type(error).__name__)


def _decide_notes(payload: Dict[str, Any], notes: Mapping[str, Any], config: Mapping[str, Any]) -> Decision:
    """The same for every kind of session: the tools its owner named, and no other tool of that server."""
    if payload["tool_name"][len(notes_prefix(notes)):] not in notes["tools"]:
        return _deny(config, "notes_tool_not_allowed", tool=payload["tool_name"])
    if not isinstance(payload.get("tool_input"), dict):
        return _deny(config, "unparseable_payload")
    return ALLOW


def _decide_read(payload: Any, worktree: str, read_roots: List[str], config: Mapping[str, Any],
                 home: str) -> Decision:
    """Read, Glob and Grep only, and only inside the worktree or a read root (links followed)."""
    if not isinstance(payload, dict):
        return _deny(config, "unparseable_payload")
    tool = payload.get("tool_name")
    tool_input = payload.get("tool_input")
    if isinstance(tool, str) and tool == config["answer_tool"]:
        return ALLOW
    if not isinstance(tool, str) or tool not in config["read_tools"]:
        return _deny(config, "read_tool_not_allowed", tool=tool if isinstance(tool, str) else "?")
    if not isinstance(tool_input, dict):
        return _deny(config, "unparseable_payload")
    cwd = _cwd_of(payload, worktree)
    roots = [worktree] + read_roots
    if tool in config["file_tools_with_required_path"]:
        path = tool_input.get("file_path")
        if path is None:
            return _deny(config, "missing_path", tool=tool)
        return _check_read_path(path, cwd, roots, home, config)
    path = tool_input.get("path")
    decision = _check_read_path(cwd if path is None else path, cwd, roots, home, config)
    return _check_patterns(tool, tool_input, config) if decision.allowed else decision


def _check_read_path(path: Any, cwd: str, roots: List[str], home: str, config: Mapping[str, Any]) -> Decision:
    resolved = _resolve(path, cwd, home)
    shown = path if isinstance(path, str) else repr(path)
    if resolved is not None:
        for root in roots:
            real_root = os.path.realpath(root)
            if resolved == real_root or resolved.startswith(real_root + os.sep):
                return ALLOW
    return _deny(config, "path_outside_reading", path=shown, roots=", ".join(roots))


def _decide_work(payload: Any, worktree: str, config: Mapping[str, Any], home: str, levels: int) -> Decision:
    if not isinstance(payload, dict):
        return _deny(config, "unparseable_payload")
    tool = payload.get("tool_name")
    tool_input = payload.get("tool_input")
    # The structured answer is how every session reports. It carries no path and runs nothing.
    if isinstance(tool, str) and tool == config["answer_tool"]:
        return ALLOW
    if not isinstance(tool, str) or tool not in config["work_tools"]:
        return _deny(config, "tool_not_allowed", tool=tool if isinstance(tool, str) else "?")
    if not isinstance(tool_input, dict):
        return _deny(config, "unparseable_payload")
    cwd = _cwd_of(payload, worktree)
    if tool == "Bash":
        return decide_bash(tool_input.get("command"), config)
    if tool in config["file_tools_with_required_path"]:
        path = tool_input.get("file_path")
        if path is None:
            return _deny(config, "missing_path", tool=tool)
        return _check_path(path, cwd, worktree, home, config, levels)
    if tool in config["file_tools_with_optional_path"]:
        path = tool_input.get("path")
        decision = _check_path(cwd if path is None else path, cwd, worktree, home, config, levels)
        return _check_patterns(tool, tool_input, config) if decision.allowed else decision
    return _deny(config, "tool_not_allowed", tool=tool)


def _cwd_of(payload: Dict[str, Any], worktree: str) -> str:
    cwd = payload.get("cwd")
    return cwd if isinstance(cwd, str) and os.path.isabs(cwd) else worktree


def _check_patterns(tool: str, tool_input: Dict[str, Any], config: Mapping[str, Any]) -> Decision:
    for key in ("pattern", "glob") if tool == "Glob" else ("glob",):
        pattern = tool_input.get(key)
        if pattern is not None and not _pattern_stays_inside(pattern):
            return _deny(config, "pattern_outside_worktree", pattern=pattern)
    return ALLOW


# --- file tools ---------------------------------------------------------------------------


def _resolve(path: Any, cwd: str, home: str) -> Optional[str]:
    if not isinstance(path, str) or not path or "\x00" in path:
        return None
    if path == "~" or path.startswith("~/"):
        path = home + path[1:]
    elif path.startswith("~"):
        return None  # ~user: another account's home, never inside a worktree
    if not os.path.isabs(path):
        path = os.path.join(cwd, path)
    return os.path.realpath(path)


def _check_path(path: Any, cwd: str, worktree: str, home: str, config: Mapping[str, Any], levels: int) -> Decision:
    resolved = _resolve(path, cwd, home)
    shown = path if isinstance(path, str) else repr(path)
    real_worktree = os.path.realpath(worktree)
    if resolved is None or not (resolved == real_worktree or resolved.startswith(real_worktree + os.sep)):
        return _deny(config, "path_outside_worktree", path=shown, worktree=worktree)
    relative = os.path.relpath(resolved, real_worktree)
    # The default macOS file system ignores case: .GIT is the .git pointer.
    protected = [name.lower() for name in config["protected_names"]]
    for name in relative.split(os.sep)[:levels]:
        if name.lower() in protected:
            return _deny(config, "path_protected", path=shown, name=name)
    return ALLOW


def _pattern_stays_inside(pattern: Any) -> bool:
    if not isinstance(pattern, str) or "\x00" in pattern:
        return False
    if pattern.startswith("/") or pattern.startswith("~"):
        return False
    return ".." not in pattern.replace("\\", "/").split("/")


# --- shell lexing -------------------------------------------------------------------------


class ShellParseError(Exception):
    pass


class Word:
    """A shell word after quote removal. `computed` means its text is only known at run
    time (a parameter expansion, a command substitution, an unquoted glob or a brace expansion)."""

    def __init__(self, text: str, computed: bool, quoted: bool):
        self.text = text
        self.computed = computed
        self.quoted = quoted


class Op:
    def __init__(self, text: str):
        self.text = text


_OPERATORS = sorted(
    [";;&", "&>>", "<<<", "<<-", "&&", "||", ";;", ";&", "|&", ">>", "<<", ">&", "<&", "&>", ">|", "<>",
     ";", "&", "|", "(", ")", "<", ">"],
    key=len, reverse=True,
)
_SEPARATORS = {";", "&", "&&", "||", "|", "|&", ";;", ";&", ";;&", "(", ")", "\n"}
_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\[[^\]]*\])?\+?=")


# `$(cat <<'E'`: how a message of several lines is given. An apostrophe or a bracket in it closes nothing. What
# is passed over stays part of the substitution, which is read as a command line of its own.
_QUOTED_HEREDOC = re.compile(r"""<<(-?)[ \t]*(['"])([A-Za-z0-9_]+)\2(?=[ \t\n|;&<>])""")


def _skip_quoted_heredoc(text: str, start: int) -> int:
    """The index of the end of its last line. Only when plain words follow on its first line."""
    found = _QUOTED_HEREDOC.match(text, start)
    first = text.find("\n", start)
    if first < 0 or text[start - 1:start] == "<" or not re.match(r"[\w ./|>&-]*\Z", text[found.end():first]):
        return start + 2
    position = first + 1
    while position < len(text):
        end = text.find("\n", position)
        end = len(text) if end < 0 else end
        line = text[position:end]
        if (line.lstrip("\t") if found[1] else line) == found[3]:
            return end
        position = end + 1
    raise ShellParseError("unterminated heredoc in a substitution")


def _read_parenthesised(text: str, start: int) -> Tuple[str, int]:
    """Text up to the `)` that closes a `$(` or `<(` opened just before `start`."""
    depth, index = 1, start
    while index < len(text):
        char = text[index]
        if char == "\\":
            index += 2
            continue
        if char == "'":
            end = text.find("'", index + 1)
            if end < 0:
                raise ShellParseError("unterminated quote in a substitution")
            index = end + 1
            continue
        if char == '"':
            index = _skip_double_quoted(text, index + 1)
            continue
        if char == "<" and _QUOTED_HEREDOC.match(text, index):
            index = _skip_quoted_heredoc(text, index)
            continue
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return text[start:index], index + 1
        index += 1
    raise ShellParseError("unterminated substitution")


def _skip_double_quoted(text: str, index: int) -> int:
    while index < len(text):
        if text[index] == "\\":
            index += 2
            continue
        if text[index] == '"':
            return index + 1
        index += 1
    raise ShellParseError("unterminated quote")


def _read_backticks(text: str, start: int) -> Tuple[str, int]:
    index = start
    while index < len(text):
        if text[index] == "\\":
            index += 2
            continue
        if text[index] == "`":
            return text[start:index], index + 1
        index += 1
    raise ShellParseError("unterminated backquote")


def _read_braces(text: str, start: int) -> Tuple[str, int]:
    depth, index = 1, start
    while index < len(text):
        if text[index] == "\\":
            index += 2
            continue
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return text[start:index], index + 1
        index += 1
    raise ShellParseError("unterminated ${")


def _substitutions_in(text: str) -> List[str]:
    """Every $( ) and ` ` in raw text, quoting ignored: used where bash would expand them
    (an unquoted heredoc body, the inside of ${ })."""
    found, index = [], 0
    while index < len(text):
        if text[index] == "\\":
            index += 2
        elif text.startswith("$(", index):
            inner, index = _read_parenthesised(text, index + 2)
            found.append(inner)
        elif text[index] == "`":
            inner, index = _read_backticks(text, index + 1)
            found.append(inner)
        else:
            index += 1
    return found


class Heredoc:
    """`<<` and the lines that follow. `at` is where its operator stands among the tokens. `literal`: its
    delimiter was quoted, so that the shell expands nothing in it, and its end was found."""

    def __init__(self, delimiter: Word, strip_tabs: bool, at: int):
        self.delimiter = delimiter.text
        self.quoted = delimiter.quoted
        self.computed = delimiter.computed
        self.strip_tabs = strip_tabs
        self.at = at
        self.lines: List[str] = []
        self.closed = False

    @property
    def literal(self) -> bool:
        return self.quoted and self.closed and not self.computed


class Lexed:
    def __init__(self):
        self.tokens: List[Any] = []
        self.substitutions: List[str] = []
        self.heredocs: List[Heredoc] = []


def lex(text: str) -> Lexed:
    """Split a command line into words and operators the way bash would, closely enough to
    find every command position. Raises ShellParseError on anything it cannot close."""
    if "\x00" in text:
        raise ShellParseError("NUL byte")
    lexed = Lexed()
    index, length = 0, len(text)
    buffer: Optional[List[str]] = None
    flags = {"computed": False, "quoted": False, "brace": False}
    expecting_delimiter: Optional[bool] = None  # strip-tabs flag of the << just read
    pending_heredocs: List[Heredoc] = []

    def start_word():
        nonlocal buffer
        if buffer is None:
            buffer = []
            flags["computed"] = False
            flags["quoted"] = False
            flags["brace"] = False

    def finish_word():
        nonlocal buffer, expecting_delimiter
        if buffer is None:
            return
        word = Word("".join(buffer), flags["computed"], flags["quoted"])
        lexed.tokens.append(word)
        if expecting_delimiter is not None:
            pending_heredocs.append(Heredoc(word, expecting_delimiter, len(lexed.tokens) - 2))
            expecting_delimiter = None
        buffer = None

    def read_heredoc_bodies(position: int) -> int:
        for heredoc in pending_heredocs:
            while position < length:
                end = text.find("\n", position)
                end = length if end < 0 else end
                line = text[position:end]
                position = end + 1
                if (line.lstrip("\t") if heredoc.strip_tabs else line) == heredoc.delimiter:
                    heredoc.closed = True
                    break
                heredoc.lines.append(line)
                if not heredoc.quoted:
                    lexed.substitutions.extend(_substitutions_in(line))
        lexed.heredocs.extend(pending_heredocs)
        del pending_heredocs[:]
        return position

    while index < length:
        char = text[index]
        following = text[index + 1] if index + 1 < length else ""
        if char == "\\":
            if following == "\n":
                index += 2  # line continuation: the two words are one
                continue
            if not following:
                raise ShellParseError("trailing backslash")
            start_word()
            buffer.append(following)
            flags["quoted"] = True
            index += 2
        elif char == "'":
            end = text.find("'", index + 1)
            if end < 0:
                raise ShellParseError("unterminated quote")
            start_word()
            buffer.append(text[index + 1:end])
            flags["quoted"] = True
            index = end + 1
        elif char == '"':
            start_word()
            flags["quoted"] = True
            index += 1
            while True:
                if index >= length:
                    raise ShellParseError("unterminated quote")
                inner = text[index]
                after = text[index + 1] if index + 1 < length else ""
                if inner == '"':
                    index += 1
                    break
                if inner == "\\" and after in ('$', '`', '"', "\\", "\n"):
                    if after != "\n":
                        buffer.append(after)
                    index += 2
                elif inner == "$" and after == "(":
                    substitution, index = _read_parenthesised(text, index + 2)
                    lexed.substitutions.append(substitution)
                    flags["computed"] = True
                    buffer.append("$(...)")
                elif inner == "$" and after == "{":
                    braced, index = _read_braces(text, index + 2)
                    lexed.substitutions.extend(_substitutions_in(braced))
                    flags["computed"] = True
                    buffer.append("${...}")
                elif inner == "`":
                    substitution, index = _read_backticks(text, index + 1)
                    lexed.substitutions.append(substitution)
                    flags["computed"] = True
                    buffer.append("`...`")
                else:
                    if inner == "$" and (after.isalnum() or after in "_@*#?$!-"):
                        flags["computed"] = True
                    buffer.append(inner)
                    index += 1
        elif char == "$":
            start_word()
            flags["computed"] = True
            if following == "(":
                substitution, index = _read_parenthesised(text, index + 2)
                lexed.substitutions.append(substitution)
                buffer.append("$(...)")
            elif following == "{":
                braced, index = _read_braces(text, index + 2)
                lexed.substitutions.extend(_substitutions_in(braced))
                buffer.append("${...}")
            else:
                buffer.append("$")
                index += 1
        elif char == "`":
            start_word()
            substitution, index = _read_backticks(text, index + 1)
            lexed.substitutions.append(substitution)
            flags["computed"] = True
            buffer.append("`...`")
        elif char in " \t":
            finish_word()
            index += 1
        elif char == "\n":
            finish_word()
            lexed.tokens.append(Op("\n"))
            index = read_heredoc_bodies(index + 1)
        elif char == "#" and buffer is None:
            end = text.find("\n", index)
            index = length if end < 0 else end
        elif char in "<>" and following == "(":
            start_word()  # process substitution: an argument whose content runs
            substitution, index = _read_parenthesised(text, index + 2)
            lexed.substitutions.append(substitution)
            flags["computed"] = True
            buffer.append("<(...)")
        elif char in ";&|()<>":
            finish_word()
            operator = next(op for op in _OPERATORS if text.startswith(op, index))
            lexed.tokens.append(Op(operator))
            if operator in ("<<", "<<-"):
                expecting_delimiter = operator == "<<-"
            index += len(operator)
        else:
            start_word()
            if char in "*?[":
                flags["computed"] = True
            elif char == "{":
                flags["brace"] = True
            elif flags["brace"] and (char == "," or text.startswith("..", index)):
                flags["computed"] = True  # {gh,auth} is two words by the time it runs
            buffer.append(char)
            index += 1
    finish_word()
    return lexed


# --- shell analysis -----------------------------------------------------------------------


def decide_bash(command: Any, config: Mapping[str, Any]) -> Decision:
    if not isinstance(command, str):
        return _deny(config, "bash_unparseable", problem="the command is not text")
    return _analyse_command(command, config, depth=0, lenient=False)


def _analyse_command(command: str, config: Mapping[str, Any], depth: int, lenient: bool,
                     may_run_text: bool = False) -> Decision:
    """`may_run_text`: the command around this one can run what this one prints."""
    if depth > config["bash_max_nesting"]:
        return _deny(config, "bash_too_deep")
    try:
        lexed = lex(command)
    except ShellParseError as error:
        if not lenient:
            return _deny(config, "bash_unparseable", problem=str(error))
        # A heredoc body line is text, not shell: an apostrophe in it is normal. Still
        # look at its first word, in case the lexer and bash disagree about the heredoc.
        words = [Word(part, False, False) for part in command.split()]
        return _analyse_words(words, config, depth)
    for segment in _segments(lexed.tokens):
        decision = _analyse_words(segment, config, depth)
        if not decision.allowed:
            return decision
    may_run_text = may_run_text or _may_run_text(command, lexed, config, depth)
    for substitution in lexed.substitutions:
        decision = _analyse_command(substitution, config, depth + 1, lenient=False, may_run_text=may_run_text)
        if not decision.allowed:
            return decision
    for heredoc in lexed.heredocs:
        if heredoc.literal and not may_run_text and _takes_text(lexed.tokens, heredoc.at, config):
            continue  # data for a program, such as Python code or a file's text
        for line in heredoc.lines:
            decision = _analyse_command(line, config, depth + 1, lenient=True)
            if not decision.allowed:
                return decision
    return ALLOW


def _may_run_text(command: str, lexed: Any, config: Mapping[str, Any], depth: int) -> bool:
    """Whether anything in this command line could run text it is given, or give a program's name another
    meaning, as `cat() { sh; }` does. What stands in a substitution counts for the whole line."""
    if _hands_text_on(command, lexed) or _names_what_runs_text(lexed.tokens, config):
        return True
    for substitution in lexed.substitutions:
        try:
            inner = lex(substitution)
        except ShellParseError:
            return True
        if depth >= config["bash_max_nesting"] or _may_run_text(substitution, inner, config, depth + 1):
            return True
    return False


def _hands_text_on(command: str, lexed: Any) -> bool:
    """`>( )` gives what is written to another command, and `$[ ]` is an old sum, in which `<<` begins no
    heredoc. Both are looked for as plain characters: more of them than the heredocs' lines hold means that
    one stands in the command itself."""
    held = [line for heredoc in lexed.heredocs for line in heredoc.lines]
    return any(command.count(mark) > sum(line.count(mark) for line in held) for mark in (">(", "$["))


def _names_what_runs_text(tokens: List[Any], config: Mapping[str, Any]) -> bool:
    runs = set(config["bash_runs_text"]).union(
        config["bash_shells_with_command_string"], config["bash_eval_commands"], config["bash_definition_commands"])
    defines = any(isinstance(one, Op) and isinstance(two, Op) and one.text + two.text == "()"
                  for one, two in zip(tokens, tokens[1:]))
    if defines:
        return True
    for words in _segments(tokens):
        program = _program_in(words, config)
        # A name counts wherever it stands, as other programs start it. A `.` is mostly the folder one is in.
        if any(_command_name(word) in runs and (_command_name(word) != "." or word is program) for word in words):
            return True
    return False


def _program_in(words: List[Word], config: Mapping[str, Any]) -> Optional[Word]:
    """The word of a simple command that names what runs: after assignments, keywords and wrappers."""
    index = 0
    while index < len(words):
        name = _command_name(words[index])
        if _ASSIGNMENT.match(words[index].text) or name in config["bash_keywords"]:
            index += 1
        elif name in config["bash_wrapper_commands"]:
            index, _ = _skip_wrapper(words, index + 1, config["bash_wrapper_commands"][name], config, 0)
        else:
            return words[index]
    return None


def _in_parentheses(tokens: List[Any], at: int) -> bool:
    """`((a <<'E'))` is a sum, and the lines after it are commands. So what stands in parentheses is not
    taken for a heredoc's text. The `)` of a `case` closes nothing."""
    depth = 0
    for token in tokens[:at]:
        if isinstance(token, Op):
            depth = max(0, depth + {"(": 1, ")": -1}.get(token.text, 0))
    return depth > 0


def _takes_text(tokens: List[Any], at: int, config: Mapping[str, Any]) -> bool:
    """Whether the simple command that the token `at` is part of only takes its standard input as text."""
    if _in_parentheses(tokens, at):
        return False
    start = max((i + 1 for i in range(at) if isinstance(tokens[i], Op) and tokens[i].text in _SEPARATORS), default=0)
    program = _program_in((_segments(tokens[start:at]) or [[]])[0], config)
    return program is not None and not program.computed and _command_name(program) in config["bash_takes_text"]


def _segments(tokens: List[Any]) -> List[List[Word]]:
    """Simple commands: words between separators, with redirection targets dropped."""
    segments: List[List[Word]] = [[]]
    skip_next_word = False
    for token in tokens:
        if isinstance(token, Op):
            if token.text in _SEPARATORS:
                segments.append([])
                skip_next_word = False
            else:
                skip_next_word = True  # a redirection: the next word is its target
            continue
        if skip_next_word:
            skip_next_word = False
            continue
        segments[-1].append(token)
    return [segment for segment in segments if segment]


def _command_name(word: Word) -> str:
    # /usr/bin/git and git are the same command; GIT is git on a case-blind file system; zsh runs
    # =git as the git it finds on the path.
    text = word.text[1:] if word.text.startswith("=") else word.text
    return os.path.basename(text).lower()


def _analyse_words(words: List[Word], config: Mapping[str, Any], depth: int) -> Decision:
    if depth > config["bash_max_nesting"]:
        return _deny(config, "bash_too_deep")
    blocklist = config["bash_blocklist"]
    wrappers = config["bash_wrapper_commands"]
    keywords = set(config["bash_keywords"]) | {"for", "in"}
    # GIT_CONFIG_COUNT/KEY/VALUE, GIT_CONFIG_PARAMETERS, GIT_CONFIG_GLOBAL: the environment
    # twins of `git -c alias.*`. Checked on every word, so `export` and `env` forms count.
    forbidden_prefixes = config["bash_forbidden_assignment_prefixes"]
    for word in words:
        if _ASSIGNMENT.match(word.text) and any(word.text.startswith(prefix) for prefix in forbidden_prefixes):
            return _deny(config, "bash_git_config_env", name=word.text.split("=", 1)[0])
    index = 0
    while index < len(words):
        word = words[index]
        if word.text == "function":
            index += 2  # `function NAME`: the name is being defined, not run; check the body
            continue
        # Skipped whether quoted or not. Bash would run a quoted 'if' or 'A=1' as a command
        # (and fail); skipping it errs towards checking the word after it.
        if word.text in keywords or _ASSIGNMENT.match(word.text):
            index += 1
            continue
        if word.computed:
            return _deny(config, "bash_computed_command", word=word.text)
        name = _command_name(word)
        rest = words[index + 1:]
        if name in blocklist["commands"]:
            return _deny(config, "bash_blocked_command", command=name)
        if name in blocklist["subcommands"]:
            decision = _check_subcommand(name, rest, config)
            if not decision.allowed:
                return decision
        if name in wrappers:
            next_index, decision = _skip_wrapper(words, index + 1, wrappers[name], config, depth)
            if not decision.allowed:
                return decision
            if wrappers[name].get("joined"):
                # It hands its words to a shell as one line, so a quoted 'git push' is a command too.
                line = " ".join(part.text for part in words[next_index:])
                return _analyse_command(line, config, depth + 1, lenient=False)
            index = next_index
            continue
        if name in config["bash_shells_with_command_string"]:
            return _check_shell_string(rest, config, depth)
        if name in config["bash_eval_commands"]:
            return _analyse_command(" ".join(part.text for part in rest), config, depth + 1, lenient=False)
        if name in config["bash_definition_commands"]:
            return _check_definitions(rest, config, depth)
        return _check_exec_options(rest, config, depth)
    return ALLOW


def _check_definitions(rest: List[Word], config: Mapping[str, Any], depth: int) -> Decision:
    """`alias p='git push'`: what the new name stands for is checked where it is defined."""
    for word in rest:
        _, equals, value = word.text.partition("=")
        if equals:
            decision = _analyse_command(value, config, depth + 1, lenient=False)
            if not decision.allowed:
                return decision
    return ALLOW


def _skip_wrapper(words: List[Word], index: int, spec: Dict[str, Any], config: Mapping[str, Any],
                  depth: int) -> Tuple[int, Decision]:
    """The index of the command a wrapper runs, past its options and its own operands. Options may
    follow the operands too (`flock FILE -c 'git push'`)."""
    index, decision = _skip_wrapper_options(words, index, spec, config, depth)
    operands = spec.get("positional_skip", 0)
    if not decision.allowed or not operands:
        return index, decision
    return _skip_wrapper_options(words, index + operands, spec, config, depth)


def _skip_wrapper_options(words: List[Word], index: int, spec: Dict[str, Any], config: Mapping[str, Any],
                          depth: int) -> Tuple[int, Decision]:
    value_options = spec.get("value_options", [])
    string_options = spec.get("string_options", [])
    while index < len(words):
        text = words[index].text
        following = words[index + 1].text if index + 1 < len(words) else ""
        if text == "--":
            index += 1
            break
        if text in string_options or text in value_options:
            if text in string_options:
                decision = _analyse_command(following, config, depth + 1, lenient=False)
                if not decision.allowed:
                    return index, decision
            index += 2
            continue
        if text.startswith("--"):
            name, equals, value = text.partition("=")  # --split-string=VALUE
            if equals and name in string_options:
                decision = _analyse_command(value, config, depth + 1, lenient=False)
                if not decision.allowed:
                    return index, decision
            index += 1
            continue
        if text.startswith("-") and len(text) > 1:
            # A cluster of short options (getopt): the first one that takes a value ends
            # it, with the value attached (-S'cmd', -iS'cmd') or in the next word.
            consumed = 1
            for position in range(1, len(text)):
                option, attached = "-" + text[position], text[position + 1:]
                if option in string_options or option in value_options:
                    value = attached or following
                    consumed = 1 if attached else 2
                    if option in string_options:
                        decision = _analyse_command(value, config, depth + 1, lenient=False)
                        if not decision.allowed:
                            return index, decision
                    break
            index += consumed
            continue
        break
    return index, ALLOW


def _check_subcommand(name: str, rest: List[Word], config: Mapping[str, Any]) -> Decision:
    """`git push`, and two-word forms such as `dotnet nuget push`. A tool's own options before the
    subcommand are passed over, with the value of those that take one."""
    blocked = {sub.lower() for sub in config["bash_blocklist"]["subcommands"][name]}
    longest = max(len(sub.split()) for sub in blocked)
    value_options = config["bash_global_value_options"].get(name, [])
    forbidden_prefixes = [prefix.lower() for prefix in config["git_forbidden_config_prefixes"]] if name == "git" else []
    said: List[str] = []
    index = 0
    while index < len(rest) and len(said) < longest:
        word = rest[index]
        text = word.text
        if text in value_options:
            value = rest[index + 1].text if index + 1 < len(rest) else ""
            if text in ("-c", "--config-env") and any(value.lower().startswith(p) for p in forbidden_prefixes):
                return _deny(config, "bash_git_alias")
            index += 2
            continue
        if text.startswith("--config-env=") and any(
            text.split("=", 1)[1].lower().startswith(p) for p in forbidden_prefixes
        ):
            return _deny(config, "bash_git_alias")
        if text.startswith(("-", "+")):  # an option, or cargo's +toolchain
            index += 1
            continue
        could_be_blocked = not said or any(sub.startswith(" ".join(said) + " ") for sub in blocked)
        if word.computed and could_be_blocked:
            return _deny(config, "bash_computed_command", word=" ".join([name] + said + [text]))
        said.append(text.lower())
        if " ".join(said) in blocked:
            return _deny(config, "bash_blocked_command", command=" ".join([name] + said))
        index += 1
    return ALLOW


def _check_shell_string(rest: List[Word], config: Mapping[str, Any], depth: int) -> Decision:
    """A shell's command string is checked as a command. A shell reading its commands from
    standard input (a pipe, a here-string, `-s`, no script at all) cannot be checked, so it
    is denied; so is a `-c` whose string cannot be found unambiguously."""
    value_options = config["bash_shell_value_options"]
    has_command_option = reads_stdin = False
    index = 0
    while index < len(rest):
        text = rest[index].text
        if text == "--":
            index += 1
            break
        if text == "-":
            reads_stdin = True
            index += 1
            break
        if text in value_options:  # -o pipefail, -O extglob, --rcfile FILE
            index += 2
            continue
        if text.startswith("--"):
            index += 1
            continue
        if len(text) > 1 and text[0] in "-+":
            letters = text[1:]
            if text[0] == "-":
                has_command_option = has_command_option or "c" in letters
                reads_stdin = reads_stdin or "s" in letters
            # Each o or O in a cluster (-xo pipefail, +O extglob) takes the next word.
            index += 1 + letters.count("o") + letters.count("O")
            continue
        break
    operands = rest[index:]
    if has_command_option:
        if not operands:
            return _deny(config, "bash_unparseable", problem="a shell -c with no command string")
        return _analyse_command(operands[0].text, config, depth + 1, lenient=False)
    if reads_stdin or not operands:
        return _deny(config, "bash_shell_stdin")
    if any(word.text.startswith("-") and not word.text.startswith("--") and "c" in word.text[1:]
           for word in operands[1:]):
        # An option this rule does not know took a value, and the -c came after it.
        return _deny(config, "bash_unparseable", problem="a shell -c after an option it cannot read")
    return ALLOW  # `bash script.sh`: a script file the rule cannot see into


def _check_exec_options(rest: List[Word], config: Mapping[str, Any], depth: int) -> Decision:
    """`find ... -exec cmd \\;` runs cmd: check it as its own command."""
    index = 0
    while index < len(rest):
        if rest[index].text in config["bash_exec_options"]:
            end = index + 1
            while end < len(rest) and rest[end].text not in (";", "+"):
                end += 1
            decision = _analyse_words(rest[index + 1:end], config, depth + 1)
            if not decision.allowed:
                return decision
            index = end
        index += 1
    return ALLOW
