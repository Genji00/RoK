"""Kingdom scan + power scan.

Harvests every governor in the target kingdom from the in-game rankings
(MsgType 220/221), then pulls each governor's full profile (MsgType 110/111
— power, kills, alliance, ...). Writes one JSON file to scans/.

Usage:
    python scan.py <email_or_player_id> [--governor <gov_id>]
                   [--count 500] [--delay 600] [--rankings Power,KillScore]
                   [--no-profiles]

Example:
    python scan.py you@example.com --governor 224949297 --count 800
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
from datetime import datetime
from pathlib import Path

from rok.session import connect_account
from rok.rok_client import (find_zlib, parse_profile, parse_ranking_items,
                            unwrap_all_responses)

SCANS_DIR = Path(__file__).resolve().parent / "scans"

# Pacing (mirrors the proven scanner defaults).
RANKING_WAIT_S = 4.0
PROFILE_WAIT_S = 1.5
BATCH_SIZE = 10
JITTER_EVERY_N = 10
JITTER_MS = (400, 800)
COOLDOWN_EVERY_N = 50
COOLDOWN_S = (3.0, 5.0)
RETRY_DELAY_MS = 800
RETRY_COOLDOWN_S = 10.0


def harvest_ids(client, rankings: list[str], count: int):
    """Send one MT 220 per ranking type, collect MT 221, dedup by id."""
    all_govs: dict[int, dict] = {}
    for stat in rankings:
        key = client.get_ranking_key(stat)
        print(f"  ranking {key} ...", flush=True)
        client.request_ranking(key, 0, 999)
        time.sleep(RANKING_WAIT_S)
        msgs = client.recv_all_pending(timeout=3.0, max_time=8.0)
        parsed = 0
        for mt, payload in unwrap_all_responses(msgs):
            if mt == 221 and payload:
                for g in parse_ranking_items(payload):
                    parsed += 1
                    all_govs.setdefault(g["governor_id"], g)
        print(f"    +{parsed} rows ({len(all_govs)} unique so far)", flush=True)

    ordered = sorted(all_govs.values(), key=lambda g: g.get("rank", 9999))
    ids = [g["governor_id"] for g in ordered][:count]
    return ids, all_govs


def fetch_profiles(client, ids: list[int], delay_ms: int):
    """Forge MT 110 per governor in batches, parse MT 111 replies."""
    results: dict[int, dict] = {}

    def one_pass(targets: list[int], delay: int, label: str) -> list[int]:
        print(f"\n  [{label}] {len(targets)} profiles @ {delay}ms", flush=True)
        for start in range(0, len(targets), BATCH_SIZE):
            batch = targets[start:start + BATCH_SIZE]
            for gid in batch:
                client.request_profile(gid)
                time.sleep(delay / 1000.0)
            time.sleep(PROFILE_WAIT_S)
            msgs = client.recv_all_pending(timeout=2.0, max_time=6.0)
            for mt, payload in unwrap_all_responses(msgs):
                prof = None
                if mt == 111 and payload:
                    prof = parse_profile(payload)
                if prof is None and payload:
                    decomp = find_zlib(payload)
                    prof = parse_profile(decomp or payload)
                if prof and prof.get("governor_id"):
                    results[prof["governor_id"]] = prof

            done = start + len(batch)
            hits = sum(1 for g in batch if g in results)
            print(f"    batch {done // BATCH_SIZE:3d}: {hits}/{len(batch)} "
                  f"({len(results)} total)", flush=True)

            if done % COOLDOWN_EVERY_N == 0:
                time.sleep(random.uniform(*COOLDOWN_S))
            elif done % JITTER_EVERY_N == 0:
                time.sleep(random.randint(*JITTER_MS) / 1000.0)

        return [g for g in targets if g not in results]

    missed = one_pass(ids, delay_ms, "pass 1")
    if missed:
        print(f"\n  {len(missed)} missed — retrying after {RETRY_COOLDOWN_S}s",
              flush=True)
        time.sleep(RETRY_COOLDOWN_S)
        one_pass(missed, RETRY_DELAY_MS, "retry")
    return results


def main() -> int:
    ap = argparse.ArgumentParser(description="RoK kingdom + power scan")
    ap.add_argument("account", help="email or player_id (see accounts/)")
    ap.add_argument("--governor", type=int, default=None,
                    help="governor_id of the character inside the target kingdom")
    ap.add_argument("--count", type=int, default=500,
                    help="max governors to scan (default 500)")
    ap.add_argument("--delay", type=int, default=600,
                    help="per-profile request delay in ms (default 600)")
    ap.add_argument("--rankings", default="Power,KillScore",
                    help="comma-separated ranking types to harvest IDs from")
    ap.add_argument("--no-profiles", action="store_true",
                    help="only harvest the ranking list (ids/name/power), skip "
                         "full profile fetch")
    args = ap.parse_args()

    rankings = [r.strip() for r in args.rankings.split(",") if r.strip()]

    print(f"[scan] connecting via {args.account} ...", flush=True)
    client, cfg, char = connect_account(args.account, args.governor)
    server_id = client.server_id or cfg["server_id"]
    print(f"[scan] connected as governor {cfg['governor_id']} in kingdom "
          f"{server_id} ({char.get('name','?')})", flush=True)

    t0 = time.time()
    ids, ranking_govs = harvest_ids(client, rankings, args.count)
    print(f"\n[scan] harvested {len(ids)} governor ids", flush=True)

    if args.no_profiles:
        governors = sorted(ranking_govs.values(),
                           key=lambda g: g.get("score", 0), reverse=True)
        offloaded = []
    else:
        profiles = fetch_profiles(client, ids, args.delay)
        governors = sorted(profiles.values(),
                          key=lambda g: g.get("power", 0), reverse=True)
        offloaded = [ranking_govs[i] for i in ids if i not in profiles]

    client.close()
    elapsed = round(time.time() - t0, 1)

    SCANS_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    out_path = SCANS_DIR / f"kingdom_{server_id}_{ts}.json"
    out_path.write_text(json.dumps({
        "governors": governors,
        "offloaded": offloaded,
        "meta": {
            "server_id": server_id,
            "scan_count": args.count,
            "captured": len(governors),
            "offloaded_count": len(offloaded),
            "rankings": rankings,
            "profiles": not args.no_profiles,
            "elapsed_s": elapsed,
            "timestamp": datetime.now().isoformat(),
        },
    }, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"\n[scan] {len(governors)} governors, {len(offloaded)} offloaded, "
          f"{elapsed}s -> {out_path}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
