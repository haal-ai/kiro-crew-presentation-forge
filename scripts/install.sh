#!/usr/bin/env bash
set -euo pipefail
APP="$HOME/.kiro/crew/apps/presentation-forge"
VENV="$APP/data/vendor/presentation-forge/.venv"

# 1. The app-facing skill is linked into the flat skills namespace by the KiroCrew
#    app bridge at enable time (~/.kiro/crew/skills/presentation-forge-toolkit).
#    Do NOT create that link here: the skill dir must not share the app's name, or
#    the bridge's namespaced dir (~/.kiro/crew/skills/<app>/) collides with the flat
#    link (~/.kiro/crew/skills/<app>) and the link fails. Nothing to do in this step.

# 2. Build the dedicated virtualenv
python3 -m venv "$VENV"
"$VENV/bin/pip" install --upgrade pip
"$VENV/bin/pip" install \
  "python-pptx>=1.0.0" "Pillow>=10.0.0" "lxml>=5.1.0" \
  "playwright>=1.44.0" "edge-tts>=6.1.0" "markdown>=3.5"

# 2b. YouTube research (youtube_research.py) + re-voice rendering (retime_narration.py).
#     Small packages. Whisper (~2 GB, retime 'plan' only) is installed on first use by
#     the agent, not here — see the toolkit skill §2b.
#     Podcast research (podcast_research.py) needs NO extra package: it reuses yt-dlp
#     (above) for audio and the Python standard library (urllib, xml.etree) for RSS /
#     transcript parsing; Whisper is only needed for an episode with no text transcript.
"$VENV/bin/pip" install \
  "yt-dlp>=2026.8.19" "youtube-transcript-api>=1.2.4" "truststore>=0.10.4" "numpy>=1.26"

# 3. Install the Chromium that Playwright drives (HTML screenshot + PPTX visuals + video frames)
"$VENV/bin/playwright" install chromium

# 4. State dir for the UI/status
mkdir -p "$HOME/.kiro/crew/workspace/presentation-forge"
[ -f "$HOME/.kiro/crew/workspace/presentation-forge/state.json" ] || \
  echo '{}' > "$HOME/.kiro/crew/workspace/presentation-forge/state.json"

# 5. ffmpeg is NOT installed here (system-level, may need sudo/brew) — checked at video time
echo "presentation-forge install complete. For MP4 export, install ffmpeg (brew install ffmpeg)."
