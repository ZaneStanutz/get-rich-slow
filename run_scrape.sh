#!/usr/bin/env bash
# Runs the full scrape from cron (or by hand).
#
# Cron starts with a bare environment: no ~/.zshrc, and uv usually isn't on its PATH.
# This script sets both up, then runs main.py from the repo folder.
#
# Gmail settings are loaded from a .env file in the repo if there is one,
# otherwise from the export lines in ~/.zshrc or ~/.bashrc.
#
# Usage:
#   ./run_scrape.sh           run the scrape
#   ./run_scrape.sh --check   only check that uv and the email settings are found

set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOCK_FILE="${TMPDIR:-/tmp}/get-rich-slow.lock"
EMAIL_VARS='GMAIL_ADDRESS|GMAIL_APP_PASSWORD|NOTIFY_EMAIL'

cd "$REPO_DIR"
export PATH="$HOME/.local/bin:$HOME/.cargo/bin:/usr/local/bin:$PATH"

if [[ -f .env ]]; then
  set -a
  source .env
  set +a
else
  for rc_file in "$HOME/.zshrc" "$HOME/.bashrc"; do
    if [[ -f "$rc_file" ]]; then
      source <(grep -E "^[[:space:]]*export[[:space:]]+($EMAIL_VARS)=" "$rc_file" || true)
    fi
  done
fi

if [[ "${1:-}" == "--check" ]]; then
  echo "uv: $(command -v uv || echo 'NOT FOUND')"
  echo "GMAIL_ADDRESS set: $([[ -n "${GMAIL_ADDRESS:-}" ]] && echo yes || echo no)"
  echo "GMAIL_APP_PASSWORD set: $([[ -n "${GMAIL_APP_PASSWORD:-}" ]] && echo yes || echo no)"
  exit 0
fi

echo "=== Scrape started $(date) ==="
# -n: skip this run if the previous scrape is still going
flock -n "$LOCK_FILE" uv run python main.py || echo "Scrape skipped or failed (exit $?), see getrich.log"
echo "=== Scrape finished $(date) ==="
