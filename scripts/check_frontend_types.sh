#!/usr/bin/env bash
# Pre-commit / pre-build sanity check for the frontend.
# Catches the same kinds of bugs that the production build catches
# (TS type errors, broken relative imports) but faster, since it
# doesn't need to build the production bundle.
#
# What it does:
#   1. Verifies every relative `from "../..."` in frontend/app resolves
#      to a real file on disk
#   2. Runs `tsc --noEmit` against the frontend to surface type errors
#
# Usage:
#   bash scripts/check_frontend_types.sh
#
# Exit code 0 = clean, non-zero = problems found.
# Add to git pre-commit hook or CI to catch these before pushing.

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
FRONTEND_DIR="$PROJECT_DIR/frontend"

cd "$PROJECT_DIR"

if ! command -v node &>/dev/null; then
  echo "✗ node not found (needed for the relative-import check)"
  exit 1
fi

echo "→ 1/2 Checking relative imports in frontend/app/ ..."
IMPORT_ERRORS=0
while IFS= read -r line; do
  IMPORT_ERRORS=$((IMPORT_ERRORS + 1))
  echo "   $line"
done < <(node -e "
const path = require('path');
const fs = require('fs');

function check(file) {
  const content = fs.readFileSync(file, 'utf8');
  const lines = content.split('\n');
  for (let i = 0; i < lines.length; i++) {
    const m = lines[i].match(/from ['\"](\.\.?\/)+(.+?)['\"]/);
    if (!m) continue;
    const rel = m[0].match(/['\"](.+?)['\"]/)[1];
    const dir = path.dirname(file);
    const resolved = path.resolve(dir, rel);
    const exists =
      fs.existsSync(resolved) ||
      fs.existsSync(resolved + '.ts') ||
      fs.existsSync(resolved + '.tsx');
    if (!exists) {
      console.log(file + ':' + (i+1) + '  →  ' + rel + '  (resolves to ' + resolved + ', missing)');
    }
  }
}

function walk(dir) {
  for (const f of fs.readdirSync(dir)) {
    const full = path.join(dir, f);
    if (fs.statSync(full).isDirectory()) walk(full);
    else if (f.endsWith('.tsx') || f.endsWith('.ts')) check(full);
  }
}

walk('frontend/app');
")

if [ "$IMPORT_ERRORS" -eq 0 ]; then
  echo "   ✓ All relative imports resolve"
else
  echo "   ✗ $IMPORT_ERRORS broken import(s)"
fi

echo ""
echo "→ 2/2 Running tsc --noEmit on frontend ..."
TS_ERRORS=0
if [ -d "$FRONTEND_DIR/node_modules/typescript" ] || command -v npx &>/dev/null; then
  pushd "$FRONTEND_DIR" >/dev/null
  if ! npx --no-install tsc --noEmit 2>&1 | tee /tmp/tsc_out.txt; then
    TS_ERRORS=1
  fi
  popd >/dev/null
  if grep -qE "Found [0-9]+ error" /tmp/tsc_out.txt 2>/dev/null; then
    TS_ERRORS=1
  fi
else
  echo "   (skipped — no node_modules and no npx)"
fi

echo ""
if [ "$IMPORT_ERRORS" -eq 0 ] && [ "$TS_ERRORS" -eq 0 ]; then
  echo "==============================================="
  echo "✓ Frontend types clean"
  echo "==============================================="
  exit 0
else
  echo "==============================================="
  echo "✗ Frontend has problems (imports: $IMPORT_ERRORS, types: $TS_ERRORS)"
  echo "==============================================="
  exit 1
fi
