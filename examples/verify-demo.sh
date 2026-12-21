#!/usr/bin/env bash
# Run the demo and compare its output with examples/demo-expected-output.txt.
#
#   examples/verify-demo.sh            prints PASS, or the differences and FAIL
#   examples/verify-demo.sh --update   rewrite the expected output from this run
#
# Commit hashes, intent hashes, timestamps and the demo folder differ on every run,
# so both sides are normalized before comparing. Your global git config is
# ignored for the run (GIT_CONFIG_GLOBAL), so settings like core.hooksPath or
# push.negotiate can't change the output.

set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
EXPECTED="$HERE/demo-expected-output.txt"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/tether-verify.XXXXXX")"
DEMO_DIR="$WORK/demo"
ACTUAL="$WORK/output.txt"
: > "$WORK/empty-gitconfig"

NO_COLOR=1 GIT_CONFIG_GLOBAL="$WORK/empty-gitconfig" \
  "$HERE/demo.sh" --dir "$DEMO_DIR" > "$ACTUAL" 2>&1

normalize() {  # normalize FILE DEMO_DIR
  python3 - "$1" "$2" <<'PY'
import re, sys
text = open(sys.argv[1]).read()
text = text.replace(sys.argv[2], "<DIR>")
text = re.sub(r"sha256:[0-9a-f]{64}", "sha256:<hash>", text)
text = re.sub(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d", "<time>", text)
text = re.sub(r"\b[0-9a-f]{7,8}\b", "<sha>", text)
sys.stdout.write(text)
PY
}

if [ "${1:-}" = "--update" ]; then
  normalize "$ACTUAL" "$DEMO_DIR" > "$EXPECTED"
  echo "updated $EXPECTED"
  rm -rf "$WORK"
  exit 0
fi

if diff -u <(normalize "$EXPECTED" "<DIR>") <(normalize "$ACTUAL" "$DEMO_DIR"); then
  echo "PASS: the demo matches $(basename "$EXPECTED")"
  rm -rf "$WORK"
  exit 0
fi
echo "FAIL: the demo output differs (- expected, + this run). Demo kept in $DEMO_DIR"
exit 1
