"""Materialise dev secrets from `.env` into `secrets/*.txt` (stdlib only).

The app reads secrets from `<NAME>_FILE` in every environment, so development uses the
same path as Swarm. `.env` and `secrets/` are both gitignored.

    python deploy/dev_secrets.py
"""

from __future__ import annotations

import secrets as secrets_module
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"
SECRETS_DIR = ROOT / "secrets"

# name in secrets/ -> key in .env (None means "generate if missing")
WANTED: dict[str, str | None] = {
    "discord_token": "DISCORD_TOKEN",
    "pg_password": "PGPASSWORD",
}


def read_env(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, raw = line.partition("=")
        values[key.strip()] = unquote(raw.strip())
    return values


def unquote(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def main() -> int:
    env = read_env(ENV_FILE)
    SECRETS_DIR.mkdir(exist_ok=True)
    missing: list[str] = []

    for name, env_key in WANTED.items():
        target = SECRETS_DIR / f"{name}.txt"
        value = env.get(env_key or "", "")
        if not value and name == "pg_password":
            value = (
                target.read_text(encoding="utf-8").strip()
                if target.exists()
                else secrets_module.token_urlsafe(24)
            )
        if not value:
            missing.append(f"{name} (set {env_key} in .env)")
            continue
        target.write_text(value, encoding="utf-8")
        print(f"wrote secrets/{name}.txt")

    if missing:
        print("\nmissing:", ", ".join(missing), file=sys.stderr)
        return 1
    print("\nready: docker compose -f deploy/compose.dev.yml up --build")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
