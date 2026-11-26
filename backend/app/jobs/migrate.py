"""Versioned SQL migration runner executed under the migration database role."""

import hashlib
import logging
import sys
from pathlib import Path
from typing import Optional

_BACKEND_DIR = str(Path(__file__).resolve().parents[2])
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

import psycopg

from app.config import get_settings

logger = logging.getLogger(__name__)


def run_migrations(migration_dsn: Optional[str] = None, migrations_dir: Optional[Path] = None) -> list[str]:
    """Apply pending *.sql migrations in lexical order and record checksums."""
    settings = get_settings()
    dsn = migration_dsn or settings.migration_database_url
    m_dir = migrations_dir or settings.migrations_dir

    sql_files = sorted(m_dir.glob("*.sql"))
    if not sql_files:
        raise RuntimeError(f"No migration files found in {m_dir}")

    applied: list[str] = []
    with psycopg.connect(dsn, autocommit=False) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version TEXT PRIMARY KEY,
                    checksum TEXT NOT NULL,
                    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
        conn.commit()

        for sql_file in sql_files:
            version = sql_file.name
            sql_text = sql_file.read_text(encoding="utf-8")
            checksum = hashlib.sha256(sql_text.encode("utf-8")).hexdigest()

            with conn.cursor() as cur:
                cur.execute(
                    "SELECT checksum FROM schema_migrations WHERE version = %s",
                    (version,),
                )
                row = cur.fetchone()
                if row is not None:
                    existing_checksum = row[0]
                    if existing_checksum != checksum:
                        raise RuntimeError(
                            f"Checksum mismatch for already-applied migration {version}: "
                            f"expected {existing_checksum}, got {checksum}"
                        )
                    continue

                logger.info("Applying migration %s", version)
                cur.execute(sql_text)
                cur.execute(
                    "INSERT INTO schema_migrations (version, checksum) VALUES (%s, %s)",
                    (version, checksum),
                )
            conn.commit()
            applied.append(version)

    return applied


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    result = run_migrations()
    if result:
        print("Applied migrations:", ", ".join(result))
    else:
        print("Database schema is up to date.")
    sys.exit(0)
