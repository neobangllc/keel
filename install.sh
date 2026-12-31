#!/bin/sh
# Install the keel CLI from a GitHub release.
#
#   curl -fsSL https://raw.githubusercontent.com/neobangllc/keel/main/install.sh | sh
#   curl -fsSL https://raw.githubusercontent.com/neobangllc/keel/main/install.sh | KEEL_VERSION=4.0.0 sh
#
# Environment:
#   KEEL_VERSION         release to install, e.g. 4.0.0 or 4.0.0-rc.1 (default: latest)
#   KEEL_INSTALLER       uv (default when available) or pipx
#   KEEL_VERIFY          auto (default: verify the attestation when `gh` is installed),
#                        required (fail without a verified attestation), or skip
#   KEEL_DOWNLOAD_URL    base URL with the release assets (tests and mirrors)
#
# The wheel is checked against the release's SHA256SUMS and, when possible, against the
# GitHub artifact attestation proving it was built by neobangllc/keel's release workflow.
set -eu

repo=neobangllc/keel
version=${KEEL_VERSION:-latest}
verify=${KEEL_VERIFY:-auto}

die() { echo "error: $*" >&2; exit 1; }
need() { command -v "$1" >/dev/null 2>&1 || die "$1 is required"; }
need curl

sha256() {
  if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1" | cut -d' ' -f1
  elif command -v shasum >/dev/null 2>&1; then shasum -a 256 "$1" | cut -d' ' -f1
  else die "sha256sum or shasum is required to verify the download"; fi
}

if [ "$version" = latest ]; then
  # The /releases/latest redirect points at .../tag/vX.Y.Z (pre-releases are never "latest").
  url=$(curl -fsSLI -o /dev/null -w '%{url_effective}' "https://github.com/$repo/releases/latest") ||
    die "cannot find the latest release of $repo"
  version=${url##*/v}
fi
version=${version#v}
case "$version" in ''|*[!0-9A-Za-z.-]*) die "invalid version: $version" ;; esac

# PEP 440 file name: 4.0.0-rc.1 -> 4.0.0rc1
pep440=$(printf '%s' "$version" | sed -E 's/-alpha\.?/a/; s/-beta\.?/b/; s/-rc\.?/rc/')
wheel="keel_review-$pep440-py3-none-any.whl"
base=${KEEL_DOWNLOAD_URL:-"https://github.com/$repo/releases/download/v$version"}

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT INT TERM

echo "keel $version: downloading $wheel"
curl -fsSL "$base/$wheel" -o "$tmp/$wheel" || die "download failed: $base/$wheel"
curl -fsSL "$base/SHA256SUMS" -o "$tmp/SHA256SUMS" || die "download failed: $base/SHA256SUMS"
expected=$(awk -v f="$wheel" '$2 == f || $2 == "*"f { print $1 }' "$tmp/SHA256SUMS")
[ -n "$expected" ] || die "SHA256SUMS has no entry for $wheel"
actual=$(sha256 "$tmp/$wheel")
[ "$expected" = "$actual" ] || die "checksum mismatch for $wheel (expected $expected, got $actual)"
echo "  sha256 ok"

case "$verify" in
  skip) echo "  attestation not checked (KEEL_VERIFY=skip)" ;;
  auto|required)
    if command -v gh >/dev/null 2>&1 && gh attestation verify "$tmp/$wheel" --repo "$repo" >/dev/null 2>&1; then
      echo "  attestation ok (built by $repo's release workflow)"
    elif [ "$verify" = required ]; then
      die "could not verify the attestation (needs the GitHub CLI: gh attestation verify)"
    else
      echo "  attestation not checked (install the GitHub CLI to verify provenance)"
    fi ;;
  *) die "KEEL_VERIFY must be auto, required or skip" ;;
esac

installer=${KEEL_INSTALLER:-}
if [ -z "$installer" ]; then
  if command -v uv >/dev/null 2>&1; then installer=uv
  elif command -v pipx >/dev/null 2>&1; then installer=pipx
  else die "keel needs uv (https://docs.astral.sh/uv/) or pipx to install"; fi
fi
case "$installer" in
  uv) uv tool install --force "keel-review[ai,openai] @ file://$tmp/$wheel" ;;
  pipx) pipx install --force "${tmp}/${wheel}[ai,openai]" ;;
  *) die "KEEL_INSTALLER must be uv or pipx" ;;
esac

echo
echo "Installed: $(keel --version 2>/dev/null || echo "keel $version (open a new shell if 'keel' is not found)")"
echo "Next, inside a Git repository:  keel init"
