"""Create/upgrade the GAIA schema, views and the read-only agent role. Safe to run repeatedly.

    .venv\\Scripts\\python -m scripts.init_db [--reader-password XXXX]
"""

from __future__ import annotations

import argparse

from app.config import get_settings
from app.db.init import init_database
from app.db.session import get_engine


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reader-password", default=None, help="password for gaia_agent_reader (else AGENT_READER_PASSWORD)")
    args = ap.parse_args()
    s = get_settings()
    init_database(get_engine(), args.reader_password)
    safe = s.database_url.split("@")[-1]
    print(f"database initialised ({safe}); views + gaia_agent_reader provisioned")


if __name__ == "__main__":
    main()
