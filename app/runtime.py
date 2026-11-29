"""Keep the existing WSL distribution active while Windows uses its database/engine."""

import os
import subprocess
from time import monotonic, sleep

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError


class RuntimeKeeper:
    def __init__(self, settings):
        self.settings = settings
        self.process = None

    def start(self):
        if os.name == "nt" and self.settings.docker_backend == "wsl":
            self.process = subprocess.Popen(
                ["wsl", "-u", "root", "-e", "sleep", "infinity"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )

    def close(self):
        if self.process is not None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()


def wait_database(engine, seconds=30):
    deadline = monotonic() + seconds
    while True:
        try:
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
            return
        except SQLAlchemyError:
            if monotonic() >= deadline:
                raise RuntimeError(
                    "MySQL is unavailable after 30 seconds. Start Compose and check .env."
                ) from None
            sleep(1)
