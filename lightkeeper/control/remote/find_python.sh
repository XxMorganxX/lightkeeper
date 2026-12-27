# Finds a Python new enough, then lets it read the program from stdin. Not `sh -s`: some shells read
# ahead, and would swallow part of what is meant for Python.
#
# This text is constant and is sent as one line, because the account's login shell sees it first and
# that may be bash, zsh, fish or tcsh. So: no single quotes, no exclamation marks, and every line must
# still be right when the next one follows it after a space.
PATH="$PATH:$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin";
export PATH;
for name in python3 python3.14 python3.13 python3.12 python3.11 python3.10 python3.9; do
found=$(command -v "$name") || continue;
"$found" -I -c "import sys; sys.exit(sys.version_info < (3, 9))" </dev/null >/dev/null 2>&1 || continue;
exec "$found" -I -c "import sys; exec(sys.stdin.buffer.read(int(sys.stdin.buffer.readline())))";
done;
exit 41
