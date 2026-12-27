#!/usr/bin/env bash
# Explicit owner-approved release of the separate Unreal installer. Never Latest.
set -euo pipefail
: "${REPO:?missing repository}"
: "${SHA:?missing source revision}"
: "${VERSION:?missing version}"
: "${APPROVAL:?missing release approval}"
: "${DIST:?missing qualified artifact directory}"
case "$APPROVAL" in
  approve-one-repotopo-unreal-release) ;;
  *) printf '%s\n' 'Explicit Unreal release approval required' >&2; exit 1 ;;
esac
exec python3 "$(dirname "$0")/verify-unreal-package.py" --dist "$DIST" --source-sha "$SHA" \
  --version "$VERSION" --repo "$REPO" --approval "$APPROVAL" --publish
