"""``newsdesk setup``: create .env from .env.example, and add X accounts.

Secrets are read with getpass (never echoed) and written only to the local .env,
whose permissions are set to 0600. Nothing is printed back except variable names.
"""

from __future__ import annotations

import getpass
import os
import sys
from pathlib import Path

SECRET_HINTS = ("KEY", "TOKEN", "PASSWORD", "SECRET", "PROXY_URLS", "DATABASE_URL")


def _is_secret(name: str) -> bool:
    return any(h in name for h in SECRET_HINTS)


def write_env(
    env: Path, example: Path, interactive: bool = True, force: bool = False, ask=input, ask_secret=getpass.getpass
) -> int:
    if not example.exists():
        print(f"{example} not found", file=sys.stderr)
        return 1
    if env.exists() and not force:
        print(f"{env} already exists; use --force to overwrite it", file=sys.stderr)
        return 1
    out = []
    for line in example.read_text().splitlines():
        if interactive and line and not line.startswith("#") and "=" in line:
            name, _, default = line.partition("=")
            prompt = f"{name}" + (f" [{default}]" if default else "") + ": "
            value = (ask_secret(prompt) if _is_secret(name) else ask(prompt)).strip() or default
            if "\n" in value:
                print(f"{name}: newlines are not allowed", file=sys.stderr)
                return 1
            line = f"{name}={value}"
        out.append(line)
    env.write_text("\n".join(out) + "\n")
    os.chmod(env, 0o600)
    print(f"wrote {env} (mode 600). Check it with `newsdesk config-check`.")
    return 0


def add_x_account(accounts_db: str) -> int:
    """Add an X account to the twscrape pool from browser cookies (no password stored)."""
    try:
        import asyncio

        from twscrape import API  # type: ignore
    except ImportError:
        print("X sources need the 'x' extra: pip install 'newsdesk[x]'", file=sys.stderr)
        return 1
    user = input("X username (without @): ").strip()
    cookies = getpass.getpass("Cookie string from a logged-in browser (auth_token=...; ct0=...): ").strip()
    if not user or "auth_token=" not in cookies or "ct0=" not in cookies:
        print("need a username and a cookie string containing auth_token and ct0", file=sys.stderr)
        return 1
    Path(accounts_db).parent.mkdir(parents=True, exist_ok=True)

    async def run():
        api = API(accounts_db)
        await api.pool.add_account(user, "-", "-", "-", cookies=cookies)
        await api.pool.login_all()

    asyncio.run(run())
    os.chmod(accounts_db, 0o600)
    print(f"added @{user} to {accounts_db} (mode 600)")
    return 0
