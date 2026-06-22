"""Register a scanning account so scan.py / track.py can use it.

You need ONE Lilith account that already has a governor INSIDE the kingdom
you want to scan (the game only answers ranking/profile/location queries for
the kingdom your character is in). Log it in here once: this lists the
governors on the account and writes accounts/<email>.json.

Usage:
    python onboard.py --email you@example.com --password yourpassword
    python onboard.py --email you@example.com --password yourpassword --dry-run

The account password is stored in the JSON so the SDK token can auto-refresh
past its ~24h expiry. Keep accounts/ private.
"""
from __future__ import annotations

import argparse
import sys

from rok.onboard import onboard_email
from rok.pool import update_account


def main() -> int:
    ap = argparse.ArgumentParser(description="Onboard a Lilith scanning account")
    ap.add_argument("--email", required=True)
    ap.add_argument("--password", required=True)
    ap.add_argument("--dry-run", action="store_true",
                    help="List characters but don't write the account file.")
    args = ap.parse_args()

    try:
        cfg, roles, path = onboard_email(
            args.email, args.password,
            log=lambda m: print(m, flush=True),
            dry_run=args.dry_run,
        )
    except Exception as ex:
        print(f"[!] {ex}", flush=True)
        return 1

    if not roles:
        print("[!] No characters found on this account.", flush=True)
        return 2

    if path is not None:
        # Persist the password for token self-heal on later runs.
        update_account(args.email, {"password": args.password})
        print(f"\n[+] Saved {path.name}. Note the governor_id + kingdom (ServerId) "
              f"of the character that sits in your TARGET kingdom — pass it with "
              f"--governor to scan.py / track.py.", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
