#!/bin/bash
# Bring every enabled Kaiwa instance to the latest main, one at a time.
#   deploy/update.sh
set -euo pipefail

fail() { printf '✗ %s\n' "$@" >&2; exit 1; }

setting() { sed -n "s/^$2=//p" "$CONF/$1.env"; }

# Consistent even while the instance is running; prints the copy's path.
snapshot() (
  umask 077
  data=$1
  "$REPO/.venv/bin/python" - "$data" <<'PY'
import sqlite3, sys, time
from pathlib import Path

data = Path(sys.argv[1])
folder = data / "before-update"
folder.mkdir(mode=0o700, exist_ok=True)
copy = folder / time.strftime("kaiwa-%Y%m%d-%H%M%S.db")
source, target = sqlite3.connect(f"{(data / 'kaiwa.db').as_uri()}?mode=ro", uri=True), sqlite3.connect(copy)
source.backup(target)
target.close()
for old in sorted(folder.glob("kaiwa-*.db"))[:-5]:
    old.unlink()
print(copy)
PY
)

answers() {
  local url="http://127.0.0.1:$1"
  for _ in $(seq 30); do
    if curl -fsS --max-time 5 -o /dev/null "$url/" 2>/dev/null &&
       curl -fsS --max-time 5 -o /dev/null "$url/api/dictionary?q=%E9%A3%9F%E3%81%B9%E3%82%8B" 2>/dev/null; then
      return 0
    fi
    sleep 1
  done
  return 1
}

# Everything runs inside main, so bash has read the whole script before git replaces it.
main() {
  REPO=$(cd "$(dirname "$0")/.." && pwd -P)
  CONF="$HOME/.config/kaiwa"
  cd "$REPO"

  local owners=() guests=() conf name
  for conf in "$CONF"/*.env; do
    [ -e "$conf" ] || continue
    name=$(basename "$conf" .env)
    systemctl --user is-enabled --quiet "kaiwa@$name.service" || continue
    if [ "$(setting "$name" KAIWA_GUEST)" = 1 ]; then guests+=("$name"); else owners+=("$name"); fi
  done
  local instances=("${owners[@]}" "${guests[@]}")  # a broken version should reach guests last
  [ ${#instances[@]} -gt 0 ] || fail "No enabled instances. See deploy/README.md."

  local live branch changes
  for name in "${instances[@]}"; do
    live=$(systemctl --user show -p WorkingDirectory --value "kaiwa@$name.service")
    [ "$live" = "$REPO" ] || fail "$name runs from $live, not from this checkout." "Run $live/deploy/update.sh instead."
  done
  branch=$(git branch --show-current)
  [ "$branch" = main ] || fail "This checkout is on '${branch:-a detached commit}'. Switch it to main first."
  changes=$(git status --porcelain)
  [ -z "$changes" ] || fail "This checkout has uncommitted files:" "$changes"

  git fetch --quiet origin main
  git merge-base --is-ancestor HEAD origin/main || fail "Local main has commits that origin/main doesn't. Merge them through a PR first."
  git merge --quiet --ff-only origin/main
  .venv/bin/python -m pip install --quiet --disable-pip-version-check -r requirements.txt

  local copy
  for name in "${instances[@]}"; do
    copy=$(snapshot "$(setting "$name" KAIWA_DATA_DIR)")
    systemctl --user restart "kaiwa@$name.service"
    answers "$(setting "$name" KAIWA_PORT)" || fail \
      "$name isn't answering. Instances after it were not restarted." \
      "Log:  journalctl --user -u kaiwa@$name -n 50" \
      "Data before the update:  $copy"
    echo "✓ $name"
  done
  echo "✓ running $(git log -1 --format='%h %s')"
}

main "$@"
exit
