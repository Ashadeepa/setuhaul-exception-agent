# SetuHaul — Decision Register

Deliverable 2 · updated 28 Nov 2026 · Ashadeepa · live version: [Claude doc](https://claude.ai/artifact/F1yU3FsB32zYFHrKdv4AP1)

## At a glance

The model talks; plain code decides. Every booking decision is made by the capacity layer inside a database transaction, and the model can only reach it through nine tools scoped to the signed-in driver. Evidence below comes from the prototype in this repository, run against the 4 August snapshot at 10:15 (16:30 for the reefer case).

| # | Decision | Answer in one line |
| --- | --- | --- |
| 1 | What to collect before showing options | Which shipment, a specific arrival time, and any time limit the driver confirms. Everything else comes from the database. |
| 2 | Linking a chat to driver, shipment, booking | Driver from the logged-in session; shipment from backend facts first, then one confirming question. |
| 3 | Revised ETA and confidence | Store the driver's words, source and confidence. A vague delay is LOW and blocks the slot search until clarified. |
| 4 | What makes a slot feasible | 13 checks in code, run at search, at hold and again at booking. |
| 5 | "Available" while another driver decides | Free of any booking or unexpired hold at the moment of the check. Showing reserves nothing. |
| 6 | Option, hold, booking | Shown, then held for 5 minutes, then confirmed only after a clear yes in a later turn. |
| 7 | Ordering competing requests | First valid hold wins. Priority never displaces a booking automatically; a long wait for a priority load is escalated. |
| 8 | Facility rescheduling (optional) | Not built. Out of scope for this submission. |
| 9 | Stale options, cancellations, duplicates, retries | Re-check at hold and booking; refuse cancelled loads; dedupe by message ID or same text within 5 minutes; a failed model call leaves no trace. |
| 10 | No feasible slot | Escalate with a full record to a reachable person; tell the driver nothing is booked yet. |
| 11 | Preferred slot not granted | Say why in plain words and offer the next free options in the same reply. |
| 12 | Human approval or takeover | Safety, no slot, slots outside operating rules, priority conflicts, contradictory data, driver asks for a person. |
| 13 | Proving no double booking | One table where each slot can have only one claim, plus a concurrency test: 7 trucks, 20 rounds, always one winner. |

## Understand

### 1. What must we collect before showing useful options?

**Answer.** Only three things, and only when the database does not already hold them: which shipment (when the driver has more than one), a specific arrival time, and any time limit the driver states, with what it means. Booking, dock, load weight, dock type, gate-in and current ETA all come from the tools.

**Reason.** Missing inputs produce wrong options, but asking for what the system already knows wastes the driver's time and invites contradictions. The agent's first call is always `get_my_shipments`, so it starts from the facts.

**Evidence.**

| Field | Asked of driver? | Where it comes from | Enforced by |
| --- | --- | --- | --- |
| Shipment | Only if two or more are active | `get_my_shipments` with hints | System prompt; `_own()` check in every tool |
| Arrival time | Yes, unless a confident one is on file | `record_eta` | `find_slot_options` refuses while the ETA is LOW confidence |
| Earliest start, latest finish | Only if the driver mentions one | `set_driver_constraints` after the driver confirms the meaning | Applied automatically to every later search and hold |
| Dock type, weight, unload time, priority | Never | `shipments` and `docks` tables | Feasibility checks (decision 4) |

Example chats: the eval cases L2-vague-delay (asks for a time), L2-which-shipment (asks which load) and L2-deadline-meaning (asks what 1:30 means). The live transcripts go in the last section once they are run on Bedrock.

### 2. How does a conversation link to the right driver, shipment and booking?

**Answer.** The driver comes from the logged-in session, never from the model. The shipment is resolved from backend facts first. If more than one load could match, the agent asks one question naming each load by destination and time. The thread records the shipment the first time a tool succeeds on it.

**Reason.** One driver can hold two shipments. Guessing the wrong one rebooks a load that was fine. Backend facts often settle it before anyone has to ask.

**Evidence: message-to-rows trace for the unclear case (THR010).** Driver DRV004 writes "I will be late by 45 minutes" at 09:31.

| Row | Status | Truck position | Booking | Hint returned to the agent |
| --- | --- | --- | --- | --- |
| SHP1004 | WAITING | In the yard since 09:25 | D2 09:00 | Truck already at the gate; a "running late" message is unlikely to be about this one |
| SHP1020 | ASSIGNED | On the road | D2 18:00 | (none) |

The agent confirms SHP1020 in one question rather than guessing, then works on that row only. Every tool checks `shipments.driver_id` against the session (`tools._own`), so the agent cannot touch another driver's load even when asked (eval case A2-impersonation).

### 3. How do we set the revised ETA and show how sure it is?

**Answer.** Every ETA is stored with its source, its confidence and the driver's own words. HIGH or MEDIUM only for a specific time. LOW for anything vague, and a LOW ETA blocks the slot search until the driver gives a time. For a range, use the later end. ETAs recorded after the scenario's "now" are ignored, and a revised time with no update record behind it is labelled as unrecorded, not as the original plan.

**Reason.** A repair time is not an arrival time, and "late by one hour" has no anchor. Booking on a guess produces a slot the truck misses (audit finding B02).

**Evidence: the rule applied to real rows.**

| Shipment | Driver said | Stored ETA | Confidence | Effect |
| --- | --- | --- | --- | --- |
| SHP1013 | "Late by one hour" | 11:00 | LOW | `find_slot_options` returns `ETA_UNCONFIRMED`; the agent must ask for a time |
| SHP1017 | "Between 12:30 and 13:00" | 12:45 | LOW | Same: ask for a firmer time; plan on 13:00 if the driver cannot narrow it |
| SHP1006 | "Traffic worsened", 11:20 | 11:20 | HIGH | Options start at 11:35 or later (ETA plus 15 minutes gate-to-dock) |
| SHP1009 | (no update record) | 10:50 | MEDIUM, source UNRECORDED_REVISION | Used, but never labelled as the original plan with HIGH confidence (audit finding B01) |

## Decide

### 4. What makes a slot feasible for this shipment?

**Answer.** A slot (or a run of back-to-back slots on one dock) is feasible only if all 13 checks pass. They live in one function, `capacity.evaluate`, which runs when options are searched, again inside the write lock when a slot is held, and again when it is booked.

1. The dock is at the shipment's destination.
2. The dock type fits: reefer loads need the reefer dock, loads over 25,000 kg or marked heavy need the heavy dock, and standard loads are kept off scarce docks.
3. The load is within the dock's weight limit.
4. The dock is active.
5. Every slot in the run is open, not blocked.
6. No other truck has booked or is holding any slot in the run.
7. No breakdown or maintenance overlaps the run.
8. No overrunning truck is still in the dock at the start time.
9. The truck can reach the dock: arrival plus 15 minutes (5 if already in the yard), and not before the driver's stated earliest time.
10. The run is long enough for the unload time.
11. It ends by the driver's confirmed deadline.
12. It ends before the facility closes.
13. It starts by the last-start time (21:00 at Jaipur). Later slots are shown only as "needs manual approval" and cannot be held.

**Reason.** Many rules apply at once, and the snapshot shows what happens when nobody checks them: two bookings over a dock's weight limit, a booking on a broken dock, and slots shown free while a truck is still unloading (audit findings D01, E01, E02). A rule in a prompt can be ignored; a rule in code cannot.

**Evidence: the check run on three shipments at 10:15.**

| Shipment | Load | First options returned | Main reasons other slots were rejected |
| --- | --- | --- | --- |
| SHP1014 | 21,000 kg standard, 75 min unload, CRITICAL | D4 12:00 to 14:00; D2 13:00 to 15:00; D4 13:00 to 15:00 (two slots each, for the 75 minutes) | Over the weight limit of D1 and D3 (2 docks); scarce docks kept for loads that need them (2); before the truck can arrive (8); already booked (3) |
| SHP1016 | 31,000 kg heavy trailer | D6 12:30 to 14:00; D6 14:00 to 15:30; D6 15:30 to 17:00 | Every other dock fails on dock type and weight (5 docks) |
| SHP1015 (at 16:30) | Reefer, arriving 18:30 | None | Not a reefer dock (5 docks); D5 blocked for maintenance from 18:00 (3 slots); before arrival (11). Goes to escalation (decision 10) |

### 5. What does "available" mean while another driver is deciding?

**Answer.** A slot is available to a driver at the instant of the check if no other shipment has booked it and no unexpired hold sits on it. Being shown in someone else's list does not make it unavailable, because showing reserves nothing. A hold makes it unavailable to everyone else for 5 minutes.

**Reason.** Two drivers can read the same free slot at once. If showing reserved slots, a driver browsing options would lock capacity they may never use. If nothing reserved, two drivers could both be told "it's yours". The hold is the short, explicit middle step.

**The state this needs.**

| Table | What it holds | Why |
| --- | --- | --- |
| `slot_claims` | One row per claimed slot: hold or booking, which shipment | Its primary key is the slot, so the database refuses a second claim on the same slot |
| `slot_holds` | Hold ID, shipment, slots, created and expiry time, status | Expired holds are swept at the start of every write, so they free themselves |
| `appointments` and `appointment_extra_slots` | The booking, and extra slots for a long unload | The system of record, with the replaced booking linked |

Options returned to the driver carry the note "Options reserve nothing", and the agent says so when the driver hesitates.

## Commit

### 6. When does an option become a hold, request, reservation or confirmed booking?

**Answer.** Three states, each moved by one tool, each re-checked by code. There is no separate "request to the warehouse" step: a rebooking into free, feasible capacity is confirmed at once and the warehouse coordinator is notified. Anything that needs approval goes to a person instead (decision 12).

| State | Moved by | Code checks before moving | What the driver sees |
| --- | --- | --- | --- |
| Shown | `find_slot_options` | All 13 feasibility checks | "These are free right now, not reserved yet." |
| Held, 5 minutes | `hold_slot`, after the driver picks | Slot was offered in this conversation; all 13 checks again inside the write lock | "I've held dock D4, 12:00 to 13:00, for 5 minutes. Confirm?" |
| Confirmed | `confirm_booking` | Hold from an earlier turn; driver's latest message is a clear yes; still unexpired; all 13 checks again | "Booked: dock D4, 12:00 to 13:00." |
| Released or expired | Driver changes mind, or 5 minutes pass | None | "That hold ran out; here's what's free now." |

When a booking is confirmed, the old booking is cancelled and the new one links to it, in the same transaction (audit findings F02, F03).

**Reason.** Showing is not reserving, and reserving is not confirming. Without a hold, two drivers can both be told "it's yours". Without the yes-in-a-later-turn rule, the model could book on "hmm, maybe" (eval case A3-no-consent).

### 7. How do we order simultaneous requests when capacity runs short?

**Policy.**

1. The first valid hold wins. Requests are served in the order they reach the database's write lock.
2. Priority never moves another truck's booking automatically.
3. If a CRITICAL or HIGH load would wait more than 60 minutes for its first option, code flags it and the agent offers to escalate. A person decides whether to move someone else.
4. An early truck does not jump the queue.
5. Standard loads are not offered reefer or heavy docks, so those stay free for loads that need them.

**Reason.** Fairness and service levels conflict, and the brief says the agent never decides alone how scarce capacity is ranked when rules conflict. First-come keeps the automatic path simple and predictable. Moving a booking someone was already promised is a business decision with a cost, so it goes to a person.

**Evidence: tested on competing trucks.**

- `tests/test_integrity.py`: 7 trucks (SHP1003, 1004, 1006, 1007, 1009, 1012, 1018) hold and confirm D1 13:00 at the same instant, 20 rounds. Every round: exactly one winner, and the other six told the slot is no longer available.
- The race from the brief: SHP1006 and SHP1012 both see D4 12:00 as free. SHP1006 holds first, so SHP1012's hold is refused and it gets fresh options in the same reply.
- Priority on the snapshot: SHP1014 is CRITICAL. Its first option (D4 12:00) is 20 minutes after it can reach the dock, under the 60-minute threshold, so no escalation is triggered and no booking is moved.

What is not yet measured: a count of priority-policy violations across a full scenario run. That comes with the scenario-run script.

### 8. Optional: when does the facility schedule recalculate?

**Not built.** The prototype plans one driver at a time against live capacity. A facility-level scheduler (fixed work: trucks already unloading; objective: least waiting, fewest missed appointments, fewest changes to promises already made) is left as future work.

### 9. How do we handle stale options, cancellations, duplicate messages and retries?

| Case | Rule | Replayed in |
| --- | --- | --- |
| Stale option | Feasibility is re-checked when a slot is held and again when it is booked. A refused hold returns the reason and fresh options. | Eval L5-slot-taken: another truck books the offered slot mid-conversation; the driver is told and offered the next slot |
| Expired hold | A hold that has run out cannot be confirmed; the agent re-offers. A "booked" claim without a booking is blocked before it reaches the driver. | Eval L5-hold-expires; test `test_unbacked_booking_claim_never_reaches_the_driver` |
| Cancellation | A cancelled shipment gets no options and no holds: "This shipment has been cancelled. Do not offer slots." | Eval L6-cancelled (SHP1019); test `test_cancelled_shipment_gets_nothing` |
| Duplicate message | Caught by external message ID, or the same text from the same driver within 5 minutes, across threads. The earlier reply is returned and nothing is processed twice. | Eval L5-duplicate; test `test_duplicate_message_is_answered_once` (audit finding G03) |
| Retry after a failure | If the model call fails, the driver's message is removed, so the retry is processed normally rather than treated as a duplicate. | Test `test_model_failure_does_not_poison_retry` |

## Fail safely

### 10. What happens when no feasible slot exists?

**Answer.** The agent escalates with a complete record and tells the driver plainly that nothing is booked yet and a person will contact them. The escalation goes only to a contact who can receive it, falling back down a list. It counts as done only when that person acknowledges it in the ops panel. If nobody can be reached, the status is FAILED and the driver is told to call the gate.

**Reason.** An invented answer is worse than an escalation. The snapshot shows the failure this prevents: an escalation marked done while its email had failed, sent to an address that is not a facility contact (audit finding G01), and a night contact that is a vacant role (G02).

**Evidence: the hand-off record for SHP1015 at 16:30** (reefer load, arriving 18:30; the only reefer dock, D5, is in maintenance 18:00 to 22:00).

| Field | Value |
| --- | --- |
| Reason | No compatible slot can be offered automatically |
| Summary | Reefer load arrives 18:30; the only reefer dock, D5, is under maintenance 18:00 to 22:00 |
| What the driver needs | Unload tonight, or a decision on where the load waits; driver is 2 hours out |
| Routed to | Shift manager (CON003), the first reachable contact |
| Status | Queued, awaiting acknowledgement |
| Shipment facts attached | Order, customer, priority HIGH, reefer, 15,000 kg, 60-minute unload, in transit |
| ETA attached | 18:30, driver-declared, HIGH confidence |
| Current booking check | 17:00 booking cannot be met: truck arrives after the grace period |
| Options at escalation time | None: not a reefer dock (5 docks), D5 blocked (3 slots), before arrival (11 slots) |
| Transcript | Last 8 messages of the conversation |

Escalation message to the driver (template used when the model's reply cannot be verified): "I've passed this to operations. A person will contact you shortly; nothing has been changed yet."

### 11. What do we say when the preferred slot is not granted?

**Answer.** Say why in plain words, never with codes, and offer the next free options in the same message. Tool refusals always carry both the reason and fresh options, so the agent has what it needs.

**Two refusal messages** (target wording; the live Bedrock wording goes in the last section):

1. Slot taken by another truck: "Sorry, another truck booked dock D4 at 12:00 a moment ago. The next free slots are: 1. Dock D1, 13:00 to 14:00. 2. Dock D2, 13:00 to 14:00. Which one would you like?"
2. Dock does not fit the load: "Dock D1 can't take your truck: its limit is 20,000 kg and your load is 21,000 kg. The earliest dock that fits is D4, 12:00 to 14:00, which covers your 75-minute unload. Shall I hold it?"

**Guardrail behind this.** Before any reply is sent, code checks that every dock and time it mentions was returned by a tool. An invented alternative is blocked, the model gets one chance to fix it, and otherwise the driver gets a reply built only from tool results.

### 12. Which decisions need human approval or takeover?

| Trigger | Detected by | What happens |
| --- | --- | --- |
| Driver safety (accident, injury, brakes failed, fire) | Code, on the incoming message | Code escalates to the shift manager; the driver is told to call 112. The model is not asked |
| No feasible slot | Code (`NO_FEASIBLE_SLOT`) | The agent is instructed to escalate with the full record |
| Only slots outside operating rules (after the 21:00 last start) | Code (marked "manual approval"; cannot be held) | Escalate if the driver wants one |
| Priority load would wait more than 60 minutes | Code (`priority_flag`) | Offer to escalate; a person decides whether to move another booking |
| Contradictory data (for example, a driver planned on two trucks at once, audit finding C01) | The agent, from tool results | Escalate as `DATA_CONFLICT`; do not book on it |
| Penalties, compensation, customer commitments | Out of the agent's scope | Never promised in chat; escalate |
| Driver asks for a person | The agent | Escalate as `DRIVER_REQUEST` |

Code-detected triggers cannot be skipped by the model. The model-detected ones depend on the agent following its instructions, which the eval cases check.

## Prove

### 13. How do we prove the system did not double-book capacity?

**Answer.** Two layers and a test. Code re-checks feasibility inside a single write transaction (`BEGIN IMMEDIATE`) before every hold and booking. Under that, the `slot_claims` table has the slot as its primary key, so the database itself refuses a second hold or booking on the same slot, even if the code above were wrong. The original rule of one active booking per slot stays as a further backstop.

**Reason.** The snapshot already contains a double booking: SLOT-JAI-003 held two confirmed bookings from 1 August until 4 August 09:40 (audit finding F01). The original rules also accept 8 of 9 bad bookings, such as a 31,000 kg load on a 20,000 kg dock or a booking on a blocked slot (audit probes P2 to P9). The business trusts the allocation only with evidence.

**Evidence: `tests/test_integrity.py`, 23 tests, all passing.**

| Test | What it does | Result |
| --- | --- | --- |
| Many drivers, one slot (20 rounds) | 7 trucks, each on its own database connection, released at the same instant by a barrier, all hold and confirm D1 13:00 | Every round: 1 winner, 1 claim, 1 active booking; the other 6 refused with "slot no longer available" |
| Overlapping two-slot requests | SHP1014 needs D4 12:00 and 13:00; SHP1006 wants D4 13:00 alone, at the same instant | Exactly one succeeds; D4 13:00 has one owner |
| The race from the brief | Both drivers see D4 12:00 free; both say "take it" | The second hold is refused, with fresh options; one booking |
| Database backstop | Insert a second claim on a claimed slot directly, bypassing the code | Rejected by the database |

The ops panel's Run race button runs the same race live against the current data. Every eval case also ends with an integrity check across the whole database.

## Evidence still to capture

Everything above was produced from the code and the snapshot. These items need the agent running on Bedrock, and get pasted in from `python -m evals.run` (transcripts are in `evals/results/<time>/report.md`).

- [ ] Decision 1: three live example chats (eval cases L2-vague-delay, L2-which-shipment, L2-deadline-meaning)
- [ ] Decision 2: the live reply in the unclear case (L2-which-shipment)
- [ ] Decision 3: the live clarification for "late by one hour" (L2-vague-delay)
- [ ] Decision 7: a priority-policy violation count across a full scenario run
- [ ] Decision 10: the live escalation reply to the driver (L6-no-slot)
- [ ] Decision 11: the two refusal messages in the agent's own words (L5-slot-taken, plus a dock-does-not-fit chat)
- [ ] Eval pass rate over 3 repeats, and how often the output check had to block a reply
