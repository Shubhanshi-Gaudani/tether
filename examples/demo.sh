#!/usr/bin/env bash
# Walk through every tether feature on the example webhook-service repo.
#
#   examples/demo.sh                 run it all, non-interactively
#   examples/demo.sh --interactive   you approve intents yourself with `tether intent review`
#   examples/demo.sh --pause         stop after each step until you press Enter
#   examples/demo.sh --dir PATH      build the demo in PATH (default: a new temp folder)
#
# It never touches your own repos. Everything happens in a throwaway folder with a
# local "remote" (a bare git repo) and a teammate's clone, so you can push freely.
# Needs `tether` on your PATH (activate tether's venv first) and git 2.28+.

set -uo pipefail

INTERACTIVE=0
PAUSE=0
DIR=""
while [ $# -gt 0 ]; do
  case "$1" in
    --interactive) INTERACTIVE=1 ;;
    --pause) PAUSE=1 ;;
    --dir) DIR="$2"; shift ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done

if ! command -v tether >/dev/null 2>&1; then
  echo "tether isn't on your PATH. Activate its venv first:" >&2
  echo "  source ~/Documents/repos/tether/.venv/bin/activate" >&2
  exit 2
fi

HERE="$(cd "$(dirname "$0")" && pwd)"
DIR="${DIR:-$(mktemp -d "${TMPDIR:-/tmp}/tether-demo.XXXXXX")}"
mkdir -p "$DIR"
REPO="$DIR/webhook-service"
REMOTE="$DIR/remote.git"
TEAMMATE="$DIR/teammate"

# Use a fixed identity so the demo doesn't depend on your git config.
export GIT_AUTHOR_NAME="Alex Dev" GIT_AUTHOR_EMAIL="alex@example.com"
export GIT_COMMITTER_NAME="Alex Dev" GIT_COMMITTER_EMAIL="alex@example.com"
export EDITOR="${EDITOR:-vi}"

if [ -t 1 ] && [ -z "${NO_COLOR:-}" ]; then
  BOLD=$'\033[1m' CMD=$'\033[36m' WARN=$'\033[33m' YOU=$'\033[35m' OFF=$'\033[0m'
else
  BOLD="" CMD="" WARN="" YOU="" OFF=""
fi

STEP=0
section() { printf '\n%s==== %s ====%s\n' "$BOLD" "$1" "$OFF"; }
step() {
  STEP=$((STEP + 1))
  printf '\n%s--- %d. %s%s\n' "$BOLD" "$STEP" "$1" "$OFF"
  [ -n "${2:-}" ] && printf '%s\n' "$2"
  return 0
}
# run CMD...: one argument is a shell snippet (pipes, &&, env vars); several
# arguments are run as-is, so quoted values stay intact.
run() {
  local status
  if [ $# -eq 1 ]; then
    printf '%s$ %s%s\n' "$CMD" "$1" "$OFF"
    bash -c "$1"
  else
    printf '%s$' "$CMD"; printf ' %q' "$@"; printf '%s\n' "$OFF"
    "$@"
  fi
  status=$?
  [ $status -ne 0 ] && printf '%s[exit %d]%s\n' "$WARN" "$status" "$OFF"
  if [ $PAUSE -eq 1 ]; then read -r -p "(Enter to continue) " _ </dev/tty; fi
  return 0
}
quiet() { "$@" >/dev/null 2>&1; }
replace() {  # replace FILE OLD NEW (portable; no sed -i)
  python3 - "$1" "$2" "$3" <<'PY'
import sys
path, old, new = sys.argv[1:]
text = open(path).read()
if old not in text:
    sys.exit(f"replace: {old!r} not found in {path}")
open(path, "w").write(text.replace(old, new, 1))
PY
}
approve() {  # approve ID: you do it in --interactive mode, otherwise the script does
  if [ $INTERACTIVE -eq 1 ] && [ -t 0 ]; then
    printf '%sYour turn: review %s. Press a to approve.%s\n' "$YOU" "$1" "$OFF"
    tether intent review "$1"
  else
    run tether intent approve "$1" --non-interactive
  fi
}

cd "$DIR" || exit 1
echo "Building the demo in $DIR"

# ---------------------------------------------------------------------------
section "Part 1: set up a repo with tether"

step "Create the example repo and a local remote" \
     "A bare repo stands in for GitHub, so pushes work offline."
cp -R "$HERE/webhook-service" "$REPO"
cd "$REPO" || exit 1
quiet git init -q -b main
quiet git config user.name "Alex Dev"   # tether records approvals and overrides by this name
quiet git config user.email "alex@example.com"
quiet git add .
quiet git commit -q -m "Initial webhook service"
quiet git init -q --bare -b main "$REMOTE"
quiet git remote add origin "$REMOTE"
quiet git push -q origin main
run "git log --oneline"

step "Install tether" "Creates .tether/ and installs three git hooks."
run tether init
run "ls .tether"
run "git add .tether && git commit -q -m 'Add tether' && git push -q origin main && echo pushed"
echo "(Commits that only change .tether/ need no intent, so this push passes.)"

# ---------------------------------------------------------------------------
section "Part 2: intents"

step "A vague intent can't be approved" \
     "No scope and no acceptance checks, so there's nothing to check the code against."
run tether intent draft --id int_vague --goal "Improve webhooks"
run tether intent approve int_vague --non-interactive

step "Review shows weak spots" \
     "Without a terminal, review only shows the intent; an agent sees this too."
cat > /tmp/tether-demo-intent.yaml <<'EOF'
id: int_retry
goal: Add retry with backoff to the webhook sender
scope: [src/]
acceptance: [works correctly]
EOF
run "tether intent draft -f /tmp/tether-demo-intent.yaml"
run "tether intent review int_retry < /dev/null"   # read-only view, even in a terminal

step "Fix the weak spots by redrafting" "Drafts can be redrafted until they're approved."
cat > /tmp/tether-demo-intent.yaml <<'EOF'
id: int_retry
goal: Add retry with backoff to the webhook sender
scope:
  - src/webhooks/sender.py
  - tests/test_sender.py
non_goals:
  - No new dependencies
  - No changes to billing
constraints:
  - At most 3 attempts
acceptance:
  - Retries only on 5xx responses
  - Gives up after 3 attempts
EOF
run "tether intent draft -f /tmp/tether-demo-intent.yaml"
run "tether intent review int_retry < /dev/null"   # read-only view, even in a terminal

step "Approve it" \
     "In a terminal you'd run 'tether intent review int_retry' and press a. The demo uses --non-interactive, which the intent records."
approve int_retry
run tether intent list

# ---------------------------------------------------------------------------
section "Part 3: scope drift"

step "An in-scope commit" "The commit-msg hook adds an Intent-Id trailer; post-commit checks drift."
replace src/webhooks/sender.py "def send(url: str, payload: dict) -> int:
    response = requests.post(url, json=payload, timeout=5)" "def send(url: str, payload: dict, attempts: int = 3) -> int:
    for _ in range(attempts):
        response = requests.post(url, json=payload, timeout=5)
        if response.status_code < 500:
            break"
run "git add -A && git commit -q -m 'Retry webhook sends on 5xx'"
run "git log -1 --format=%B"
run tether check HEAD

step "A commit that wanders out of scope" "Billing isn't in the intent's scope."
replace src/webhooks/sender.py "    log(\"webhook sent\"" "    log(\"webhook delivered\""
replace src/billing/charge.py "Legacy billing code." "Legacy billing code (touched by the agent)."
run "git add -A && git commit -q -m 'Tweak log text'"
run tether status

step "Resolve a finding once it's handled"
FINDING=$(tether status | sed -n 's/^  #\([0-9]*\).*out_of_scope.*/\1/p' | head -1)
run tether resolve "$FINDING"
run tether status
quiet git reset -q --hard HEAD~1   # drop the drifting commit for the rest of the demo

# ---------------------------------------------------------------------------
section "Part 4: dependencies"

step "A version bump isn't a new dependency" \
     "This intent's scope is requirements.txt, so only the dependency check matters."
cat > /tmp/tether-demo-intent.yaml <<'EOF'
id: int_deps
goal: Keep the requests library on a patched release
scope: [requirements.txt]
non_goals: [No new dependencies]
acceptance: [requests is pinned to 2.32.3]
EOF
quiet tether intent draft -f /tmp/tether-demo-intent.yaml
approve int_deps
run "printf 'requests==2.32.3\n' > requirements.txt && git add -A && git commit -q -m 'Bump requests' && tether check HEAD"

step "A new dependency is flagged"
run "printf 'requests==2.32.3\nhttpx==0.27.0\n' > requirements.txt && git add -A && git commit -q -m 'Add httpx' && tether check HEAD"

# ---------------------------------------------------------------------------
section "Part 5: the push gate and overrides"

step "The push is blocked" "httpx was never asked for."
run git push origin main

step "Override it, with a reason" \
     "The override is saved locally and as a git note, which is pushed to the remote."
run "TETHER_OVERRIDE='httpx needed for the async client, agreed with Sam' git push -q origin main"
run tether overrides

# ---------------------------------------------------------------------------
section "Part 6: tamper detection"

step "Edit a locked intent behind tether's back"
cp .tether/intents/int_retry.yaml /tmp/tether-demo-backup.yaml
replace .tether/intents/int_retry.yaml "- src/webhooks/sender.py" "- src/"
run tether intent list
run tether intent show int_retry
cp /tmp/tether-demo-backup.yaml .tether/intents/int_retry.yaml
echo "(Restored the original file.)"

# ---------------------------------------------------------------------------
section "Part 7: patterns and the ratchet"

step "Register approved and banned patterns"
cat > .tether/patterns.yaml <<'EOF'
patterns:
  - id: no-print
    status: banned
    regex: '^\s*print\('
    paths: ["src/**/*.py"]
    instead: "Use log() from src/log.py"
    example: src/log.py
    reason: "print() output is lost in production"
  - id: no-bare-except
    status: banned
    regex: '^\s*except\s*:'
    paths: ["src/**/*.py"]
    instead: "Catch a specific exception, e.g. except ValueError:"
    reason: "Bare except swallows real errors"
  - id: structured-logging
    status: approved
    example: src/log.py
    reason: "One JSON line per event"
EOF
run "cat .tether/patterns.yaml | head -8"

step "Baseline the ratchet" "Today's counts become the limits. They can only go down."
run "git add -A && tether ratchet --update"
run tether patterns list
run tether patterns scan

step "Generate the agent guide"
run tether context
run "cat .tether/AGENTS.md"
run "git add -A && git commit -q -m 'Add pattern registry' && git push -q origin main && echo pushed"

step "A commit that adds a banned pattern"
cat > /tmp/tether-demo-intent.yaml <<'EOF'
id: int_debug
goal: Log the payload size when a webhook is sent
scope: [src/webhooks/sender.py]
non_goals: [No new dependencies]
acceptance: [The send log line includes payload_bytes]
EOF
quiet tether intent draft -f /tmp/tether-demo-intent.yaml
approve int_debug
replace src/webhooks/sender.py "    log(\"webhook sent\"" "    print(\"payload size\", len(str(payload)))
    log(\"webhook sent\""
run "git add -A && git commit -q -m 'Debug payload size'"
run git push origin main

step "Fix the commit itself" \
     "tether checks every commit you push, so amend the commit rather than adding a fix on top."
replace src/webhooks/sender.py "    print(\"payload size\", len(str(payload)))
    log(\"webhook sent\", url=url" "    log(\"webhook sent\", payload_bytes=len(str(payload)), url=url"
run "git add -A && git commit -q --amend --no-edit && tether check HEAD && git push -q origin main && echo pushed"

step "Moving legacy code isn't a violation" "Removed lines cancel added ones in the same commit."
cat > /tmp/tether-demo-intent.yaml <<'EOF'
id: int_move
goal: Rename the billing module to payments
scope: [src/billing/]
non_goals: [No behavior changes]
acceptance: [charge() lives in src/billing/payments.py]
EOF
quiet tether intent draft -f /tmp/tether-demo-intent.yaml
approve int_move
run "git mv src/billing/charge.py src/billing/payments.py && git commit -q -m 'Rename charge to payments' && tether check HEAD"

step "Cleaning up lowers the limits"
replace src/billing/payments.py "    except:
        print(\"charge failed\")" "    except ValueError:
        log(\"charge failed\", customer_id=customer_id)"
replace src/billing/payments.py '"""Legacy billing code. Written before the team had a logger."""' '"""Billing code."""

from src.log import log'
run "git add -A && tether ratchet --update"
run "git add -A && git commit -q -m 'Use log() and a specific exception in billing' && git push -q origin main && echo pushed"

step "Raising a limit is blocked" "The push gate reads the limits from the remote, not from your commit."
python3 - <<'PY'
import json
p = ".tether/ratchet.json"; d = json.load(open(p)); d["counts"]["no-print"] = 10
open(p, "w").write(json.dumps(d, indent=2) + "\n")
PY
run "git add -A && git commit -q -m 'Loosen the ratchet' && git push origin main"
quiet git reset -q --hard HEAD~1

step "Unbanning a pattern is blocked too"
replace .tether/patterns.yaml "  - id: no-print
    status: banned" "  - id: no-print
    status: approved"
run "git add -A && git commit -q -m 'Allow print' && git push origin main"
quiet git reset -q --hard HEAD~1

# ---------------------------------------------------------------------------
section "Part 8: branches and merges"

step "Work on a feature branch" "Active intents are per branch, so set one on the new branch."
cat > /tmp/tether-demo-intent.yaml <<'EOF'
id: int_timeout
goal: Make the webhook timeout configurable
scope: [src/webhooks/sender.py]
non_goals: [No new dependencies]
acceptance: [send() takes a timeout argument that defaults to 5 seconds]
EOF
quiet tether intent draft -f /tmp/tether-demo-intent.yaml
quiet git checkout -q -b configurable-timeout
approve int_timeout
replace src/webhooks/sender.py "attempts: int = 3) -> int:" "attempts: int = 3, timeout: float = 5) -> int:"
replace src/webhooks/sender.py "json=payload, timeout=5)" "json=payload, timeout=timeout)"
run "git add -A && git commit -q -m 'Configurable timeout' && tether check HEAD"

step "Merge it" "Merge commits are exempt: the commits being merged were already checked."
quiet git checkout -q main
run "git merge -q --no-ff --no-edit configurable-timeout && tether check HEAD && git push -q origin main && echo pushed"

# ---------------------------------------------------------------------------
section "Part 9: a teammate"

step "A teammate clones the repo" "Hooks aren't cloned, so they run tether init once."
quiet git clone -q "$REMOTE" "$TEAMMATE"
cd "$TEAMMATE" || exit 1
# From here on, commits come from the teammate's own git identity.
unset GIT_AUTHOR_NAME GIT_AUTHOR_EMAIL GIT_COMMITTER_NAME GIT_COMMITTER_EMAIL
quiet git config user.name "Sam Lee"
quiet git config user.email "sam@example.com"
run tether init
run tether overrides
run tether overrides --fetch

step "The teammate's push is blocked, and they override it" \
     "An empty commit has no intent. Both people's notes end up merged on the remote."
run "git commit -q --allow-empty -m 'Release prep' && git push origin main"
run "TETHER_OVERRIDE='release prep, no code change' git push -q origin main"
cd "$REPO" || exit 1
run tether overrides --fetch

# ---------------------------------------------------------------------------
section "Part 10: Claude Code"

step "Install the skill"
run tether skill install
run "sed -n '1,7p' .claude/skills/tether-intent/SKILL.md"
echo "(In Claude Code, run: /tether-intent add a max payload size to the webhook sender)"

# ---------------------------------------------------------------------------
section "Done"
echo "The demo repo is in $REPO"
echo "Its remote is $REMOTE and the teammate's clone is $TEAMMATE."
echo "Delete $DIR when you're finished."
