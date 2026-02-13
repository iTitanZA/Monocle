#!/usr/bin/env python3
"""Initialize Monocle database from schema. Run from project root or backend."""

import os
import sys

# Add backend to path so monocle is importable
backend = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if backend not in sys.path:
    sys.path.insert(0, backend)

from monocle.db import get_schema_path, init_db


def main() -> int:
    localappdata = os.environ.get("LOCALAPPDATA", os.environ.get("APPDATA", ""))
    if localappdata:
        base = os.path.join(localappdata, "Monocle")
    else:
        base = os.path.join(os.path.expanduser("~"), ".monocle")
    os.makedirs(base, exist_ok=True)
    db_path = os.path.join(base, "monocle.db")

    schema_path = get_schema_path()
    if not schema_path.exists():
        print(f"Schema not found: {schema_path}", file=sys.stderr)
        return 1

    try:
        init_db(db_path)
        print(f"Database initialized: {db_path}")
        return 0
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
