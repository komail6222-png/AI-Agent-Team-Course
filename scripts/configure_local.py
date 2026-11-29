"""Create ignored local credentials without printing them or overwriting existing configuration."""

import argparse
from pathlib import Path
import secrets

parser = argparse.ArgumentParser()
parser.add_argument("--docker-backend", choices=["native", "wsl"], default="native")
args = parser.parse_args()
target = Path(".env")
if target.exists():
    raise SystemExit(".env already exists; existing configuration was preserved.")
password, root_password = secrets.token_hex(24), secrets.token_hex(24)
text = Path(".env.example").read_text(encoding="utf-8")
text = text.replace("replace_root_password", root_password).replace("replace_me", password)
text = text.replace("DOCKER_BACKEND=native", f"DOCKER_BACKEND={args.docker_backend}")
target.write_text(text, encoding="utf-8")
print("Created ignored .env with random local database passwords; provider remains mock.")
