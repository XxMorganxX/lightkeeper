# Claude Code runs this before each command of a session (CLAUDE_ENV_FILE). It tells every command the address
# and the key of the session's own inbox, where other sessions of the person leave messages. No agent needs them.
unset CLAUDE_CODE_MESSAGING_SOCKET CLAUDE_CODE_MESSAGING_TOKEN
