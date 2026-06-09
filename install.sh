#!/bin/bash
# One-shot installer for macOS. Requires Homebrew (https://brew.sh).
set -e
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if ! command -v brew >/dev/null 2>&1; then
  echo "Homebrew is required. Install it from https://brew.sh and re-run."; exit 1
fi

echo "==> Installing command-line tools (yt-dlp, ffmpeg, mpv, bpm-tools) + Python 3.12 with Tk…"
brew install yt-dlp ffmpeg mpv bpm-tools python-tk@3.12

PY="$(command -v python3.12 || echo /opt/homebrew/bin/python3.12)"

echo "==> Installing Python packages…"
"$PY" -m pip install --break-system-packages -r "$DIR/requirements.txt"

echo "==> Building SC Downloader.app…"
bash "$DIR/build_app.sh"

echo
echo "Done! Double-click 'SC Downloader.app' in this folder, or run:"
echo "    $PY \"$DIR/sc_downloader.py\""
