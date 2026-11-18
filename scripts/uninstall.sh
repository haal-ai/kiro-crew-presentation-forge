#!/usr/bin/env bash
set -euo pipefail
APP="$HOME/.kiro/crew/apps/presentation-forge"
VENV="$APP/data/vendor/presentation-forge/.venv"

# Remove the flat-namespace skill symlink (only if it points at this app)
LINK="$HOME/.kiro/crew/skills/presentation-forge"
if [ -L "$LINK" ]; then
  rm -f "$LINK"
fi

# Remove the regenerable virtualenv (deps + Chromium are always rebuilt on install)
rm -rf "$VENV"

echo "presentation-forge uninstall complete. Removed skill symlink and .venv."
