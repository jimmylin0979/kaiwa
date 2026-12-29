#!/bin/bash
# Kaiwa launcher — starts Ollama, VOICEVOX (if installed), and the app server.
set -e
cd "$(dirname "$0")"

echo "🗣️  Kaiwa — local Japanese tutor"
PORT="${KAIWA_PORT:-8130}"

# first run without setup? be helpful
[ -d .venv ] || { echo "✗ run ./setup.sh first"; exit 1; }

# hosting instances through systemd (deploy/)? don't add an unprotected one next to them
if command -v systemctl >/dev/null && [ -n "$(systemctl --user list-units --state=active --plain --no-legend 'kaiwa@*' 2>/dev/null)" ]; then
  echo "✗ Kaiwa instances are already running as services on this machine."
  echo "  Manage them with systemctl — see deploy/README.md"
  exit 1
fi

# 1. Ollama
if ! curl -s --max-time 2 http://localhost:11434/api/version >/dev/null; then
  echo "▶ starting ollama…"
  (ollama serve >/tmp/ollama.log 2>&1 &)
  for _ in $(seq 1 20); do
    curl -s --max-time 1 http://localhost:11434/api/version >/dev/null && break
    sleep 1
  done
fi
echo "✓ ollama running"

# 2. VOICEVOX (optional, better voices)
case "$(uname -s)-$(uname -m)" in
  Darwin-*)     VV_DIR="vendor/macos-x64" ;;
  Linux-x86_64) VV_DIR="vendor/linux-x64" ;;
  *)            VV_DIR="" ;;
esac
if [ -n "$VV_DIR" ] && [ -x "$VV_DIR/run" ]; then
  if ! curl -s --max-time 2 http://127.0.0.1:50021/version >/dev/null; then
    echo "▶ starting VOICEVOX engine (takes ~20s)…"
    (cd "$VV_DIR" && ./run --host 127.0.0.1 --port 50021 >/tmp/voicevox.log 2>&1 &)
  fi
fi

# 2b. AivisSpeech (optional — emotional / anime-style voices, VOICEVOX-compatible API)
if ! curl -s --max-time 2 http://127.0.0.1:10101/version >/dev/null; then
  AIVIS="vendor/aivisspeech-engine/run"
  [ -x "$AIVIS" ] || AIVIS=$(find /Applications/AivisSpeech.app -maxdepth 5 -name run -type f 2>/dev/null | head -1)
  if [ -x "$AIVIS" ]; then
    echo "▶ starting AivisSpeech engine…"
    (cd "$(dirname "$AIVIS")" && ./run --host 127.0.0.1 --port 10101 >/tmp/aivisspeech.log 2>&1 &)
  fi
fi

# 3. Tailscale HTTPS link (optional — lets your phone reach Kaiwa from anywhere)
TS="/Applications/Tailscale.app/Contents/MacOS/Tailscale"
[ -x "$TS" ] || TS=$(command -v tailscale || true)
if [ -n "$TS" ] && "$TS" status >/dev/null 2>&1; then
  # "free": nothing on tailnet port 443, or it already points at Kaiwa
  SERVE=$("$TS" serve status --json 2>/dev/null | python3 -c '
import json, sys
port = sys.argv[1]
conf = json.load(sys.stdin) or {}
used = "443" in (conf.get("TCP") or {})
proxies = [h.get("Proxy", "") for host, web in (conf.get("Web") or {}).items()
           if host.endswith(":443") for h in (web.get("Handlers") or {}).values()]
ours = bool(proxies) and all(p.rstrip("/").endswith(":" + port) for p in proxies)
print("free" if ours or not (used or proxies) else "taken")
' "$PORT" 2>/dev/null || echo unknown)
  if [ "$SERVE" = free ]; then
    "$TS" serve --bg "$PORT" >/dev/null 2>&1 || true
    TSHOST=$("$TS" status --json 2>/dev/null | python3 -c "import json,sys; print(json.load(sys.stdin)['Self']['DNSName'].rstrip('.'))" 2>/dev/null)
    [ -n "$TSHOST" ] && echo "📱 phone link: https://$TSHOST"
  else
    echo "⚠ no phone link: tailnet port 443 is in use by something else, or couldn't be checked."
    echo "  To use another port:  tailscale serve --bg --https=8444 $PORT"
    echo "  then start Kaiwa with KAIWA_PUBLIC_URL=https://<this-machine>.ts.net:8444 so Settings shows that link."
  fi
fi

# 4. App server (0.0.0.0 so phones on the network can connect)
echo "▶ starting Kaiwa at http://localhost:$PORT"
OPENER=$(command -v xdg-open || command -v open || true)  # xdg-open first: on Debian `open` may be openvt
[ -n "$OPENER" ] && (sleep 2 && "$OPENER" "http://localhost:$PORT" >/dev/null 2>&1) &
exec .venv/bin/python -m uvicorn server.main:app --host 0.0.0.0 --port "$PORT"
