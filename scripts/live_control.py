"""Explicitly pause/resume cloud calls without resetting their ledger or making requests."""

import argparse
import json
import os
import tempfile

from app.config import Settings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["pause", "resume"])
    args = parser.parse_args()
    target = Settings().live_control_path
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as stream:
            temporary = stream.name
            stream.write(json.dumps({"paused": args.action == "pause"}).encode())
        os.replace(temporary, target)
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)
    print(f"Cloud calls {args.action}d locally. No AI request sent; ledger and key preserved. Local Ollama uses its own cap.")


if __name__ == "__main__":
    main()
