#!/usr/bin/env bash
# Verify that a release tag (vX.Y.Z) matches the version in backend/pyproject.toml.
# Usage: check_version.sh <tag> [pyproject-path]
set -euo pipefail

tag="${1:-}"
pyproject="${2:-backend/pyproject.toml}"

if [[ -z "$tag" ]]; then
  echo "usage: $0 <tag> [pyproject-path]" >&2
  exit 2
fi
if [[ ! -f "$pyproject" ]]; then
  echo "error: $pyproject not found" >&2
  exit 2
fi

tag_version="${tag#refs/tags/}"
tag_version="${tag_version#v}"

# First top-level `version = "..."` line (the [project] table comes first).
file_version="$(sed -nE 's/^version[[:space:]]*=[[:space:]]*"([^"]+)".*/\1/p' "$pyproject" | head -n1)"

if [[ -z "$file_version" ]]; then
  echo "error: could not read version from $pyproject" >&2
  exit 2
fi

if [[ "$tag_version" != "$file_version" ]]; then
  echo "error: tag version ($tag_version) does not match $pyproject version ($file_version)" >&2
  exit 1
fi
echo "ok: tag $tag matches $pyproject version $file_version"
