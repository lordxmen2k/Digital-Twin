# Digital Twin — Documentation

The Digital Twin is a voice-first, memory-equipped, private
AI companion running on your own machine. This index links
to every doc the project ships.

## For new users

- [QUICKSTART.md](QUICKSTART.md) — get the backend + bot + web UI running
- [ARCHITECTURE.md](ARCHITECTURE.md) — how the system is laid out

## For contributors

- [ETHICS.md](../ETHICS.md) — the binding refusal stance. Read this
  before any feature work.
- [MVP_SPEC.md](MVP_SPEC.md) — the original v1.0 MVP spec
- [SPEC_V2_LOOK_AND_VIDEO.md](SPEC_V2_LOOK_AND_VIDEO.md) — the v2.x
  look-and-video series
- [SPEC_V3_PRIVATE_SUITE.md](SPEC_V3_PRIVATE_SUITE.md) — the v3.x
  "private suite" series (8 sub-releases)

## For v3.x design notes

- [DESIGN_V3_5_MCP.md](DESIGN_V3_5_MCP.md) — the MCP server's
  5 hard constraints (localhost-only, no service tokens, etc.)
- [DESIGN_V3_8_PROACTIVE_PINGS.md](DESIGN_V3_8_PROACTIVE_PINGS.md) —
  the proactive pings' 7 hard constraints (weekly cap, "good
  reason" gate, no streaks, etc.)

## For operators

- [DEPLOYMENT.md](DEPLOYMENT.md) — production deployment guide

## The 10 ETHICS.md refusals (also enforced in code)

The v3.6.0 release extracted these into a Python library:

- `no-conversation-prolongation` (2.1)
- `no-exit-guilt` (2.2)
- `no-streaks` (2.3)
- `no-romantic-framing` (2.4)
- `no-manufactured-vulnerability` (2.5)
- `no-third-party-affect-apis` (2.6)
- `no-pay-to-engage` (2.7)
- `no-user-image-upload` (2.8)
- `no-public-exposure-without-disclosure` (2.9)
- `no-auto-opt-in` (2.10)

Run `compliance-audit /path/to/project` to scan any project for these.

## The v3.0 private-suite series at a glance

| Version | What | Hard guarantee |
|---------|------|---------------|
| v3.1.0 | Onboarding Step 6 + Export formats | ETHICS.md disclosure in every export |
| v3.2.0 | Persona mode (4 modes) | No romantic / professional / roleplay modes (tested) |
| v3.3.0 | Voice-memo journal | Never in LLM context; sensitive content summarized, not re-narrated |
| v3.4.0 | Multi-modal memory (image attachments) | 100MB cap; raw bytes never reach the LLM |
| v3.5.0 | MCP server + A2A manifest | Localhost-only; no service tokens; 6-tool allowlist |
| v3.6.0 | Open-source refusal library | Apache 2.0; 10 refusals as Python dataclasses |
| v3.7.0 | Voice style mirroring | 5 mirrors + 4 NOT mirrors (closed sets) |
| v3.8.0 | Proactive pings | 1/week cap; "good reason" gate; 6 forbidden reasons |

Every hard guarantee has at least one test that would fail if
someone tried to weaken it. The build is not green if any guard
is bypassed.

## License

Apache 2.0 — see [LICENSE](../LICENSE).
Copyright 2026 Tico Internet LLC.
