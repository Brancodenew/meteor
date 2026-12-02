#!/bin/bash
# Rebuild the site from ~/meteor and push it to GitHub if anything changed.
set -euo pipefail
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
cd "$(dirname "$0")"
echo "== $(date '+%Y-%m-%d %H:%M:%S')"
# Skip while SatDump is still writing a pass.
if pgrep -xq satdump || pgrep -fq 'satdump-ui|SatDump'; then echo "SatDump running, skipping"; exit 0; fi
/usr/bin/python3 build.py
git add -A
if git diff --cached --quiet; then echo "no changes"; exit 0; fi
git commit -q -m "Update passes $(date '+%Y-%m-%d %H:%M')"
git push -q origin HEAD
echo "pushed"
