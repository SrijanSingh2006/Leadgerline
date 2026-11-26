"""Create a clean source archive excluding secrets, dependency folders, caches, and runtime files."""

import zipfile
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
OUT_ZIP = ROOT_DIR / "Ledgerline_Source_Archive.zip"

EXCLUDE_DIRS = {
    ".git",
    "node_modules",
    "dist",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".venv",
    "venv",
    "pgdata",
    "test-results",
    "playwright-report",
}

EXCLUDE_FILES = {
    ".env",
    "Ledgerline_Source_Archive.zip",
}


def main() -> int:
    if OUT_ZIP.exists():
        OUT_ZIP.unlink()
    count = 0
    with zipfile.ZipFile(OUT_ZIP, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(ROOT_DIR.rglob("*")):
            if path.is_dir():
                continue
            rel = path.relative_to(ROOT_DIR)
            if any(part in EXCLUDE_DIRS for part in rel.parts):
                continue
            if rel.name in EXCLUDE_FILES or rel.suffix in (".pyc", ".log"):
                continue
            zf.write(path, arcname=str(Path("ledgerline") / rel))
            count += 1
    print(f"Created clean archive {OUT_ZIP} with {count} files ({OUT_ZIP.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
