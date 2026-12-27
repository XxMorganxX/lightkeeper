"""Runs the `lightkeeper` command with another config and another copy of the code: CONFIG ROOT ARGUMENTS..."""

import json
import os
import sys

from lightkeeper.control.cli import main

if __name__ == "__main__":
    with open(sys.argv[1]) as handle:
        config = json.load(handle)
    sys.exit(main(sys.argv[3:], config=config, root=sys.argv[2],
                  launcher=[sys.executable, os.path.abspath(__file__), *sys.argv[1:3]]))
