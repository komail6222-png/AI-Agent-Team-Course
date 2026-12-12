"""Run the Docker worker on an owner-controlled Unix socket directory."""

import argparse
import os
from pathlib import Path

import uvicorn

from app.config import Settings
from app.sandbox_worker import create_worker_app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", type=Path, required=True)
    args = parser.parse_args()
    if os.name != "posix":
        parser.error("The worker requires a Unix socket")
    path = args.socket
    directory = path.parent
    if not path.is_absolute() or not directory.is_dir() or directory.resolve() != directory:
        parser.error("Use a real, absolute socket directory")
    permissions = directory.stat()
    if permissions.st_uid != os.getuid() or permissions.st_mode & 0o027:
        parser.error("The socket directory must be owned by this worker and mode 0750 or more restrictive")
    if path.exists() or path.is_symlink():
        parser.error("The socket pathname is already in use")
    settings = Settings(_env_file=None)
    app = create_worker_app(settings, path)
    uvicorn.run(app, uds=str(path), access_log=False, workers=1)


if __name__ == "__main__":
    main()
