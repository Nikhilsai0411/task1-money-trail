"""Core package for Money Trail analysis."""

from .engine import (
    ParsedDataset,
    Payment,
    TrailEdge,
    TrailLookupError,
    TrailResult,
    compute_trail,
    parse_transactions_csv,
    parse_transactions_file,
)

__all__ = [
    "ParsedDataset",
    "Payment",
    "TrailEdge",
    "TrailLookupError",
    "TrailResult",
    "compute_trail",
    "parse_transactions_csv",
    "parse_transactions_file",
]
