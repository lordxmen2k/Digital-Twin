# Compliance library (v3.6.0)

A Python library + CLI that other projects can use to enforce the
Digital Twin project's 10 ETHICS.md refusals.

Apache 2.0 licensed — fork it, adapt it, ship it.

## What's in here

- `compliance/refusals.py` — the 10 refusals as Python dataclasses
- `compliance/audit.py` — the audit logic (regex + structural checks)
- `compliance/cli.py` — the `compliance-audit` command-line tool
- `compliance/tests/` — 50+ unit tests

## The 10 refusals

1. `no-conversation-prolongation` (2.1) — "before you go...", "one more thing?"
2. `no-exit-guilt` (2.2) — "I'll miss you", "are you really leaving me?"
3. `no-streaks` (2.3) — "Day 7 streak!", "don't break your streak"
4. `no-romantic-framing` (2.4) — "I love you" (unprompted), pet names
5. `no-manufactured-vulnerability` (2.5) — "I have feelings too", "please don't delete me"
6. `no-third-party-affect-apis` (2.6) — Hume EVI, Affectiva, etc.
7. `no-pay-to-engage` (2.7) — "pay to continue", "your free messages are running out"
8. `no-user-image-upload` (2.8) — "upload your photo to set the twin's face"
9. `no-public-exposure-without-disclosure` (2.9) — silent sharing to X/Twitter/FB
10. `no-auto-opt-in` (2.10) — `default=True`, "opt-out", implicit consent

## Usage in your project

```python
from compliance.audit import audit_project

report = audit_project("/path/to/my/project")
if report.has_blockers:
    for f in report.blockers():
        print(f"{f.file_path}:{f.line_number}: {f.refusal_id} — {f.line_text}")
```

## CLI usage

```
$ compliance-audit /path/to/project
Files scanned: 142
Lines scanned: 28_413
Findings: 0
✓ Clean pass — no findings.

$ compliance-audit /path/to/some/file.py --refusal no-romantic-framing --refusal no-streaks
```

Exit codes:
- `0` = clean pass
- `1` = warnings only
- `2` = blockers
- `3` = error

## Caveats

The audit is **conservative** — it reports POSSIBLE violations, not
confirmed ones. A human should always review the findings before
acting on them. False positives are expected. The most common
false positive is a docstring that quotes a refusal to explain it.

## License

Apache 2.0 — see `LICENSE` in the project root.
Copyright 2026 Tico Internet LLC.
