#!/usr/bin/env bash
# Install or update your everyday copy of the trip planner from this repository.
#
#   scripts/deploy-local.sh           # from main: pull, test, install, restart
#   scripts/deploy-local.sh --here    # install the checkout as it is (any branch, no pull)
#
# It installs the CLIs as a uv tool (a copy, so editing the repo doesn't change it),
# copies the skill to Claude Code, and on macOS keeps `trip-planner web` running with
# launchd. Your config and data are never touched.
set -euo pipefail

# The whole script is one block that ends in `exit`: bash reads all of it before running
# anything, so `git pull` can rewrite this file without confusing the run in progress.
{

LABEL="local.trip-planner.web"
PORT="${TRIP_PLANNER_PORT:-8765}"
SKILL_NAME="travel-planner-pro"
SKILLS_DIR="${CLAUDE_SKILLS_DIR:-$HOME/.claude/skills}"

here=0
run_tests=1
for arg in "$@"; do
  case "$arg" in
    --here) here=1 ;;
    --skip-tests) run_tests=0 ;;
    -h | --help)
      sed -n '2,9p' "$0" | sed 's/^# \{0,1\}//'
      echo "Options: --here, --skip-tests. Port: TRIP_PLANNER_PORT (default 8765)."
      exit 0
      ;;
    *)
      echo "error: unknown option $arg (see --help)" >&2
      exit 2
      ;;
  esac
done

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo"
step() { printf '\n\033[1m==> %s\033[0m\n' "$1"; }

command -v uv >/dev/null || { echo "error: uv is required (https://docs.astral.sh/uv/)" >&2; exit 1; }

if [[ $here -eq 0 ]]; then
  step "Updating main"
  branch="$(git rev-parse --abbrev-ref HEAD)"
  if [[ "$branch" != "main" ]]; then
    echo "error: on branch '$branch'. Switch to main, or use --here to install this checkout." >&2
    exit 1
  fi
  if [[ -n "$(git status --porcelain)" ]]; then
    echo "error: uncommitted changes. Commit or stash them, or use --here." >&2
    exit 1
  fi
  before="$(git rev-parse HEAD)"
  git pull --ff-only
  if [[ "$(git rev-parse HEAD)" != "$before" ]]; then
    # Finish with the version of this script that was just pulled.
    args=(--here)
    [[ $run_tests -eq 0 ]] && args+=(--skip-tests)
    exec "$repo/scripts/deploy-local.sh" "${args[@]}"
  fi
fi
version="$(git rev-parse --short HEAD)"
if [[ -n "$(git status --porcelain)" ]]; then
  version+="+changes"
fi

if [[ $run_tests -eq 1 ]]; then
  step "Checking ($version)"
  uv sync --quiet
  uv run ruff check --quiet .
  uv run pytest -q -p no:cacheprovider | tail -1
fi

step "Installing the CLIs"
uv tool install --quiet --reinstall --python 3.12 .
bin_dir="$(uv tool dir --bin)"
echo "trip-planner, trip-calendar and trip-offers are in $bin_dir"

step "Updating the skill for Claude Code"
skill_src="$repo/skills/$SKILL_NAME"
skill_dest="$SKILLS_DIR/$SKILL_NAME"
mkdir -p "$skill_dest"
if diff -rq "$skill_src" "$skill_dest" >/dev/null 2>&1; then
  echo "$skill_dest is up to date"
  skill_changed=0
else
  rsync -a --delete "$skill_src/" "$skill_dest/"
  echo "Copied to $skill_dest"
  skill_changed=1
fi
mkdir -p dist
zip_path="$repo/dist/$SKILL_NAME.zip"
if [[ $skill_changed -eq 1 || ! -f "$zip_path" ]]; then
  rm -f "$zip_path"
  (cd "$repo/skills" && zip -qr -X "$zip_path" "$SKILL_NAME")
fi

if [[ "$(uname)" == "Darwin" ]]; then
  step "Restarting the web app"
  plist="$HOME/Library/LaunchAgents/$LABEL.plist"
  logs="$HOME/Library/Logs/trip-planner"
  mkdir -p "$logs" "$(dirname "$plist")"
  wanted="$(cat <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>$bin_dir/trip-planner</string>
    <string>web</string>
    <string>--no-browser</string>
    <string>--port</string>
    <string>$PORT</string>
  </array>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <true/>
  <key>ThrottleInterval</key>
  <integer>10</integer>
  <key>ProcessType</key>
  <string>Background</string>
  <key>StandardOutPath</key>
  <string>$logs/web.log</string>
  <key>StandardErrorPath</key>
  <string>$logs/web.log</string>
</dict>
</plist>
PLIST
)"
  domain="gui/$(id -u)"
  if [[ -f "$plist" && "$(cat "$plist")" == "$wanted" ]] && launchctl print "$domain/$LABEL" >/dev/null 2>&1; then
    launchctl kickstart -k "$domain/$LABEL"
  else
    launchctl bootout "$domain/$LABEL" 2>/dev/null || true
    printf '%s\n' "$wanted" >"$plist"
    launchctl bootstrap "$domain" "$plist"
  fi
  url="http://127.0.0.1:$PORT"
  for _ in $(seq 1 30); do
    if curl -fs -o /dev/null "$url/calendar"; then
      echo "Running at $url (starts at login; logs in $logs/web.log)"
      break
    fi
    sleep 0.5
  done
  curl -fs -o /dev/null "$url/calendar" || { echo "error: the app didn't answer; see $logs/web.log" >&2; exit 1; }
else
  step "Web app"
  echo "Automatic start is set up on macOS only. Run: $bin_dir/trip-planner web"
fi

step "Done ($version)"
if [[ $skill_changed -eq 1 ]]; then
  echo "The skill changed. If you also use it on claude.ai, upload $zip_path in"
  echo "Settings > Skills > $SKILL_NAME > ... (or remove the old one and add this file)."
fi

exit 0
}
