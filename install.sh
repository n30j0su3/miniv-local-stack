#!/usr/bin/env bash
# MiniV Local Stack — one-command installer (Linux / macOS).
#
#   curl -fsSL https://raw.githubusercontent.com/n30j0su3/miniv-local-stack/main/install.sh | bash
#   curl -fsSL https://raw.githubusercontent.com/n30j0su3/miniv-local-stack/main/install.sh | bash -s -- --models-dir ~/models --lanes --wiki-llm
#
# When run from a clone of this repository it uses the clone directly; when piped from curl
# it clones the repository into a temporary directory first. Windows: see install.ps1.
set -euo pipefail

here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd -P || true)"
if [[ -n "${here}" && -f "$here/scripts/install-common.sh" ]]; then
  exec bash "$here/scripts/install-common.sh" "$@"
fi

REPO_URL="${MINIV_STACK_REPO_URL:-https://github.com/n30j0su3/miniv-local-stack.git}"
tmp="$(mktemp -d "${TMPDIR:-/tmp}/miniv-stack.XXXXXX")"
trap 'rm -rf "$tmp"' EXIT
echo "==> Cloning $REPO_URL"
git clone --depth 1 "$REPO_URL" "$tmp/repo" >/dev/null
exec bash "$tmp/repo/scripts/install-common.sh" "$@"
