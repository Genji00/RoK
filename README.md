# kingdom-intel

Headless Rise of Kingdoms data tools. Logs into the game **without an emulator,
without the game client, and without Frida** — pure Python over the game's own
network protocol — and pulls live kingdom data:

- **`scan.py`** — kingdom scan + power scan: every governor in a kingdom with
  power, kills, alliance, city-hall level, and full stats.
- **`track.py`** — location tracker: live map coordinates (x, y) for any
  governor in the kingdom.
- **`onboard.py`** — one-time login that registers a scanning account.

You persist and integrate the JSON output into your website.

---

## ⚠️ Keep this private

These tools work because the game's auth/protocol layer has not been patched
against them. **Do not share, leak, resell, or pass this repo around.** If it
spreads, Lilith patches it and it stops working — for everyone. Treat the
`accounts/` folder and the code itself as secret. (`.gitignore` already keeps
credentials and scans out of version control.)

---

## What you need first

A normal Lilith (email/password) RoK account that **has a governor inside the
kingdom you want to scan.** The game only answers ranking / profile / location
queries for the kingdom your character is physically in, so you need one
"eyes-on-the-ground" account per target kingdom. A low-level farm account
parked in the kingdom is enough.

> Seed accounts are supplied separately. This kit does not create accounts.

---

## Setup

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows  (use: source .venv/bin/activate on macOS/Linux)
pip install -r requirements.txt
```

Requires Python 3.10+.

---

## 1. Onboard your scanning account (once per account)

```bash
python onboard.py --email you@example.com --password yourpassword
```

This logs in, lists the governors on the account, and writes
`accounts/you@example.com.json`. Note the **governor_id** and **kingdom
(ServerId)** of the character that sits in your target kingdom — you pass that
governor with `--governor`.

Re-run any time to refresh the character list.

---

## 2. Scan a kingdom (IDs + power + stats)

```bash
python scan.py you@example.com --governor 224949297 --count 800
```

Writes `scans/kingdom_<kingdom>_<timestamp>.json`:

```json
{
  "governors": [
    {
      "governor_id": 58051679, "name": "Saccmin", "power": 107605623,
      "highest_power": 108823523, "city_hall_level": 25, "kingdom_id": 2290,
      "civilization_code": 9, "alliance_name": "King KD 2290", "alliance_tag": "3290",
      "total_kills": 240620838, "kill_points": 4785464178,
      "t1_kills": 2009870, "t5_kills": 184434682,
      "dead": 26627252, "victory": 172456, "defeat": 1803,
      "resources_gathered": 24997741268, "alliance_help_times": 254636
    }
  ],
  "offloaded": [ { "governor_id": 123, "name": "...", "rank": 410 } ],
  "meta": { "server_id": 3290, "captured": 780, "elapsed_s": 612.4, "...": "..." }
}
```

`governors` = full profiles (sorted by power). `offloaded` = governors whose
profile didn't come back this run (retry, or accept the ranking-only row).

Useful flags:

| Flag | Default | Meaning |
|------|---------|---------|
| `--count N` | 500 | Max governors to scan |
| `--delay MS` | 600 | Delay between profile requests (raise if you see misses) |
| `--rankings A,B` | `Power,KillScore` | Which rankings to harvest IDs from |
| `--no-profiles` | off | Ranking list only (id/name/power), skip full profiles — fast |

---

## 3. Track locations

Locate every governor from a scan, or an explicit list:

```bash
python track.py you@example.com --governor 224949297 --from-scan "scans/kingdom_3290_*.json"
python track.py you@example.com --governor 224949297 --targets 58051679,224545125
```

Writes `scans/locations_<kingdom>_<timestamp>.json`:

```json
{
  "locations": [
    { "governor_id": 58051679, "found": true,  "x": 412, "y": 877, "fetched_at": 1750000000 },
    { "governor_id": 224545125, "found": false, "x": null, "y": null, "fetched_at": 1750000000 }
  ],
  "meta": { "server_id": 3290, "targets": 800, "located": 731, "...": "..." }
}
```

`found: false` means no coordinates came back — the governor teleported, is
off-map, hidden, or on a different map (e.g. KvK). Join on `governor_id` to
merge coordinates with the power scan.

Coordinates are absolute kingdom (x, y). Re-run on an interval and diff to get
movement.

---

## Notes & tuning

- **Misses?** Raise `--delay`. The game silently drops requests sent too fast.
- **Token expiry.** The Lilith session token rotates ~daily; because the
  account password is stored in `accounts/<email>.json`, runs auto-refresh it.
- **One account, one kingdom.** To scan kingdom B you need an account with a
  governor in kingdom B.
- **Captcha.** Login normally needs no captcha. If Lilith flags your account/IP
  it can ask for one — set `"captcha_key"` (a 2captcha key) in the account JSON
  to auto-solve. Not bundled.

## Layout

```
kingdom-intel/
├── onboard.py      # register a scanning account
├── scan.py         # kingdom + power scan
├── track.py        # location tracker
├── rok/            # the headless client engine (login, cipher, protocol)
├── accounts/       # your account JSONs  (gitignored — keep private)
└── scans/          # JSON output          (gitignored)
```
