#!/usr/bin/env bash
# Copy the files the Space needs into a local clone of your Hugging Face Space repo, then commit + push.
#   git clone https://huggingface.co/spaces/<user>/<space> ../fieldscout-space
#   deploy/push_space.sh ../fieldscout-space
set -euo pipefail
DEST="${1:?usage: deploy/push_space.sh <path-to-space-clone>}"
SRC="$(cd "$(dirname "$0")/.." && pwd)"
[ -d "$DEST/.git" ] || { echo "$DEST is not a git clone of your Space"; exit 1; }

rsync -a --delete --exclude '__pycache__' --exclude '*.pyc' "$SRC/backend/" "$DEST/backend/"
rsync -a --delete --exclude '__pycache__' "$SRC/extension/" "$DEST/extension/"
mkdir -p "$DEST/eval"
rsync -a --delete "$SRC/eval/fixtures/" "$DEST/eval/fixtures/"
cp "$SRC/Dockerfile" "$SRC/.dockerignore" "$SRC/requirements.txt" "$DEST/"
cp "$SRC/deploy/hf-space/README.md" "$DEST/README.md"

cd "$DEST"
git add -A
if git diff --cached --quiet; then echo "No changes to deploy."; exit 0; fi
git commit -m "Deploy FieldScout backend from $(cd "$SRC" && git rev-parse --short HEAD 2>/dev/null || echo local)"
git push
echo "Pushed. The Space rebuilds automatically; watch its Logs tab."
