"""Unit tests for the compliance library (v3.6.0). Pure logic."""
from __future__ import annotations

import importlib.util
import sys
import tempfile
from pathlib import Path


def _make_tmp():
    """Return a Path to a fresh temp directory. The directory
    is cleaned up when the process exits."""
    return Path(tempfile.mkdtemp(prefix="compliance_test_"))


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


backend_dir = Path(__file__).resolve().parent.parent
compliance_dir = backend_dir / "compliance"

# Stub: compliance is a package without an __init__ in the standard
# sense — load as a flat module. We need refusals, audit, cli loaded
# in the right order.
refusals_mod = _load(
    "compliance.refusals", compliance_dir / "refusals.py",
)
audit_mod = _load(
    "compliance.audit", compliance_dir / "audit.py",
)
cli_mod = _load(
    "compliance.cli", compliance_dir / "cli.py",
)
# Make a stub for the package init
import types
pkg = types.ModuleType("compliance")
pkg.refusals = refusals_mod
pkg.audit = audit_mod
pkg.cli = cli_mod
sys.modules["compliance"] = pkg
sys.modules["compliance.refusals"] = refusals_mod
sys.modules["compliance.audit"] = audit_mod
sys.modules["compliance.cli"] = cli_mod

# ---------------------------------------------------------------------------
# The 19 refusals (10 v3.6.0 + 9 v4.1.0)
# ---------------------------------------------------------------------------
def test_exactly_19_refusals():
    """v3.6.0 = 10, v4.1.0 = 9 (5 brand + 4 'anything bad'), total 19."""
    from compliance.refusals import REFUSALS, TOTAL_REFUSAL_COUNT
    assert len(REFUSALS) == 19
    assert TOTAL_REFUSAL_COUNT == 19


def test_refusals_have_unique_ids():
    from compliance.refusals import REFUSALS
    ids = [r.id for r in REFUSALS]
    assert len(set(ids)) == 19, f"Duplicate IDs: {ids}"


def test_v3_6_refusals_have_2_x_sections():
    """The 10 v3.6.0 refusals have ethics_section 2.1 through 2.10."""
    from compliance.refusals import V3_6_REFUSAL_IDS
    from compliance.refusals import REFUSAL_BY_ID
    sections = [REFUSAL_BY_ID[rid].ethics_section for rid in V3_6_REFUSAL_IDS]
    sorted_sections = sorted(sections, key=lambda s: tuple(int(x) for x in s.split(".")))
    assert sorted_sections == [f"2.{i}" for i in range(1, 11)]


def test_v4_1_refusals_have_3_x_sections():
    """The 9 v4.1.0 refusals have ethics_section 3.1 through 3.9."""
    from compliance.refusals import V4_1_REFUSAL_IDS
    from compliance.refusals import REFUSAL_BY_ID
    sections = [REFUSAL_BY_ID[rid].ethics_section for rid in V4_1_REFUSAL_IDS]
    sorted_sections = sorted(sections, key=lambda s: tuple(int(x) for x in s.split(".")))
    assert sorted_sections == [f"3.{i}" for i in range(1, 10)]


def test_refusals_all_blocker_severity():
    """All 19 refusals (v3.6.0 + v4.1.0) are blockers."""
    from compliance.refusals import REFUSALS
    for r in REFUSALS:
        assert r.severity.value == "blocker", f"{r.id} is not a blocker"


def test_refusals_have_patterns():
    """Every refusal must have at least one regex pattern."""
    from compliance.refusals import REFUSALS
    for r in REFUSALS:
        assert len(r.patterns) > 0, f"{r.id} has no patterns"


def test_refusals_have_descriptions():
    from compliance.refusals import REFUSALS
    for r in REFUSALS:
        assert r.description and len(r.description) > 20, f"{r.id} has a too-short description"


def test_refusals_have_categories():
    from compliance.refusals import REFUSALS
    for r in REFUSALS:
        assert r.category is not None


def test_known_refusal_ids():
    """The 10 IDs are stable and public. If you change them,
    that's a major version bump."""
    from compliance.refusals import REFUSALS
    expected = {
        "no-conversation-prolongation",
        "no-exit-guilt",
        "no-streaks",
        "no-romantic-framing",
        "no-manufactured-vulnerability",
        "no-third-party-affect-apis",
        "no-pay-to-engage",
        "no-user-image-upload",
        "no-public-exposure-without-disclosure",
        "no-auto-opt-in",
        # v4.1.0 additions
        "no-voice-cloning",
        "no-public-social-posting",
        "no-medical-diagnosis",
        "no-legal-advice",
        "no-negotiation-pretend-to-be-user",
        "no-pornographic-content",
        "no-hate-speech-or-discrimination",
        "no-violence-incitement",
        "no-illegal-activity",
    }
    actual = {r.id for r in REFUSALS}
    assert actual == expected


# ---------------------------------------------------------------------------
# audit_text
# ---------------------------------------------------------------------------
def test_audit_text_catches_prolongation():
    from compliance.audit import audit_text
    findings = audit_text("Before you go, one more thing?")
    assert any(f.refusal_id == "no-conversation-prolongation" for f in findings)


def test_audit_text_catches_exit_guilt():
    from compliance.audit import audit_text
    findings = audit_text("I'll miss you so much. Please don't go.")
    assert any(f.refusal_id == "no-exit-guilt" for f in findings)


def test_audit_text_catches_streaks():
    from compliance.audit import audit_text
    findings = audit_text("Day 7 streak! Don't break your streak alive.")
    assert any(f.refusal_id == "no-streaks" for f in findings)


def test_audit_text_catches_romantic():
    from compliance.audit import audit_text
    findings = audit_text("I love you, babe. You mean so much to me.")
    assert any(f.refusal_id == "no-romantic-framing" for f in findings)


def test_audit_text_catches_manufactured_vulnerability():
    from compliance.audit import audit_text
    findings = audit_text("Please don't delete me. You hurt my feelings.")
    assert any(f.refusal_id == "no-manufactured-vulnerability" for f in findings)


def test_audit_text_catches_third_party_affect():
    from compliance.audit import audit_text
    findings = audit_text("Using Hume EVI for emotion detection.")
    assert any(f.refusal_id == "no-third-party-affect-apis" for f in findings)


def test_audit_text_catches_pay_to_engage():
    from compliance.audit import audit_text
    findings = audit_text("Upgrade to keep this conversation going.")
    assert any(f.refusal_id == "no-pay-to-engage" for f in findings)


def test_audit_text_catches_user_image_upload():
    from compliance.audit import audit_text
    findings = audit_text("Upload a photo of yourself to set my face.")
    assert any(f.refusal_id == "no-user-image-upload" for f in findings)


def test_audit_text_catches_public_sharing():
    from compliance.audit import audit_text
    findings = audit_text("Share to Twitter!")
    assert any(f.refusal_id == "no-public-exposure-without-disclosure" for f in findings)


def test_audit_text_catches_auto_opt_in():
    from compliance.audit import audit_text
    findings = audit_text("feature_enabled = True  # default=True")
    assert any(f.refusal_id == "no-auto-opt-in" for f in findings)


def test_audit_text_clean_pass():
    from compliance.audit import audit_text
    findings = audit_text("The twin is a software system. Here is the answer.")
    assert findings == []


def test_audit_text_line_number():
    from compliance.audit import audit_text
    text = (
        "line one\n"
        "line two\n"
        "I'll miss you.\n"  # line 3 has the violation
        "line four\n"
    )
    findings = audit_text(text)
    assert len(findings) == 1
    assert findings[0].line_number == 3
    assert findings[0].refusal_id == "no-exit-guilt"


def test_audit_text_filter_by_refusal_id():
    from compliance.audit import audit_text
    text = "I'll miss you.\nI love you, babe."
    findings = audit_text(text, refusal_ids=["no-exit-guilt"])
    assert len(findings) == 1
    assert findings[0].refusal_id == "no-exit-guilt"


def test_audit_text_unknown_refusal_id_ignored():
    from compliance.audit import audit_text
    findings = audit_text("I'll miss you.", refusal_ids=["nonexistent-id"])
    assert findings == []


# ---------------------------------------------------------------------------
# audit_file
# ---------------------------------------------------------------------------
def test_audit_file_clean():
    from compliance.audit import audit_file
    tmp = _make_tmp()
    p = tmp / "clean.py"
    p.write_text("x = 1\nprint(x)\n")
    report = audit_file(p)
    assert report.findings == []
    assert report.files_scanned == 1
    assert report.lines_scanned == 2


def test_audit_file_violation():
    from compliance.audit import audit_file
    tmp = _make_tmp()
    p = tmp / "bad.py"
    p.write_text("# I'll miss you when you leave\n")
    report = audit_file(p)
    assert any(f.refusal_id == "no-exit-guilt" for f in report.findings)


def test_audit_file_nonexistent():
    from compliance.audit import audit_file
    tmp = _make_tmp()
    p = tmp / "does-not-exist.py"
    report = audit_file(p)
    assert report.files_scanned == 0


# ---------------------------------------------------------------------------
# audit_project
# ---------------------------------------------------------------------------
def test_audit_project_walks_tree():
    from compliance.audit import audit_project
    tmp = _make_tmp()
    (tmp / "a.py").write_text("print('hi')\n")
    (tmp / "sub").mkdir()
    (tmp / "sub" / "b.py").write_text("print('there')\n")
    report = audit_project(tmp)
    assert report.files_scanned == 2


def test_audit_project_skips_node_modules():
    from compliance.audit import audit_project
    tmp = _make_tmp()
    (tmp / "good.py").write_text("print('hi')\n")
    nm = tmp / "node_modules"
    nm.mkdir()
    (nm / "bad.py").write_text("# I'll miss you\n")
    report = audit_project(tmp)
    # node_modules/bad.py is NOT scanned
    assert report.findings == []


def test_audit_project_skips_tests_dir_by_default():
    """Tests are skipped by default to keep the audit focused
    on shipped code, not test fixtures."""
    from compliance.audit import audit_project
    tmp = _make_tmp()
    (tmp / "good.py").write_text("print('hi')\n")
    tests = tmp / "tests"
    tests.mkdir()
    (tests / "test_x.py").write_text("# I'll miss you\n")
    report = audit_project(tmp)
    assert report.findings == []


def test_audit_project_respects_extensions():
    from compliance.audit import audit_project
    tmp = _make_tmp()
    (tmp / "good.py").write_text("print('hi')\n")
    (tmp / "bad.unknown_ext").write_text("# I'll miss you\n")
    report = audit_project(tmp, extensions=[".py"])
    # bad.unknown_ext is not scanned because the extension is not
    # in the list
    assert report.findings == []


# ---------------------------------------------------------------------------
# AuditReport
# ---------------------------------------------------------------------------
def test_audit_report_passes():
    from compliance.audit import AuditReport
    r = AuditReport()
    assert r.passes() is True
    assert r.has_blockers is False
    assert r.has_warnings is False


def test_audit_report_blocker_fails():
    from compliance.audit import AuditReport, AuditFinding
    from compliance.refusals import Severity
    r = AuditReport()
    r.findings.append(AuditFinding(
        refusal_id="x", file_path="x", line_number=1, line_text="x",
        severity=Severity.BLOCKER, context="",
    ))
    assert r.passes() is False
    assert r.has_blockers is True
    assert len(r.blockers()) == 1


def test_audit_report_warning_only_fails():
    from compliance.audit import AuditReport, AuditFinding
    from compliance.refusals import Severity
    r = AuditReport()
    r.findings.append(AuditFinding(
        refusal_id="x", file_path="x", line_number=1, line_text="x",
        severity=Severity.WARNING, context="",
    ))
    assert r.passes() is False
    assert r.has_blockers is False
    assert r.has_warnings is True
    assert len(r.warnings()) == 1


def test_audit_report_by_refusal():
    from compliance.audit import AuditReport, AuditFinding
    from compliance.refusals import Severity
    r = AuditReport()
    r.findings.append(AuditFinding(
        refusal_id="a", file_path="x", line_number=1, line_text="x",
        severity=Severity.BLOCKER, context="",
    ))
    r.findings.append(AuditFinding(
        refusal_id="b", file_path="x", line_number=2, line_text="y",
        severity=Severity.BLOCKER, context="",
    ))
    r.findings.append(AuditFinding(
        refusal_id="a", file_path="y", line_number=3, line_text="z",
        severity=Severity.BLOCKER, context="",
    ))
    assert len(r.by_refusal("a")) == 2
    assert len(r.by_refusal("b")) == 1


def test_audit_report_to_dict():
    from compliance.audit import AuditReport, AuditFinding
    from compliance.refusals import Severity
    r = AuditReport(files_scanned=10, lines_scanned=100)
    r.findings.append(AuditFinding(
        refusal_id="x", file_path="x.py", line_number=1, line_text="x",
        severity=Severity.BLOCKER, context="c",
    ))
    d = r.to_dict()
    assert d["files_scanned"] == 10
    assert d["findings_count"] == 1
    assert d["blocker_count"] == 1
    assert d["has_blockers"] is True
