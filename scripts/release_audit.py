"""Read-only local release status; --require-public refuses an unfinished public deployment."""

import argparse
import json

from app.expertise import registry
from app.local_runtime import release_readiness


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-public", action="store_true")
    args = parser.parse_args()
    report = release_readiness()
    report["skill_registry_sha256"] = registry().digest
    report["agent_identities"] = [agent["name"] for agent in registry().catalog()["agents"]]
    report["ai_requests_sent"] = 0
    print(json.dumps(report, indent=2))
    if args.require_public and not report["public_ready"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
