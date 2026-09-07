"""Open-source compliance library (v3.6.0).

A Python library that other projects can use to enforce the
Digital Twin project's 10 ETHICS.md refusals. Apache 2.0
licensed — fork it, adapt it, ship it.

Public API:
- REFUSALS: the 10 refusals as a list of dicts
- Refusal: the dataclass
- audit_project(path): scan a project directory for the 10
  refusal patterns; return an AuditReport
- main(): the compliance-audit CLI entrypoint

Why this is its own library:
The Digital Twin project's ETHICS.md is a binding refusal
stance. Other projects (especially in the relationship-AI
category) face the same dark patterns. By extracting the
stance into a Python library, we make it auditable and
portable.

The library is Apache 2.0 — anyone can use it. We ask
(not require) that you cite the Digital Twin project
in your ETHICS.md if you find the library useful.
"""
from compliance.refusals import (
    REFUSALS,
    Refusal,
    RefusalCategory,
    Severity,
)
from compliance.audit import (
    AuditReport,
    AuditFinding,
    audit_project,
    audit_file,
    audit_text,
)
from compliance.cli import main

__all__ = [
    "REFUSALS",
    "Refusal",
    "RefusalCategory",
    "Severity",
    "AuditReport",
    "AuditFinding",
    "audit_project",
    "audit_file",
    "audit_text",
    "main",
]

__version__ = "1.0.0"
