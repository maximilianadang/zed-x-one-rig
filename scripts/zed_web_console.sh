#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
DEFAULT_JETSON="dusty@ubuntu.local"
DEFAULT_REMOTE_ROOT="/home/dusty/workspace/terraforming_mars/zed-x-one-rig"

JETSON="$DEFAULT_JETSON"
REMOTE_ROOT="$DEFAULT_REMOTE_ROOT"
MODE=live
OUTDOOR=false
NO_OPEN=false
LOCAL=false
REMOTE_OPTIONS=false
SHARE_OPTIONS=false
LOCAL_PORT=""
REPLAY_INDEX=latest
SHARE_HOST=""
SHARE_HOSTNAME=""
SHARE_PORT=8766

usage() {
  cat <<EOF
Open the native browser field viewer locally or through an authenticated SSH tunnel.

On the Jetson desktop (no SSH):
  $ROOT/scripts/zed_web_console.sh --local

Replay locally:
  $ROOT/scripts/zed_web_console.sh --local --replay

Most likely live command:
  $ROOT/scripts/zed_web_console.sh --jetson dusty@ubuntu.local --remote-root $DEFAULT_REMOTE_ROOT

Sky-heavy outdoor command:
  $ROOT/scripts/zed_web_console.sh --jetson dusty@ubuntu.local --remote-root $DEFAULT_REMOTE_ROOT --outdoor

Replay the newest finalized SVO2:
  $ROOT/scripts/zed_web_console.sh --jetson dusty@ubuntu.local --remote-root $DEFAULT_REMOTE_ROOT --replay

Options:
  --local               Run directly on this Jetson; no SSH or tunnel
  --jetson USER@HOST    SSH target (default: $JETSON)
  --remote-root PATH    Repository path on Jetson (default: $REMOTE_ROOT)
  --outdoor             Use the exposure-only outdoor live profile
  --replay              Open replay mode instead of physical cameras
  --index N             Start replay dataset N, newest first
  --local-port PORT     Remote mode: fixed workstation loopback port (default: first free 8765-8799)
  --share               Share over Tailscale; print this computer's address and hostname
  --share-host IPV4     Also share the viewer on this computer's LAN address
  --share-port PORT     LAN viewer port (default: 8766)
  --no-open             Print the URL without opening a browser
  -h, --help            Show this help

Workstation requirements: macOS or Linux, Python 3.10+, OpenSSH, curl, and a current Safari,
Chromium, Chrome, Firefox, or Edge browser. ROS, RViz, ZED SDK, CUDA, VNC,
Node, and internet access are not required.

Ctrl+C closes this launcher's tunnel and any relay it owns; the independent
Jetson session and any active recording continue. Use Exit in the browser to stop them.
Local mode returns after opening the browser. Closing the browser does not stop
capture or recording. Run as your normal user, not sudo.
EOF
}

die() {
  printf 'ERROR: %s\n' "$*" >&2
  exit 1
}

while (($#)); do
  case "$1" in
    --local) LOCAL=true ;;
    --jetson) JETSON="${2:-}"; REMOTE_OPTIONS=true; shift ;;
    --remote-root) REMOTE_ROOT="${2:-}"; REMOTE_OPTIONS=true; shift ;;
    --outdoor) OUTDOOR=true ;;
    --replay) MODE=replay ;;
    --index) REPLAY_INDEX="${2:-}"; MODE=replay; shift ;;
    --local-port) LOCAL_PORT="${2:-}"; shift ;;
    --share) SHARE_HOST=tailscale; SHARE_OPTIONS=true ;;
    --share-host) SHARE_HOST="${2:-}"; SHARE_OPTIONS=true; shift ;;
    --share-port) SHARE_PORT="${2:-}"; SHARE_OPTIONS=true; shift ;;
    --no-open) NO_OPEN=true ;;
    -h|--help) usage; exit 0 ;;
    *) die "Unknown option: $1" ;;
  esac
  shift
done

[[ "$REPLAY_INDEX" == latest || "$REPLAY_INDEX" =~ ^[1-9][0-9]*$ ]] ||
  die "Replay index must be a positive integer"
if $OUTDOOR && [[ "$MODE" != live ]]; then
  die "--outdoor is only valid for live viewing"
fi
if $LOCAL; then
  if $REMOTE_OPTIONS || [[ -n "$LOCAL_PORT" ]] || $SHARE_OPTIONS; then
    die "--local cannot be combined with --jetson, --remote-root, --local-port, or sharing options"
  fi
  SESSION_ROOT="$ROOT"
else
  SESSION_ROOT="$REMOTE_ROOT"
  [[ "$JETSON" =~ ^([A-Za-z0-9._-]+@)?[A-Za-z0-9._:-]+$ ]] ||
    die "Unsafe or invalid SSH target: $JETSON"
  [[ "$REMOTE_ROOT" =~ ^/[A-Za-z0-9._/-]+$ ]] ||
    die "Unsafe or invalid remote root: $REMOTE_ROOT"
  command -v ssh >/dev/null || die "OpenSSH client is required"
  command -v curl >/dev/null || die "curl is required to verify the viewer connection"
  command -v python3 >/dev/null || die "Python 3 is required for browser access discovery and reporting"
  if [[ "$SHARE_HOST" == tailscale ]]; then
    share_address="$(python3 "$ROOT/network_access.py" --tailscale-host)" || exit 1
    read -r SHARE_HOST SHARE_HOSTNAME <<<"$share_address"
    [[ "$SHARE_HOSTNAME" != - ]] || SHARE_HOSTNAME=""
  fi
  if [[ -n "$SHARE_HOST" ]]; then
    python3 - "$SHARE_HOST" "$SHARE_PORT" <<'PY' || exit 1
import ipaddress
import sys
try:
    host = ipaddress.IPv4Address(sys.argv[1])
    assert not (host.is_unspecified or host.is_loopback or host.is_multicast)
    assert 1 <= int(sys.argv[2]) <= 65535
except (ValueError, AssertionError):
    raise SystemExit('Invalid LAN IPv4 address or sharing port')
PY
  fi
  AUTO_PORT=false
  [[ -n "$LOCAL_PORT" ]] || AUTO_PORT=true

  if [[ -z "$LOCAL_PORT" ]]; then
    for candidate in $(seq 8765 8799); do
      if command -v nc >/dev/null 2>&1; then
        if ! nc -z 127.0.0.1 "$candidate" >/dev/null 2>&1; then
          LOCAL_PORT="$candidate"
          break
        fi
      else
        LOCAL_PORT="$candidate"
        break
      fi
    done
  fi
  [[ "$LOCAL_PORT" =~ ^[1-9][0-9]{0,4}$ && "$LOCAL_PORT" -le 65535 ]] ||
    die "No valid local port is available"

  ssh_options=(
    -o BatchMode=yes
    -o ConnectTimeout=10
    -o ServerAliveInterval=5
    -o ServerAliveCountMax=3
  )
fi

session_command=("$SESSION_ROOT/scripts/zed_web_session.sh" start --mode "$MODE")
if $OUTDOOR; then
  session_command+=(--profile "$SESSION_ROOT/config/ros2/outdoor.yaml")
fi
if [[ "$MODE" == replay ]]; then
  session_command+=(--index "$REPLAY_INDEX")
fi

echo "Native browser field viewer"
if $LOCAL; then
  echo "  Connection:  local (no SSH)"
  echo "  Repository:  $ROOT"
else
  echo "  SSH:         $JETSON"
  echo "  Remote root: $REMOTE_ROOT"
fi
echo "  Mode:        $MODE"
echo "Starting or attaching to the Jetson session..."

if $LOCAL; then
  [[ -x "${session_command[0]}" ]] || die "Local Jetson session helper is not executable: ${session_command[0]}"
  remote_output="$("${session_command[@]}")" || die "Local Jetson browser session preflight failed"
else
  set +e
  remote_output="$(ssh "${ssh_options[@]}" "$JETSON" "${session_command[@]}" 2> >(tee /dev/stderr))"
  remote_status=$?
  set -e
  ((remote_status == 0)) || die "Jetson browser session preflight failed"
fi

remote_port="$(printf '%s\n' "$remote_output" | sed -n 's/^WEB_PORT=//p' | tail -n1)"
web_token="$(printf '%s\n' "$remote_output" | sed -n 's/^WEB_TOKEN=//p' | tail -n1)"
[[ "$remote_port" =~ ^[1-9][0-9]{0,4}$ && "$remote_port" -le 65535 ]] || die "Jetson did not return a gateway port"
[[ "$web_token" =~ ^[0-9a-fA-F]{48,128}$ ]] || die "Jetson did not return a gateway token"

if $LOCAL; then
  LOCAL_PORT="$remote_port"
else
  tunnel_pid=""
  share_pid=""
  tunnel_error="$(mktemp)"

  cleanup() {
    trap - EXIT INT TERM
    if [[ -n "$share_pid" ]]; then
      kill "$share_pid" 2>/dev/null || true
      wait "$share_pid" 2>/dev/null || true
    fi
    if [[ -n "$tunnel_pid" ]]; then
      kill "$tunnel_pid" 2>/dev/null || true
      wait "$tunnel_pid" 2>/dev/null || true
    fi
    rm -f -- "$tunnel_error"
    echo
    echo "SSH tunnel closed. Jetson session and any recording were left unchanged."
  }
  trap cleanup EXIT
  trap 'exit 130' INT
  trap 'exit 143' TERM

  shared_view_ready() {
    printf '%s' "$web_token" | python3 "$ROOT/scripts/zed_lan_relay.py" \
      --host "$SHARE_HOST" --port "$SHARE_PORT" --mode "$MODE" --probe
  }

  start_or_attach_share() {
    local attempt probe_status
    for attempt in $(seq 1 5); do
      if [[ -n "$share_pid" ]] && ! kill -0 "$share_pid" 2>/dev/null; then
        wait "$share_pid" 2>/dev/null || true
        share_pid=""
      fi
      probe_status=0
      shared_view_ready || probe_status=$?
      if ((probe_status == 0)); then
        return 0
      fi
      if ((probe_status == 1)) && [[ -z "$share_pid" ]]; then
        python3 "$ROOT/scripts/zed_lan_relay.py" --host "$SHARE_HOST" \
          --port "$SHARE_PORT" --hostname "$SHARE_HOSTNAME" --upstream-port "$LOCAL_PORT" &
        share_pid=$!
      fi
      sleep 1
    done
    return 1
  }

  while :; do
    echo "Opening SSH loopback tunnel: 127.0.0.1:$LOCAL_PORT -> Jetson 127.0.0.1:$remote_port"
    LC_ALL=C ssh "${ssh_options[@]}" \
      -o ExitOnForwardFailure=yes \
      -N -L "127.0.0.1:$LOCAL_PORT:127.0.0.1:$remote_port" \
      "$JETSON" 2>"$tunnel_error" &
    tunnel_pid=$!
    ready=false
    for attempt in $(seq 1 15); do
      sleep 1
      kill -0 "$tunnel_pid" 2>/dev/null || break
      if curl --noproxy '*' -fsS --connect-timeout 1 --max-time 3 \
        -H "X-ZED-Token: $web_token" \
        "http://127.0.0.1:$LOCAL_PORT/api/v1/status?mode=$MODE" >/dev/null 2>&1; then
        ready=true
        break
      fi
    done
    $ready && break
    kill "$tunnel_pid" 2>/dev/null || true
    wait "$tunnel_pid" 2>/dev/null || true
    tunnel_pid=""
    if $AUTO_PORT && ((LOCAL_PORT < 8799)) && grep -q 'Address already in use' "$tunnel_error"; then
      echo "Local port $LOCAL_PORT is occupied; trying the next port."
      LOCAL_PORT=$((LOCAL_PORT + 1))
      continue
    fi
    cat "$tunnel_error" >&2
    die "Viewer connection failed (local $LOCAL_PORT -> Jetson $remote_port). Check SSH connectivity and gateway health; use --local-port for a busy local port."
  done
fi

url="http://127.0.0.1:$LOCAL_PORT/?mode=$MODE#token=$web_token"
echo
if [[ -n "$SHARE_HOST" ]]; then
  start_or_attach_share || die "LAN port $SHARE_PORT is occupied by a different or unhealthy service, or $SHARE_HOST is unavailable. Use --share-port to select another port."
  if [[ -z "$share_pid" ]]; then
    echo "Shared viewer is already healthy at $SHARE_HOST:$SHARE_PORT; reusing it."
  fi
fi
if $LOCAL; then
  echo "Viewer ready:"
  echo "  $url"
else
  report_port="$LOCAL_PORT"
  [[ -z "$SHARE_HOST" ]] || report_port="$SHARE_PORT"
  printf 'token=%s' "$web_token" | python3 "$ROOT/network_access.py" \
    --host "${SHARE_HOST:-127.0.0.1}" --port "$report_port" \
    --local-port "$LOCAL_PORT" --label "ZED console" --query "mode=$MODE" --fragment-stdin \
    --stop-hint "Press Ctrl+C in this terminal to close viewing/sharing. Jetson capture and recording continue."
fi
if ! $NO_OPEN; then
  if command -v open >/dev/null 2>&1; then
    open "$url"
  elif command -v xdg-open >/dev/null 2>&1; then
    xdg-open "$url" >/dev/null 2>&1 &
  else
    echo "No browser opener found; copy the URL above."
  fi
fi
echo
if $LOCAL; then
  echo "Browser controls are active. Local session continues independently."
  echo "Closing the browser does not stop recording; use Stop/Save and Exit."
  exit 0
fi
echo "Browser controls are active. Ctrl+C closes this launcher's connections; Jetson capture/recording continues."
if [[ -n "$SHARE_HOST" ]]; then
  while kill -0 "$tunnel_pid" 2>/dev/null; do
    if ! shared_view_ready; then
      echo "Shared viewer disconnected; restoring LAN access through this tunnel..."
      start_or_attach_share || die "Could not restore LAN sharing; check the network address and sharing port"
    fi
    sleep 5
  done
fi
if ! wait "$tunnel_pid"; then
  cat "$tunnel_error" >&2
  die "SSH connection was lost. Run this launcher again to reconnect; the Jetson session continues independently."
fi
