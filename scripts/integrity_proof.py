"""Integrity proof (deliverable 5): competing requests never double-book a slot.

    python -m scripts.integrity_proof            # 50 rounds, writes docs/integrity_result.md
    python -m scripts.integrity_proof --rounds 200

Each round starts from a fresh copy of the snapshot. Every truck that could legally use
the target slot (7 at 10:15 for D1 13:00) gets its own database connection; a barrier
releases them at the same instant; each tries to hold and then confirm the slot.
Pass condition per round: one booking, one claim, zero double bookings.
Then it bypasses the code and inserts a second claim directly, to show the database refuses it.
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

from setuhaul import clock, db
from setuhaul.api import run_race

ROOT = Path(__file__).resolve().parent.parent
SLOT = "SLOT-JAI-006"   # Jaipur D1, 13:00-14:00
CONTENDERS = ["SHP1003", "SHP1004", "SHP1006", "SHP1007", "SHP1009", "SHP1012", "SHP1018"]


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--rounds", type=int, default=50)
    p.add_argument("--out", default=str(ROOT / "docs" / "integrity_result.md"))
    args = p.parse_args(argv)
    work = Path(tempfile.mkdtemp(prefix="integrity-"))
    totals = {"rounds": 0, "requests": 0, "bookings": 0, "double": 0, "refused": 0}
    refusal_codes: dict[str, int] = {}
    started = time.time()
    for i in range(args.rounds):
        path = work / f"r{i}.db"
        os.environ["SETUHAUL_DB"] = str(path)
        db.reset(path, frozen=True)
        r = run_race(SLOT, CONTENDERS)
        con = db.connect(path)
        active = con.execute("""SELECT COUNT(*) FROM appointments WHERE slot_id=? AND appointment_status
                                IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS')""", (SLOT,)).fetchone()[0]
        doubles = con.execute("""SELECT COUNT(*) FROM (SELECT slot_id FROM appointments WHERE appointment_status
                                 IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS') GROUP BY slot_id
                                 HAVING COUNT(*) > 1)""").fetchone()[0]
        con.close()
        totals["rounds"] += 1
        totals["requests"] += len(r["contenders"])
        totals["bookings"] += active
        totals["double"] += doubles + (1 if active > 1 else 0)
        totals["refused"] += len(r["losers"])
        for code in r["losers"].values():
            refusal_codes[code] = refusal_codes.get(code, 0) + 1
    # Database backstop: bypass all code and insert a second claim directly.
    path = work / "backstop.db"
    db.reset(path, frozen=True)
    con = db.connect(path)
    con.execute("INSERT INTO slot_claims VALUES (?, 'HOLD', 'X1', 'SHP1006', 't')", (SLOT,))
    try:
        con.execute("INSERT INTO slot_claims VALUES (?, 'HOLD', 'X2', 'SHP1012', 't')", (SLOT,))
        backstop = "ACCEPTED (failure)"
    except sqlite3.IntegrityError as e:
        backstop = f"rejected by the database: {e}"
    con.close()
    seconds = round(time.time() - started, 1)
    ok = totals["double"] == 0 and totals["bookings"] == totals["rounds"]
    lines = [
        "# Integrity proof: result", "",
        f"Run {datetime.now(clock.IST).strftime('%d %b %Y %H:%M')} IST with `python -m scripts.integrity_proof "
        f"--rounds {args.rounds}`. Test suite: `pytest tests/test_integrity.py`.", "",
        f"**{'PASS' if ok else 'FAIL'}: {totals['requests']} competing requests, {totals['bookings']} bookings made, "
        f"{totals['double']} double bookings.**", "",
        "| Measure | Result |", "| --- | --- |",
        f"| Rounds (fresh snapshot each) | {totals['rounds']} |",
        f"| Trucks competing per round | {len(CONTENDERS)} ({', '.join(CONTENDERS)}) |",
        f"| Target slot | Jaipur D1, 13:00 to 14:00 (`{SLOT}`) |",
        f"| Competing requests sent (hold, then confirm) | {totals['requests']} |",
        f"| Bookings made | {totals['bookings']} (one per round) |",
        f"| Requests refused | {totals['refused']} ({', '.join(f'{c}: {n}' for c, n in refusal_codes.items())}) |",
        f"| Double bookings | {totals['double']} |",
        f"| Second claim inserted directly, bypassing the code | {backstop} |",
        f"| Time | {seconds} s |", "",
        "## How it works", "",
        "1. Each truck runs on its own SQLite connection in its own thread. A barrier releases all of them at once.",
        "2. `hold_slot` takes the write lock (`BEGIN IMMEDIATE`), re-checks all 13 feasibility rules, then inserts a "
        "row in `slot_claims`, whose primary key is the slot.",
        "3. The first truck to get the lock wins. Every later truck finds the slot claimed and is refused with "
        "fresh alternatives.",
        "4. `confirm_booking` converts the winner's hold into the appointment and cancels its old booking, in one "
        "transaction.",
        "5. If the code ever let a second claim through, the primary key would still refuse it (last row of the table).",
    ]
    Path(args.out).write_text("\n".join(lines) + "\n")
    print("\n".join(lines[:6]))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
