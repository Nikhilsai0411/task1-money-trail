"""Command-line interface for Money Trail analysis."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from money_trail.engine import TrailLookupError, compute_trail, parse_transactions_file


def build_parser() -> argparse.ArgumentParser:
    """Create CLI argument parser."""
    parser = argparse.ArgumentParser(
        description="Trace all downstream accounts and payments from a starting payment ID."
    )
    parser.add_argument(
        "--file",
        required=True,
        help="Path to the input payments CSV file.",
    )
    parser.add_argument(
        "--start",
        required=True,
        help="Starting transaction ID (must exist and have status SUCCESS).",
    )
    parser.add_argument(
        "--out",
        required=True,
        help="Path where the JSON result will be written.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the Money Trail CLI and return exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)

    input_path = Path(args.file)
    if not input_path.is_file():
        print(f"Error: Input file not found: {input_path}", file=sys.stderr)
        return 1

    try:
        dataset = parse_transactions_file(input_path)
        result = compute_trail(dataset, args.start)
    except TrailLookupError as exc:
        print(f"Error: {exc.message}", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    output_path = Path(args.out)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(result.to_expected_dict(), indent=2),
        encoding="utf-8",
    )
    print(
        f"Trail written to {output_path} "
        f"({len(result.accounts)} accounts, {len(result.payment_ids)} payments, "
        f"{result.bad_rows} bad rows skipped)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
