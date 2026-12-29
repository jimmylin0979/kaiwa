#!/bin/bash
# Create (or update) one Kaiwa instance and publish it on the tailnet.
#   deploy/add-instance.sh <name> <local-port> <tailnet-port> <providers> [guest]
set -euo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
[ $# -ge 4 ] || { sed -n '2,3p' "$0"; exit 1; }
NAME=$1 PORT=$2 TSPORT=$3 PROVIDERS=$4 GUEST=0
[ "${5:-}" = guest ] && GUEST=1
[[ $NAME =~ ^[a-z0-9_]+$ ]] || { echo "✗ name: lowercase letters, digits and _ only"; exit 1; }

DATA="$HOME/.local/share/kaiwa/$NAME"
CONF="$HOME/.config/kaiwa"
UNITS="$HOME/.config/systemd/user"
mkdir -p "$DATA" "$CONF" "$UNITS"
chmod 700 "$DATA" "$CONF"

TSHOST=$(tailscale status --json | python3 -c "import json,sys; print(json.load(sys.stdin)['Self']['DNSName'].rstrip('.'))")
cat > "$CONF/$NAME.env" <<ENV
KAIWA_PORT=$PORT
KAIWA_DATA_DIR=$DATA
KAIWA_BACKUP_DIR=$DATA/backups
KAIWA_PROVIDERS=$PROVIDERS
KAIWA_GUEST=$GUEST
KAIWA_PUBLIC_URL=https://$TSHOST:$TSPORT
ENV

for u in kaiwa@.service kaiwa-voicevox.service; do
  sed "s|@REPO@|$REPO|g" "$REPO/deploy/$u" > "$UNITS/$u"
done
systemctl --user daemon-reload
systemctl --user enable --now kaiwa-voicevox.service
systemctl --user enable "kaiwa@$NAME.service"
systemctl --user restart "kaiwa@$NAME.service"
echo "✓ $NAME is running on 127.0.0.1:$PORT"

# timeout: Serve waits for a browser confirmation if HTTPS isn't enabled for the tailnet
if timeout 20 tailscale serve --bg --https="$TSPORT" "http://127.0.0.1:$PORT"; then
  echo "✓ https://$TSHOST:$TSPORT"
else
  echo "✗ not published yet. Run once:  sudo tailscale set --operator=\$USER"
  echo "  then run this script again."
  exit 1
fi
