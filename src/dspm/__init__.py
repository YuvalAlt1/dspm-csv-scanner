"""DSPM CSV scanner: finds sensitive data in CSV files."""

from .detectors import Confidence, DataType, Match, detect
from .scanner import Finding, ScanError, ScanResult, scan_csv

__version__ = "0.1.0"

__all__ = [
    "Confidence",
    "DataType",
    "Finding",
    "Match",
    "ScanError",
    "ScanResult",
    "detect",
    "scan_csv",
]
