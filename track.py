"""Location tracker.

For each target governor, asks the server for their live map coordinates and
returns absolute kingdom (x, y). The querying account must have a character in
the SAME kingdom as the targets, and must be on the world map.

Targets come from a prior scan file or an explicit id list:
    python track.py <account> --from-scan scans/kingdom_3290_*.json [--governor <id>]
    python track.py <account> --targets 224949297,224545125

A governor with no result is reported found=false (teleported / off-map /
hidden / on a different map such as KvK).
"""
from __future__ import annotations

import argparse
import glob
import json
import struct
import sys
import time
from datetime import datetime
from pathlib import Path

from rok.session import connect_account
from rok.rok_client import decode_protobuf, ef_varint, unwrap_all_responses

SCANS_DIR = Path(__file__).resolve().parent / "scans"
COORD_SCALE = 6.0  # server returns tile coords * 6 as float


def _u32_to_f32(raw):
    """The generic protobuf decoder reads fixed32 as a uint32; the wire type
    here is `float`, so reinterpret the 4 bytes."""
    if not isinstance(raw, int):
        return None
    return struct.unpack("<f", struct.pack("<I", raw & 0xFFFFFFFF))[0]


def _coords_from_location(locbytes: bytes):
    loc = decode_protobuf(locbytes)
    x = _u32_to_f32(loc.get(1, [None])[0])
    y = _u32_to_f32(loc.get(2, [None])[0])
    if x is None or y is None:
        return None
    return round(x / COORD_SCALE), round(y / COORD_SCALE)


def _find_location(node, depth: int = 0):
    """Fallback: recursively hunt for a {f1=float, f2=float} Location whose
    scaled coords look sane, in case the object nesting shifts."""
    if depth > 6 or not isinstance(node, bytes):
        return None
    fields = decode_protobuf(node)
    coords = _coords_from_location(node)
    if coords and 1 <= coords[0] <= 1200 and 1 <= coords[1] <= 1200:
        return coords
    for vals in fields.values():
        for v in vals:
            got = _find_location(v, depth + 1)
            if got:
                return got
    return None


def parse_location(inner: bytes):
    """Char-object reply (api 1191): inner -> f2 -> f1 -> f3 (Location) ->
    {f1=x, f2=y} fixed32 floats, divided by COORD_SCALE."""
    try:
        block = decode_protobuf(inner).get(2, [None])[0]      # loc[2]
        if isinstance(block, bytes):
            obj = decode_protobuf(block).get(1, [None])[0]     # loc[2][1]
            if isinstance(obj, bytes):
                locb = decode_protobuf(obj).get(3, [None])[0]  # loc[2][1][3]
                if isinstance(locb, bytes):
                    coords = _coords_from_location(locb)
                    if coords:
                        return coords
    except Exception:
        pass
    return _find_location(inner)


def _send_recv(client, api_req: int, value: int, api_resp: int, delay_s: float):
    """Send a single-int request, return the matching response payload."""
    client.send_message(api_req, ef_varint(1, value))
    time.sleep(delay_s)
    for mt, body in unwrap_all_responses(
            client.recv_all_pending(timeout=2.0, max_time=6.0)):
        if mt == api_resp and body:
            return body
    return None


def query_location(client, gov_id: int, delay_s: float, debug: bool = False):
    """Locate a governor via the CharID method.

    1181(governorId) -> 1182 gives a CharID (field 2). CharID 0 means the
    governor has no locatable city right now (shielded / off-map / teleported
    / different map). 1190(charId) -> 1191 carries the live coordinates.
    """
    r1182 = _send_recv(client, 1181, gov_id, 1182, delay_s)
    if not r1182:
        return None
    char_id = decode_protobuf(r1182).get(2, [None])[0]
    if not isinstance(char_id, int) or char_id == 0:
        return None
    r1191 = _send_recv(client, 1190, char_id, 1191, delay_s)
    if not r1191:
        return None
    if debug:
        print(f"      [1191 raw] {r1191.hex()[:160]}", flush=True)
    return parse_location(r1191)


def load_targets(args) -> list[int]:
    if args.targets:
        return [int(x) for x in args.targets.split(",") if x.strip()]
    if args.from_scan:
        matches = sorted(glob.glob(args.from_scan))
        if not matches:
            raise SystemExit(f"[!] No scan file matched {args.from_scan!r}")
        data = json.loads(Path(matches[-1]).read_text(encoding="utf-8"))
        ids = [g["governor_id"] for g in data.get("governors", [])]
        ids += [g["governor_id"] for g in data.get("offloaded", [])
                if g.get("governor_id")]
        return ids
    raise SystemExit("[!] Provide --targets or --from-scan")


def main() -> int:
    ap = argparse.ArgumentParser(description="RoK governor location tracker")
    ap.add_argument("account", help="email or player_id (see accounts/)")
    ap.add_argument("--governor", type=int, default=None,
                    help="governor_id of YOUR character inside the target kingdom")
    ap.add_argument("--targets", default="",
                    help="comma-separated governor ids to locate")
    ap.add_argument("--from-scan", default="",
                    help="path/glob to a scan JSON; locates every governor in it")
    ap.add_argument("--delay", type=float, default=0.6,
                    help="seconds between location queries (default 0.6)")
    ap.add_argument("--debug", action="store_true",
                    help="print raw 2401 hex for the first responses")
    args = ap.parse_args()

    targets = load_targets(args)
    print(f"[track] {len(targets)} targets; connecting via {args.account} ...",
          flush=True)
    client, cfg, char = connect_account(args.account, args.governor)
    server_id = client.server_id or cfg["server_id"]
    print(f"[track] connected as governor {cfg['governor_id']} in kingdom "
          f"{server_id}", flush=True)

    # The CharID locate method only works with an active world-map context.
    client.send_message(1001, b"")
    client.recv_all_pending(timeout=2.0, max_time=6.0)

    t0 = time.time()
    rows = []
    found = 0
    for i, gid in enumerate(targets, 1):
        loc = query_location(client, gid, args.delay, debug=args.debug and i <= 3)
        row = {"governor_id": gid, "found": loc is not None,
               "x": loc[0] if loc else None, "y": loc[1] if loc else None,
               "fetched_at": int(time.time())}
        rows.append(row)
        if loc:
            found += 1
        if i % 25 == 0 or i == len(targets):
            print(f"    {i}/{len(targets)}  located={found}", flush=True)

    client.close()
    elapsed = round(time.time() - t0, 1)

    SCANS_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    out_path = SCANS_DIR / f"locations_{server_id}_{ts}.json"
    out_path.write_text(json.dumps({
        "locations": rows,
        "meta": {
            "server_id": server_id,
            "targets": len(targets),
            "located": found,
            "elapsed_s": elapsed,
            "timestamp": datetime.now().isoformat(),
        },
    }, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"\n[track] located {found}/{len(targets)} in {elapsed}s -> {out_path}",
          flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
