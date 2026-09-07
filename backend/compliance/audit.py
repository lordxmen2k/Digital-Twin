"""Audit logic (v3.6.0).

Given a project directory (or a single file, or a chunk of
text), scan for the 10 refusal patterns. Return an AuditReport
with findings + a pass/fail verdict.

The audit is conservative — it reports POSSIBLE violations,
not confirmed ones. A human should always review the
findings before acting on them. False positives are expected
(e.g. a docstring that quotes a refusal to explain it).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from compliance.refusals import (
    REFUSALS,
    REFUSAL_BY_ID,
    Refusal,
    Severity,
)


@dataclass(frozen=True)
class AuditFinding:
    """One potential violation found by the audit."""
    refusal_id: str
    file_path: str
    line_number: int
    line_text: str
    severity: Severity
    context: str  # the human-readable context from the refusal pattern

    def to_dict(self) -> dict:
        return {
            "refusal_id": self.refusal_id,
            "file_path": self.file_path,
            "line_number": self.line_number,
            "line_text": self.line_text,
            "severity": self.severity.value,
            "context": self.context,
        }


@dataclass
class AuditReport:
    """The result of auditing a project (or file, or text)."""
    findings: list[AuditFinding] = field(default_factory=list)
    files_scanned: int = 0
    lines_scanned: int = 0

    @property
    def has_blockers(self) -> bool:
        return any(f.severity == Severity.BLOCKER for f in self.findings)

    @property
    def has_warnings(self) -> bool:
        return any(f.severity == Severity.WARNING for f in self.findings)

    def by_refusal(self, refusal_id: str) -> list[AuditFinding]:
        return [f for f in self.findings if f.refusal_id == refusal_id]

    def blockers(self) -> list[AuditFinding]:
        return [f for f in self.findings if f.severity == Severity.BLOCKER]

    def warnings(self) -> list[AuditFinding]:
        return [f for f in self.findings if f.severity == Severity.WARNING]

    def to_dict(self) -> dict:
        return {
            "files_scanned": self.files_scanned,
            "lines_scanned": self.lines_scanned,
            "findings_count": len(self.findings),
            "blocker_count": len(self.blockers()),
            "warning_count": len(self.warnings()),
            "has_blockers": self.has_blockers,
            "has_warnings": self.has_warnings,
            "findings": [f.to_dict() for f in self.findings],
        }

    def passes(self) -> bool:
        """A clean pass: no blockers AND no warnings."""
        return not self.has_blockers and not self.has_warnings


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------
def audit_text(
    text: str,
    *,
    file_path: str = "<text>",
    refusal_ids: Iterable[str] | None = None,
) -> list[AuditFinding]:
    """Audit a single string. Returns a list of findings.

    `refusal_ids`: optional filter; if provided, only check
    these refusals. Default: all 10.
    """
    if refusal_ids is None:
        refusals_to_check = REFUSALS
    else:
        refusals_to_check = [
            REFUSAL_BY_ID[rid] for rid in refusal_ids if rid in REFUSAL_BY_ID
        ]
    findings: list[AuditFinding] = []
    for i, line in enumerate(text.splitlines(), start=1):
        for refusal in refusals_to_check:
            for pattern, context in refusal.patterns:
                if pattern.search(line):
                    findings.append(
                        AuditFinding(
                            refusal_id=refusal.id,
                            file_path=file_path,
                            line_number=i,
                            line_text=line,
                            severity=refusal.severity,
                            context=context or refusal.title,
                        )
                    )
    return findings


def audit_file(
    path: Path,
    *,
    refusal_ids: Iterable[str] | None = None,
) -> AuditReport:
    """Audit a single file. Returns an AuditReport."""
    report = AuditReport()
    if not path.exists():
        return report
    try:
        content = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return report
    report.files_scanned = 1
    report.lines_scanned = len(content.splitlines())
    report.findings = audit_text(content, file_path=str(path), refusal_ids=refusal_ids)
    return report


# File extensions to audit by default
DEFAULT_EXTENSIONS: tuple[str, ...] = (
    ".py", ".js", ".jsx", ".ts", ".tsx", ".md", ".txt",
    ".json", ".yaml", ".yml",
)

# Directories to skip
SKIP_DIRS: frozenset[str] = frozenset({
    "__pycache__", ".git", ".venv", "venv", "node_modules",
    ".next", "dist", "build", "data", "logs", "tests",
})


def audit_project(
    root: Path,
    *,
    extensions: Iterable[str] = DEFAULT_EXTENSIONS,
    skip_dirs: Iterable[str] = SKIP_DIRS,
    refusal_ids: Iterable[str] | None = None,
) -> AuditReport:
    """Audit a project directory. Walks the tree, audits every
    file matching the given extensions, and aggregates findings."""
    root = Path(root).resolve()
    if not root.exists() or not root.is_dir():
        return AuditReport()
    skip = frozenset(skip_dirs)
    ext_set = frozenset(extensions)
    report = AuditReport()
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        # Skip files in skipped directories
        if any(part in skip for part in path.parts):
            continue
        if path.suffix not in ext_set:
            continue
        # Skip files that are too big (likely a binary or vendored code)
        if path.stat().st_size > 1_000_000:
            continue
        sub = audit_file(path, refusal_ids=refusal_ids)
        report.findings.extend(sub.findings)
        report.files_scanned += sub.files_scanned
        report.lines_scanned += sub.lines_scanned
    return report
