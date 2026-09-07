"""The compliance-audit CLI (v3.6.0).

Usage:
    python -m compliance.cli /path/to/project
    python -m compliance.cli /path/to/file.py
    python -m compliance.cli --help

Exit code:
    0 = clean pass (no blockers, no warnings)
    1 = warnings found
    2 = blockers found
    3 = error (e.g. path doesn't exist)
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from compliance.audit import audit_project, audit_file
from compliance.refusals import REFUSALS


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="compliance-audit",
        description=(
            "Audit a project for the Digital Twin project's 10 "
            "ETHICS.md refusal patterns. Apache 2.0."
        ),
    )
    parser.add_argument(
        "path",
        nargs="?",
        default=".",
        help="The project directory or file to audit (default: current directory)",
    )
    parser.add_argument(
        "--refusal",
        action="append",
        default=None,
        help=(
            "Only check this refusal ID (can be repeated). "
            f"Default: all 10. IDs: {[r.id for r in REFUSALS]}"
        ),
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output the report as JSON",
    )
    parser.add_argument(
        "--list-refusals",
        action="store_true",
        help="Print all 10 refusals and exit",
    )
    args = parser.parse_args()

    if args.list_refusals:
        for r in REFUSALS:
            print(f"  {r.id}  [{r.severity.value}]  {r.title}")
            print(f"      ETHICS.md section {r.ethics_section}")
        return 0

    target = Path(args.path)
    if not target.exists():
        print(f"error: path not found: {target}", file=sys.stderr)
        return 3

    if target.is_file():
        report = audit_file(target, refusal_ids=args.refusal)
    else:
        report = audit_project(target, refusal_ids=args.refusal)

    if args.json:
        import json
        print(json.dumps(report.to_dict(), indent=2))
    else:
        _print_human(report)

    if report.has_blockers:
        return 2
    if report.has_warnings:
        return 1
    return 0


def _print_human(report) -> None:
    print(f"Compliance audit — Digital Twin ETHICS.md v3.6.0")
    print(f"Files scanned: {report.files_scanned}")
    print(f"Lines scanned: {report.lines_scanned}")
    print()
    if not report.findings:
        print("✓ Clean pass — no findings.")
        return
    print(f"Findings: {len(report.findings)}")
    blockers = report.blockers()
    warnings = report.warnings()
    if blockers:
        print(f"  Blockers: {len(blockers)}")
    if warnings:
        print(f"  Warnings: {len(warnings)}")
    print()
    for f in report.findings:
        sym = "✗" if f.severity.value == "blocker" else "!"
        print(f"  {sym} {f.refusal_id}  ({f.severity.value})")
        print(f"      {f.file_path}:{f.line_number}")
        print(f"      {f.line_text.strip()[:120]}")


if __name__ == "__main__":
    sys.exit(main())
