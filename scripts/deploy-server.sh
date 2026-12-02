#!/usr/bin/env bash
# Install or update the web app on an always-on Linux server you reach over SSH.
#
#   scripts/deploy-server.sh HOST [--port 8765] [--tailnet-port 8765] [--skip-tests]
#
# It builds a wheel of this checkout, builds a Docker image on HOST and runs it as the
# container "trip-planner", restarted with the server. The app listens on HOST's 127.0.0.1
# only. With --tailnet-port, `tailscale serve` publishes it over HTTPS on that port inside
# your tailnet, never on the internet. Your notes are mounted read-only; settings and data
# stay in HOST's ~/.config/trip-planner and ~/.local/share/trip-planner and are never
# replaced. HOST needs Docker, Python 3.11+ (to read the settings) and, for --tailnet-port,
# Tailscale. Set trips_dir in HOST's ~/.config/trip-planner/app.toml first.
set -euo pipefail

host=""
port=8765
tailnet_port=""
run_tests=1
while [[ $# -gt 0 ]]; do
  case "$1" in
    --port) port="$2"; shift 2 ;;
    --tailnet-port) tailnet_port="$2"; shift 2 ;;
    --skip-tests) run_tests=0; shift ;;
    -h | --help) sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    -*) echo "error: unknown option $1 (see --help)" >&2; exit 2 ;;
    *) [[ -z "$host" ]] || { echo "error: one HOST only" >&2; exit 2; }; host="$1"; shift ;;
  esac
done
[[ -n "$host" ]] || { echo "usage: $0 HOST [--port N] [--tailnet-port N] [--skip-tests]" >&2; exit 2; }
for value in "$port" "$tailnet_port"; do
  [[ -z "$value" || "$value" =~ ^[0-9]{2,5}$ ]] || { echo "error: bad port $value" >&2; exit 2; }
done

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo"
step() { printf '\n\033[1m==> %s\033[0m\n' "$1"; }
command -v uv >/dev/null || { echo "error: uv is required (https://docs.astral.sh/uv/)" >&2; exit 1; }

version="$(git rev-parse --short HEAD)"
[[ -z "$(git status --porcelain)" ]] || version+="-changes"  # Docker tags allow no "+".

if [[ $run_tests -eq 1 ]]; then
  step "Checking ($version)"
  uv sync --quiet
  uv run ruff check --quiet .
  uv run pytest -q -p no:cacheprovider | tail -1
fi

step "Building"
build="$(mktemp -d)"
trap 'rm -rf "$build"' EXIT
uv build --quiet --wheel --out-dir "$build"
cp deploy/server/Dockerfile "$build/"
remote_dir=".cache/trip-planner-deploy"
# shellcheck disable=SC2029 # $remote_dir is meant to expand here.
ssh "$host" "rm -rf ~/$remote_dir && mkdir -p ~/$remote_dir"
scp -q "$build"/* "$host:$remote_dir/"

step "Installing on $host"
ssh "$host" bash -s -- "$port" "$tailnet_port" "$version" <<'REMOTE'
set -euo pipefail
port="$1" tailnet_port="$2" version="$3"
config="$HOME/.config/trip-planner"
data="$HOME/.local/share/trip-planner"
cache="$HOME/.cache/trip-planner"
mkdir -p "$config" "$data" "$cache"
trips="$(python3 - "$config/app.toml" <<'PY'
import sys, tomllib
try:
    with open(sys.argv[1], "rb") as f:
        print(tomllib.load(f).get("trips_dir", ""))
except FileNotFoundError:
    pass
PY
)"
trips="${trips/#\~/$HOME}"
if [[ -z "$trips" || ! -d "$trips" ]]; then
  echo "error: set trips_dir in $config/app.toml to an existing folder (now: '${trips:-unset}')" >&2
  exit 1
fi

docker build --quiet --tag "trip-planner:$version" --tag trip-planner:latest ~/.cache/trip-planner-deploy >/dev/null
docker rm --force trip-planner >/dev/null 2>&1 || true
docker run --detach --name trip-planner --restart unless-stopped --network host \
  --user "$(id -u):$(id -g)" \
  --volume "$config:/home/app/.config/trip-planner" \
  --volume "$data:/home/app/.local/share/trip-planner" \
  --volume "$cache:/home/app/.cache" \
  --volume "$trips:$trips:ro" \
  --label "trip-planner.version=$version" \
  trip-planner:latest --port "$port" >/dev/null

url="http://127.0.0.1:$port"
for _ in $(seq 1 40); do
  curl -fs -o /dev/null "$url/calendar" && break
  sleep 0.5
done
curl -fs -o /dev/null "$url/calendar" || { docker logs --tail 30 trip-planner >&2; echo "error: the app didn't answer" >&2; exit 1; }
echo "Running at $url on the server (container trip-planner, restarts with the server)"
echo "Notes read-only from $trips"

if [[ -n "$tailnet_port" ]]; then
  if ! tailscale serve --bg --https="$tailnet_port" "$url" >/dev/null 2>&1; then
    echo "Tailscale wouldn't let this user publish it. Run this once on the server, then rerun:"
    echo "  sudo tailscale serve --bg --https=$tailnet_port $url"
    echo "(or 'sudo tailscale set --operator=\$USER' to let your user manage tailscale serve)"
    exit 0
  fi
  name="$(tailscale status --json | python3 -c 'import json, sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))')"
  echo "On your tailnet only: https://$name:$tailnet_port/trips"
  if ! grep -q "$name" "$config/app.toml"; then
    echo "Add it to $config/app.toml so the app answers on that name, then rerun:"
    printf '  [web]\n  tailnet_hosts = ["%s"]\n' "$name"
  fi
fi
# Drop older images of this app only.
docker images trip-planner --format '{{.Tag}}' | grep -vx -e latest -e "$version" \
  | xargs -r -I{} docker rmi "trip-planner:{}" >/dev/null 2>&1 || true
REMOTE

step "Done ($version)"
exit 0
