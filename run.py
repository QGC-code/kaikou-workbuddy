"""Start the local KAIKOU workbench or use its archive from an Agent."""

import argparse
from pathlib import Path
import sys

from kaikou.scripts import learning_store


ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=ROOT / "data" / "learning.sqlite")
    parser.add_argument("action", choices=("serve", "store", "mcp"))
    args, remaining = parser.parse_known_args()
    database = args.db.resolve()
    if args.action == "store":
        return learning_store.main(["--db", str(database), *remaining])
    if args.action == "mcp":
        from workbench.mcp_app import main as mcp
        return mcp(database)
    from workbench.server import main as serve
    return serve(database, remaining)


if __name__ == "__main__":
    sys.exit(main())
