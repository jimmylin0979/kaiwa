"""Per-instance configuration, read from the environment.

One Kaiwa process serves one learner. To serve several people, run one process
per person, each with its own KAIWA_DATA_DIR (see deploy/README.md).

These limits are enforced where values are *used*, not where settings are saved:
a learner can import any database, so stored settings can't be trusted.
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_data = os.environ.get("KAIWA_DATA_DIR", "").strip()
DATA_DIR = os.path.abspath(os.path.expanduser(_data)) if _data else os.path.join(ROOT, "data")

# Comma-separated provider allowlist; the first entry is the default. Empty = all.
PROVIDERS = [p.strip() for p in os.environ.get("KAIWA_PROVIDERS", "").split(",") if p.strip()]

# Guest instances can't download models or choose where backups are written.
GUEST = os.environ.get("KAIWA_GUEST", "").strip().lower() in ("1", "true", "yes")

# Fixed backup folder. Guests always get one, so instances never share backups.
BACKUP_DIR = os.environ.get("KAIWA_BACKUP_DIR", "").strip() or (
    os.path.join(DATA_DIR, "backups") if GUEST else "")

# Address shown in Settings → On your phone, when it isn't the default :443 one.
PUBLIC_URL = os.environ.get("KAIWA_PUBLIC_URL", "").strip()
