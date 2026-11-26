"""Generate template CSVs, synthetic demo CSVs, or 100k+ row benchmark CSVs."""

import argparse
import csv
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR / "backend"))

from app.services.demo_data import (  # noqa: E402
    BANK_HEADERS,
    GATEWAY_HEADERS,
    LEDGER_HEADERS,
    generate_benchmark_rows,
    generate_demo_csvs,
    generate_template_csv,
)


def write_templates_and_demo() -> None:
    tpl_dir = ROOT_DIR / "sample_data" / "templates"
    demo_dir = ROOT_DIR / "sample_data" / "demo"
    tpl_dir.mkdir(parents=True, exist_ok=True)
    demo_dir.mkdir(parents=True, exist_ok=True)

    for src in ("payments_ledger", "gateway_settlements", "bank_statements"):
        fname, content = generate_template_csv(src)
        (tpl_dir / fname).write_text(content, encoding="utf-8")

    csvs = generate_demo_csvs()
    mapping = {
        "payments_ledger": "payments_ledger_demo.csv",
        "gateway_settlements": "gateway_settlements_demo.csv",
        "bank_statements": "bank_statements_demo.csv",
        "bank_statements_late_arrival": "bank_statements_late_arrival.csv",
    }
    for key, fname in mapping.items():
        (demo_dir / fname).write_text(csvs[key], encoding="utf-8")

    print(f"Wrote templates to {tpl_dir} and demo feeds to {demo_dir}")


def write_benchmark(num_payments: int, seed: int, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    data = generate_benchmark_rows(num_payments=num_payments, seed=seed)
    files = {
        "payments_ledger": ("payments_ledger_benchmark.csv", LEDGER_HEADERS),
        "gateway_settlements": ("gateway_settlements_benchmark.csv", GATEWAY_HEADERS),
        "bank_statements": ("bank_statements_benchmark.csv", BANK_HEADERS),
    }
    for key, (fname, headers) in files.items():
        path = out_dir / fname
        with path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f, lineterminator="\n")
            writer.writerow(headers)
            writer.writerows(data[key])
        print(f"Wrote {len(data[key])} rows to {path}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Ledgerline deterministic data generator")
    parser.add_argument(
        "--profile",
        choices=["demo", "benchmark-100k", "custom"],
        default="demo",
    )
    parser.add_argument("--scale", type=int, default=100_000, help="Number of payment rows for benchmark/custom")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out-dir", type=str, default=str(ROOT_DIR / "sample_data" / "benchmark"))
    args = parser.parse_args()

    if args.profile == "demo":
        write_templates_and_demo()
    elif args.profile == "benchmark-100k":
        write_benchmark(100_000, args.seed, Path(args.out_dir))
    else:
        write_benchmark(args.scale, args.seed, Path(args.out_dir))
    return 0


if __name__ == "__main__":
    sys.exit(main())
