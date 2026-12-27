#!/bin/sh
# Stands in for `ssh`: runs the command on this machine, in another home folder.
#
# `-F FOLDER` names the pretend machine. In it: `home/` is the account there, `calls` gets every command
# line, and the files `fails` (what to complain of) and `banner` (what login prints) change what happens.
arguments="$*"
carry=no
unlink=
while [ $# -gt 1 ]; do
  case "$1" in
    -F) folder="$2" ;;
    -N) carry=yes ;;
    -R|-L) sockets="$2" ;;
    -o) [ "$2" = StreamLocalBindUnlink=yes ] && unlink=unlink ;;
  esac
  shift
done
printf '%s\n' "$arguments" >> "$folder/calls"
if [ -e "$folder/fails" ]; then
  cat "$folder/fails" >&2
  exit 255
fi
if [ "$carry" = yes ]; then
  exec "$FAKE_SSH_PYTHON" -I -S "$FAKE_SSH_FORWARD" "$folder" "$sockets" $unlink
fi
[ -e "$folder/banner" ] && cat "$folder/banner"
cd "$folder/home" || exit 1
exec /usr/bin/env -i HOME="$folder/home" PATH=/usr/bin:/bin SSH_CONNECTION="a b c d" /bin/sh -c "$1"
