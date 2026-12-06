# 15-minute demo script

Run `make run` (or it's already running at http://localhost:8000). Click **Reset data** in the
top-right before you start, and again between rehearsals, so every run begins from the same
10:15, 4 August 2026 snapshot.

## 0:00–1:30 — The problem (talk, no screen needed yet)

Say: "Drivers message SetuHaul when they run late. Today that's handled by phone and spreadsheet,
and the data already shows the cost: a historical double booking, seven bookings the truck can't
meet, loads on docks too light for their weight, and no single clock — so a 12:35 no-show can
leak into what looks like a free 10:15 slot."

Optional: show the **cover** and **problem** slides from the deck (`setuhaul_deck.pdf` or the
Artifact link) for 30 seconds instead of just talking.

## 1:30–3:00 — The one design rule + architecture

Say: "The model talks, code decides. The agent reads messy messages and asks what's missing, but
whether a slot fits, who gets it, and what's booked is decided only inside a database
transaction. The model never invents availability."

Show the **architecture** slide (application) briefly: chat → agent tool-use loop → capacity
layer → SQLite, with guardrails wrapping every step and escalation as the fallback.

## 3:00–7:00 — Live chat demo (the main event)

In the **Driver chat** panel:

1. Pick **DRV006 · Jaipur load**, click **New conversation**.
2. Type: `Jaipur load. Traffic after Shahpura. Reaching around 11:20. Any slot after 12?`
   — point out it calls `get_my_shipments` then `find_slot_options`, and lists real options.
3. Type: `The first one please.` — it holds the slot (5-minute hold), point out the dock board
   on the right highlights it.
4. Type: `yes, book it` — confirmed. Point out the **Decision log** at the bottom now shows
   `hold_slot` → `confirm_booking`, and the old booking was cancelled and linked.

Talking point while this runs: "Every tool call you see in grey is real — the model never sees
raw availability, it only learns about slots through these tool results."

## 7:00–9:30 — Integrity proof (the race)

Scroll to **Integrity check: many drivers, one slot**.

1. Pick a slot (e.g. `D1 13:00`), click **Run race**.
2. Point out the result: N trucks competed, exactly 1 won, the rest refused with
   `SLOT_NO_LONGER_AVAILABLE` and fresh alternatives.

Say: "This is the same thing the integrity proof deliverable does at scale — 350 competing
requests across 50 rounds, 0 double bookings, because a write lock plus a unique-slot primary key
means the first valid hold always wins."

## 9:30–12:00 — Facility replan (the optional scheduling tool)

This needs one setup message first, so the tool has something real to catch. Start a **new
conversation** with **DRV013**, and type:

`I am on SHP1013. I will reach Jaipur DC at exactly 13:00, confirmed with my dispatcher.`

The agent records the new ETA and offers slots from 14:00 — but **don't** pick one. Just stop
there. This is deliberate: SHP1013 still has its *old* 11:00 booking, which it can no longer
reach, and the driver never asked to rebook. Nobody's watching this one slip through the cracks —
that's exactly what the facility tool is for.

Scroll to **Facility replan**:

1. Click **Suggest replan** — point at SHP1013 in the list: "Its own slot isn't reachable anymore,
   even though nobody asked to fix it. The tool looked across every truck at this facility — not
   just one driver — and found it a new dock and time, using the Hungarian algorithm, not just
   pairwise swaps. Still read-only — nothing's booked yet."
2. Click **Apply replan** — point out the moves actually happen (dock board updates, decision log
   shows `facility_replan_move` entries for SHP1013), and that the chat agent is never given this
   as a tool — only a person triggers it from here.

(Rehearsed and verified: this exact sequence — reset, DRV013 message above, Suggest, Apply — reliably moves 2 trucks with no failures.)

## 12:00–13:30 — Escalation (no feasible slot)

Click **+15 min** until the clock reaches ~16:30 (or just narrate it, no need to click through
all of it live). Switch to **DRV015**, new conversation:

`Evening traffic. ETA 6:30. Can the reefer unload tonight?`

Point out: no slot is offered, the reply plainly says why (reefer dock in maintenance), and an
entry appears under **Escalations**. Click **Acknowledge** to show the handoff is complete, not
silently dropped.

## 13:30–14:30 — What backs this up (don't demo live, just say it)

- 107 tests, no AWS or network needed — a scripted model stands in for the real one.
- `docs/full_demo_transcript.md` — all 17 use cases (the brief's ladder + 5 adversarial: injection,
  impersonation, no-consent, safety, data-fishing) run live against the real model, 17/17 passing.
- Deployed to AWS ECS Express Mode with one command (`make deploy`); torn down with
  `make teardown` when not in use.

## 14:30–15:00 — Close

"One driver's exception is handled safely by the chat agent. The facility-wide view is a
separate, person-triggered tool. Both are backed by the same guarantee: a slot is only ever held
or booked inside one database transaction."

---

### If something goes wrong live

- **Model is slow/times out:** fall back to narrating `docs/full_demo_transcript.md` or
  `setuhaul_live_demo.mp4` (the real screen recording of this exact flow).
- **Data looks wrong:** click **Reset data**, wait ~2s, continue.
- **Totally stuck:** play `setuhaul_demo.mp4` (narrated slide explainer) instead and talk over it.
