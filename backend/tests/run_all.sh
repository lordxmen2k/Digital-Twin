#!/usr/bin/env bash
# Run all unit tests. Pure Python — no pytest required.
#
# Usage:
#   bash tests/run_all.sh         # all unit tests
#   bash tests/run_all.sh unit    # all unit tests (same as default)
#   bash tests/run_all.sh smoke   # e2e smoke (static mode by default)
#
# Each test_* directory has a run_*.py that loads the module
# fresh and exercises the test functions.

set -e
cd "$(dirname "$0")/.."

MODE="${1:-unit}"

if [ "$MODE" = "smoke" ]; then
    echo "Running e2e smoke (static mode)..."
    python3 tests/run_e2e_smoke.py
    exit $?
fi

# All unit test runners. Add new ones here.
RUNNERS=(
    "run_look_tests"
    "run_video_tests"
    "run_exporter_tests"
    "run_persona_modes_tests"
    "run_journal_tests"
    "run_memory_attachments_tests"
    "run_mcp_tests"
    "run_compliance_tests"
    "run_voice_style_mirror_tests"
    "run_pings_tests"
    "run_skill_foundation_tests"
    "run_v42_tests"
    "run_reservoir_tests"
    "run_movie_skill_tests"
    "run_v45_tests"
    "run_v46_tests"
    "run_v47_tests"
    "run_v50_tests"
    "run_v51_tests"
    "run_v52_tests"
    "run_v53_tests"
    "run_v531_tests"
    "run_v54_tests"
    "run_v55_tests"
    "run_v56_tests"
    "run_v57_tests"
    "run_v58_tests"
    "run_v59_tests"
    "run_v60_tests"
)

TOTAL_PASS=0
TOTAL_FAIL=0
FAILED=()

for r in "${RUNNERS[@]}"; do
    echo ""
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    echo "  $r"
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    if python3 "tests/$r.py"; then
        :
    else
        rc=$?
        FAILED+=("$r")
    fi
done

echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "  SUMMARY"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
if [ ${#FAILED[@]} -eq 0 ]; then
    echo "  ✓ All runners passed."
    exit 0
else
    echo "  ✗ Failed runners:"
    for r in "${FAILED[@]}"; do
        echo "    - $r"
    done
    exit 1
fi
