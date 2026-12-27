"""What `ssh -N -R` and `ssh -N -L` do: listens on one socket and carries each connection to another.

ARGUMENTS: the pretend machine's folder, `listening:target`, and `unlink` when ssh was told to clear a socket
that an earlier one left."""

import os
import socket
import sys
import threading


def forward(folder, remote, local, unlink):
    listener = socket.socket(socket.AF_UNIX)
    if unlink and os.path.lexists(remote):
        os.unlink(remote)
    try:
        listener.bind(remote)
    except OSError:
        sys.stderr.write("Error: remote port forwarding failed for listen path %s\n" % remote)
        return 255
    listener.listen(16)
    with open(os.path.join(folder, "forward.pid"), "w") as handle:
        handle.write(str(os.getpid()))
    while True:
        there, _ = listener.accept()
        threading.Thread(target=relay, args=(there, local), daemon=True).start()


def relay(there, local):
    here = socket.socket(socket.AF_UNIX)
    try:
        here.connect(local)
    except OSError:
        there.close()
        return
    threading.Thread(target=pump, args=(there, here), daemon=True).start()
    pump(here, there)


def pump(source, target):
    try:
        while True:
            data = source.recv(65536)
            if not data:
                break
            target.sendall(data)
        target.shutdown(socket.SHUT_WR)
    except OSError:
        pass


sys.exit(forward(sys.argv[1], *sys.argv[2].split(":"), unlink="unlink" in sys.argv[3:]))
