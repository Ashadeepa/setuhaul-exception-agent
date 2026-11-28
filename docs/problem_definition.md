# SetuHaul — Problem Definition Sheet and Data Audit

Deliverable 1 · updated 28 Nov 2026 · Ashadeepa · queries: [`data_audit.sql`](data_audit.sql) · probe: [`constraint_probe.py`](constraint_probe.py)

## Problem statement

How might SetuHaul let late drivers report a delay, ask questions and choose a revised dock appointment in chat, while many simultaneous requests compete for a few slots, without making an infeasible or conflicting promise?

The audit shows the problem is wider than chat. The current data already holds a historical double booking, seven bookings the truck cannot meet, two bookings on docks too light for the load, and an escalation marked done that never reached anyone. A chat layer on top of this state would repeat those errors faster.

**In scope:** one driver's conversation from first message to a confirmed, refused or escalated outcome; the capacity layer that holds, confirms and releases slots; the hand-off to a human coordinator; a test that tries to double-book a slot.

**Out of scope (from the brief):** network-wide transport optimisation, carrier selection and rates, autonomous safety decisions, customs and hazardous-material workflows, commercial penalties.

**Scale to design for:** 280–360 loads a day, 6 facilities, 32 docks, 190–240 appointments a day, 15–25 exception messages on a normal day, 20–35 in a 30-minute disruption spike, 5 coordinators per shift, no GPS. **Scale to test on:** this snapshot, with 2 facilities, 9 docks, 21 shipments and 106 slots.

| Measure | Target for this prototype | Evidence |
| --- | --- | --- |
| Conflicting or duplicate allocations | Zero | [Integrity result](integrity_result.md) |
| Options found infeasible at confirmation | Every one caught and re-offered | Re-check at hold and booking; [scenario run](scenario_run.md) |
| No-slot cases escalated correctly | Every one, with a complete hand-off record | Hand-off record in the [decision register](decision_register.md), decision 10 |
| Driver clarification turns | Only for facts the backend does not hold | Questions per conversation in the [scenario run](scenario_run.md) |
| Priority-policy violations | Zero against the stated policy | [Scenario run](scenario_run.md) |

## Stakeholders

No single party knows the full answer. The driver knows where the truck is and what else they must do today; the backend knows everything else, so the agent asks only for the first and looks up the second.

| Party | What they hold | What they need during an exception | Source in the data |
| --- | --- | --- | --- |
| Driver | Real position, repair status, next pickup, latest finish time | A clear answer fast; no promise that later breaks | `chat_messages`, `eta_updates` |
| Warehouse coordinator (CON001, Jaipur) | Dock plan, labour, confirmation authority | Requests with all facts attached; no slot taken without consent | `operational_messages`, `appointments` |
| Gate supervisor (CON002) | Who is physically in the yard and in which dock | A queue that matches the yard | `facility_checkins` |
| Shift manager (CON003) | Escalations, overrides, after-hours starts | A complete hand-off record, sent to someone who will read it | `operational_messages` |
| Operations coordinators (5 per shift) | Judgement on priority, disputes, safety | Only the cases code cannot settle, with the evidence | Not modelled |
| Carrier dispatch | Driver and truck assignments | Notice when a plan is infeasible | `carriers`, `shipments` |
| Customer at the destination | Stock expectations, priority | Correct arrival time; priority respected | `shipments.priority_code` |

## Facts, estimates, assumptions and unknowns

### Facts (proved by query)

- Jaipur has 6 docks: 4 standard (D1, D3 at 20,000 kg; D2, D4 at 25,000 kg), 1 reefer (D5), 1 heavy (D6, 35,000 kg, 90-minute slots).
- Only D5 can take temperature-controlled loads at Jaipur (RULE003). Loads over 25,000 kg must use D6 (RULE004).
- D3 is broken from 09:15 to 13:00 (DEVT001). D5 is under maintenance from 18:00 to 22:00 (DEVT002).
- The database stops two active bookings on one slot and two current active bookings for one shipment. It stops nothing else (see "What the uniqueness rules do not cover").
- Driver ETAs are declarations, not tracking: all 12 `eta_updates` rows are `DRIVER_DECLARED`; there is no GPS.
- SHP1002 is still unloading on D2 after its slot ended at 09:00.
- Three trucks are in the Jaipur yard: SHP1003 (early), SHP1005 (dock failed), SHP1004 (arrived 09:25).

### Estimates (someone's word, may be wrong)

- Every `declared_eta_ts`. Two are marked LOW confidence: SHP1013 ("late by one hour") and SHP1017 ("between 12:30 and 13:00").
- `expected_unload_min` per shipment (45–90 minutes). SHP1002 shows it can run over.
- Driver constraints, such as SHP1012's "leave before 1:30", until the driver confirms what the time means.

### Assumptions (our choices; all now applied in the prototype, to confirm with the client)

- **As-of time:** 10:15 on 4 Aug for the morning cases and 16:30 for the reefer case. Rows stamped later are hidden (A01, A02). *Applied: simulated clock; APT1018's 12:35 no-show undone at 10:15.*
- **Dock weight:** `max_vehicle_weight_kg` is compared with load weight. If it means gross vehicle weight, more bookings fail.
- **Last-start rule:** a start at exactly 21:00 is allowed; anything later needs manual approval (RULE005 says "after 21:00"). *Applied: later slots are shown as approval-only and cannot be held.*
- **Grace period:** a truck that gates in within `checkin_grace_min` of slot start keeps its slot.
- **Original-plan ETAs** carry MEDIUM confidence, not HIGH, unless confirmed. *Applied.*
- **One unload per slot:** a load longer than its slot needs the next slot on the same dock free as well. *Applied: consecutive slots are booked together.*

The open questions for the client are listed once, under "Questions for SetuHaul" below.

## Data audit

The audit found 25 issues; the 20 below change the design. Each ID matches a query in [`data_audit.sql`](data_audit.sql), which returns the rows that prove it. Rows are ordered by how badly the issue would mislead a booking decision.

| ID | Finding | Proving rows | Why it matters |
| --- | --- | --- | --- |
| F01 | Two bookings were confirmed on the same slot at the same time | SLOT-JAI-003: APT1007 and APT1012A, both active from 1 Aug 11:55 until 4 Aug 09:40 | Double booking has already happened; the integrity proof must show it cannot recur |
| D03 | Seven active bookings cannot be met: ETA plus unload ends after the slot | APT1004, 1005, 1006, 1009, 1014A, 1015A, 1017 | Missed slots stay locked as CONFIRMED or PENDING, hiding real capacity |
| D01 | Two active bookings exceed the dock weight limit | APT1014A (21,000 kg on D1, limit 20,000); APT1005 (20,500 kg on D3) | Feasibility is not checked at booking time |
| E01 | A slot overlapping the D3 breakdown is still OPEN and booked; every dock shows ACTIVE | SLOT-JAI-030 with APT1005; DEVT001 from 09:15 | Availability ignores dock events |
| E02 | A truck still unloading after its slot makes later slots unusable, but the view shows one as AVAILABLE | SHP1002 in D2 since 08:05; SLOT-JAI-017 shown AVAILABLE | Availability ignores physical occupancy |
| D02 | Four loads need longer than their 60-minute slot | APT1002 (70 min), 1005, 1009, 1014A (75 min) | Overruns are planned in; no two-slot booking exists |
| C01 | Four drivers or trucks are planned in two places at once | DRV007 on two trucks in transit; DRV006 leaves Noida 10:00 while due in Jaipur 11:20; VEH001 leaves Neemrana 08:15 while at the Jaipur gate until 08:50; VEH003 leaves Bhiwadi 08:00 while in the Jaipur yard | Some ETAs and slots are fiction; SHP1018's no-show was predictable |
| A01 | No single snapshot clock: rows span 07:10 to 16:30 | Check-ins end 09:30; THR005 at 16:24; APT1018 NO_SHOW at 12:35 | Every scenario needs an explicit as-of time |
| A02 | Rows from later in the day leak into a morning view | APT1018 NO_SHOW (12:35) makes SLOT-JAI-019 look free at 10:15 | Options shown could use future knowledge |
| B01 | Revised ETAs with no update record are labelled original plan, HIGH confidence | SHP1002, 1009, 1010, 1011 | Confidence is invented; source is lost |
| B02 | A booking was placed on an unclear, LOW-confidence ETA while the agent's question was unanswered | APT1013A at 09:32; question at 09:19 | Booking before clarification |
| B03 | A driver constraint was stored before its meaning was confirmed | EXC002 stores 13:30 as latest acceptable | Wrong constraint drives wrong options |
| F02 | Shipments in transit or assigned with no active booking | SHP1012, SHP1016 (cancelled, not replaced), SHP1018 (no-show, still ASSIGNED), SHP1021 (never booked) | Cancel-then-rebook is not atomic |
| F03 | The replacement chain is never recorded | 0 of 20 rows set `replaced_appointment_id` | History cannot be traced |
| F05 | Pending requests never expire and the warehouse has not answered | APT1013A (email QUEUED), APT1014A (SENT, no reply) | Slots blocked indefinitely |
| G01 | Escalation marked done, but the email failed to an unknown address | OM004 FAILED to night.shift@; THR005 and EXC005 say ESCALATED | A failed hand-off looks like a successful one |
| G03 | A messaging retry opened a second thread with a different message ID | THR009 still OPEN; wa-9001 vs wa-9009 | De-duplication must use content, not message ID |
| G04 | Four drivers got no reply | THR006, THR008, THR009, THR011 | Silent threads during a spike |
| G06 | Trucks labelled LATE arrived inside the grace period | SHP1004 (+25 min), SHP1005 (+5 min), grace 30 min | Their slots were still valid |
| H01 | Slots that break the last-start rule show as AVAILABLE | Four 21:00 slots at Jaipur | Rules live in free text, not in the availability check |

Other findings in the query file: F04 (`is_current` means different things by status), G02 (vacant Gurugram night contact with no email), G05 (the ambiguous shipment in THR010 can be narrowed by gate-in time), H02 (Gurugram has a reefer dock but no reefer rule), H03 (Gurugram slots cover 09:00–18:00 of a 07:00–21:00 day).

## What the uniqueness rules do not cover

The database's two partial unique indexes stop exactly one of nine bad bookings. [`constraint_probe.py`](constraint_probe.py) tries each insert on a temporary copy of the database:

| Probe | Attempted booking | Result |
| --- | --- | --- |
| P1 | Two active bookings on one slot | Rejected by `ux_active_appointment_per_slot` |
| P2 | Active booking on a BLOCKED slot (D3 during the breakdown) | Accepted |
| P3 | 31,000 kg heavy load on a 20,000 kg standard dock | Accepted |
| P4 | Reefer load on a standard dock | Accepted |
| P5 | Active booking for a CANCELLED shipment | Accepted |
| P6 | Second CONFIRMED booking for one shipment, with `is_current = 0` | Accepted |
| P7 | Jaipur shipment booked into a Gurugram slot | Accepted |
| P8 | Same truck and driver on two docks in the same hour | Accepted |
| P9 | Booking after the 21:00 last-start rule | Accepted |

Three more gaps sit outside the table altogether. A held or offered slot is not an appointment row, so nothing stops two holds on one slot. A load that overruns into the next slot is invisible. A pending request has no expiry field.

The conclusion for decision 13: code decides whether a slot fits, and the database guarantees one active booking per slot. The integrity proof tests both.

## What the snapshot cannot tell us

The snapshot shows one day at two facilities, frozen at several different moments. It cannot answer these, so the design must not depend on them:

- **How the day unfolds.** There is no event log, only the latest state per row. We cannot replay the order in which bookings, cancellations and messages actually happened.
- **Real unload times.** Only SHP1001 finished (42 minutes against 50 planned). One sample is not a distribution.
- **How reliable driver ETAs are.** No shipment has both a declared ETA and a gate-in that confirms or refutes it, except SHP1004 (declared 09:20, arrived 09:25).
- **Load at full scale.** 21 shipments and 12 threads cannot show behaviour at 20–35 messages in 30 minutes across 6 facilities.
- **Labour.** Dock capacity is modelled; unloading crews are not, though the brief lists labour as a broken promise.
- **Warehouse response times.** No pending request has a reply, so we cannot set an expiry from evidence.
- **Gurugram operations.** It has 27 slots, one shipment and no bookings: too little to test anything beyond keeping its schedule separate.

### Questions for SetuHaul

1. What is the priority policy when a CRITICAL load in transit and a NORMAL truck already in the yard want the same dock?
2. How long may a slot be held for a driver who is deciding, and how long may a warehouse take to confirm?
3. Who receives escalations at Jaipur at night, and on which channel?
4. Does `max_vehicle_weight_kg` mean load weight or gross vehicle weight?
5. Is a start at exactly 21:00 allowed without approval?
6. Can a driver's next pickup override the dock plan, or is it advisory?
7. Who fixes driver and truck plans that are physically impossible (C01), and should the agent flag them?

## Implications for the design (all implemented)

Every booking decision must be made by code against a clean, time-bounded view of the data, never by the model and never from the raw views.

| Finding | Design response | Brief decision |
| --- | --- | --- |
| A01, A02 | Every tool call takes an `as_of` time and ignores rows stamped after it | 3, 5 |
| B01, B02, B03 | ETA carries source and confidence; no options until the ETA and driver constraints are confirmed | 1, 3 |
| D01, D02, H01, P2–P4, P9 | One feasibility function checks dock type, weight, reefer, dock events, unload length (consecutive slots) and the last-start rule | 4 |
| E01, E02, D03 | Availability is recomputed from dock events, overruns and missed bookings, not read from `v_slot_availability` | 4, 5 |
| F01, P1 | Booking is a single conditional write inside one transaction; the unique index is the backstop | 6, 13 |
| F02, F03, P6 | Rebooking cancels the old and creates the new appointment in one transaction, with `replaced_appointment_id` set | 6, 9 |
| F05 | Holds carry an expiry; expired holds release automatically | 5, 6 |
| G03 | De-duplicate on driver and message content within a time window, not only on message ID | 9 |
| G05 | Resolve the shipment from backend facts first, then confirm with the driver in one question | 2 |
| G01, G02 | An escalation counts as done only when a known contact acknowledges it; unreachable contacts are skipped | 10, 12 |
| C01 | Flag impossible driver or truck plans to operations; do not offer slots based on them | 12 |
| G04 | Every driver message gets a reply in the same turn | 1 |
