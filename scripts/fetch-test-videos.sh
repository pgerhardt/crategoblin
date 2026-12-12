#!/usr/bin/env bash
# Assemble the benchmark videos from the `test-videos` branch into data/videos/.
set -euo pipefail
root="$(git rev-parse --show-toplevel)"
out="$root/data/videos"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
url="$(git -C "$root" remote get-url origin)"
git clone --quiet --depth 1 --branch test-videos "$url" "$tmp/tv"
mkdir -p "$out"
for sum in "$tmp"/tv/videos/*/*.sha256; do
  dir="$(dirname "$sum")"
  file="$(basename "$sum" .sha256)"
  want="$(cat "$sum")"
  if [ -f "$out/$file" ] && [ "$(sha256sum "$out/$file" | cut -d' ' -f1)" = "$want" ]; then
    echo "ok (already present): $file"
    continue
  fi
  if ! compgen -G "$dir/$file.part*" > /dev/null; then
    # local-only (4K clips are too big to keep in git): only the checksum is on the branch
    echo "local-only, not in git: $file (copy it into $out from the box)" >&2
    continue
  fi
  cat "$dir/$file".part* > "$out/$file"
  got="$(sha256sum "$out/$file" | cut -d' ' -f1)"
  if [ "$got" != "$want" ]; then
    echo "checksum mismatch: $file" >&2
    exit 1
  fi
  echo "ok: $file"
done
