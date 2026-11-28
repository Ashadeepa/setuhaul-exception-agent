# Integrity proof: result

Run 28 Nov 2026 09:42 IST with `python -m scripts.integrity_proof --rounds 50`. Test suite: `pytest tests/test_integrity.py`.

**PASS: 350 competing requests, 50 bookings made, 0 double bookings.**

| Measure | Result |
| --- | --- |
| Rounds (fresh snapshot each) | 50 |
| Trucks competing per round | 7 (SHP1003, SHP1004, SHP1006, SHP1007, SHP1009, SHP1012, SHP1018) |
| Target slot | Jaipur D1, 13:00 to 14:00 (`SLOT-JAI-006`) |
| Competing requests sent (hold, then confirm) | 350 |
| Bookings made | 50 (one per round) |
| Requests refused | 300 (SLOT_NO_LONGER_AVAILABLE: 300) |
| Double bookings | 0 |
| Second claim inserted directly, bypassing the code | rejected by the database: UNIQUE constraint failed: slot_claims.slot_id |
| Time | 4.5 s |

## How it works

1. Each truck runs on its own SQLite connection in its own thread. A barrier releases all of them at once.
2. `hold_slot` takes the write lock (`BEGIN IMMEDIATE`), re-checks all 13 feasibility rules, then inserts a row in `slot_claims`, whose primary key is the slot.
3. The first truck to get the lock wins. Every later truck finds the slot claimed and is refused with fresh alternatives.
4. `confirm_booking` converts the winner's hold into the appointment and cancels its old booking, in one transaction.
5. If the code ever let a second claim through, the primary key would still refuse it (last row of the table).
