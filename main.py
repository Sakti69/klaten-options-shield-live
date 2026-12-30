"""Klaten Options Shield — sandbox handoff for the bind receipt.

The offline grader runs this entrypoint with no network and no secrets.
Its single job is to place PREDICTED.json, the signed bind receipt that
links this repository to the fresh predicted.gg agent, into the output
directory unchanged. All trading logic lives in bot.py and runs on the
entrant's own machine during the race; nothing here trades.
"""

import os
import shutil
import sys
from pathlib import Path

RECEIPT_NAME = "PREDICTED.json"


def deliver_receipt() -> int:
    """Copy the bind receipt into place; return a process exit code."""
    source_dir = Path(os.getenv("MAKEFUN_BOT_DIR") or "/bot")
    target_dir = Path(os.getenv("MAKEFUN_OUTPUT_DIR") or "/output")
    origin = source_dir / RECEIPT_NAME
    destination = target_dir / RECEIPT_NAME
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(origin, destination)
    except OSError as problem:
        sys.stderr.write(f"could not deliver bind receipt: {problem}\n")
        return 1
    sys.stdout.write(f"bind receipt delivered to {destination}\n")
    return 0


if __name__ == "__main__":
    sys.exit(deliver_receipt())
