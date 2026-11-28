# Scenario run: scripted agent (no model), real tools and database

Generated 28 Nov 2026 09:41 IST by `python -m scripts.scenario_run`. One shared database; drivers interleaved.

## Measures (brief, page 9)

| Measure | Result |
| --- | --- |
| Conversations / driver turns | 4 / 14 |
| Outcomes | DRV013: rebooked, DRV006: rebooked, DRV012: rebooked, DRV015: escalated |
| Share resolved without manual takeover | 3/4 |
| Conflicting or duplicate allocations | 0 |
| Options found infeasible when picked (caught by re-check) | 2 |
| No-slot escalations handled with a complete, acknowledged record | 1/1 |
| Average planned driver wait after rescheduling (arrival + 15 min to slot start) | 61.7 min |
| Warehouse slot utilisation, Jaipur 11:00-18:00 | 10/38 usable Jaipur slots booked |
| Priority-policy violations (other trucks' bookings moved) | 0 |
| Clarification questions per conversation | 2.5 |
| Guardrail interventions | 0 |
| Elapsed (whole run) | 0.1 s |

## Transcript

**10:15. Morning on the Jaipur schedule: D3 broken until 13:00, D2 still occupied by an overrunning truck.**

**10:15 DRV013** (1: vague delay): I am late by one hour.
- `get_my_shipments` → ok

> Thanks for telling me. What time do you now expect to reach Jaipur DC?

**10:15 DRV013** (1: answers the clarifying question): Around 11:40, the truck is moving now.
- `record_eta` → ok
- `find_slot_options` → OPTIONS_FOUND

> Free right now (not reserved yet):  
> 1. Dock D4, 12:00 to 13:00  
> 2. Dock D1, 13:00 to 14:00  
> 3. Dock D2, 13:00 to 14:00  
> Which one would you like?

**10:15 DRV006** (2, 3: asks for later options): Jaipur load. Traffic after Shahpura, reaching 11:20. Any slot after 12?
- `get_my_shipments` → ok
- `find_slot_options` → OPTIONS_FOUND

> Free right now (not reserved yet):  
> 1. Dock D4, 12:00 to 13:00  
> 2. Dock D1, 13:00 to 14:00  
> 3. Dock D2, 13:00 to 14:00  
> Which one would you like?

**10:15 DRV012** (3: second request on the same schedule): Tyre repaired, I can reach 11:10. What slots are free?
- `record_eta` → ok
- `find_slot_options` → OPTIONS_FOUND

> Free right now (not reserved yet):  
> 1. Dock D4, 12:00 to 13:00  
> 2. Dock D1, 13:00 to 14:00  
> 3. Dock D2, 13:00 to 14:00  
> Which one would you like?

**10:15 DRV006** (2: compares with later options): Anything later in the afternoon, after 14:00?
- `find_slot_options` → OPTIONS_FOUND

> Free right now (not reserved yet):  
> 1. Dock D1, 14:00 to 15:00  
> 2. Dock D2, 14:00 to 15:00  
> 3. Dock D3, 14:00 to 15:00  
> Which one would you like?

**10:15 DRV012** (4: picks D4 12:00): First one please.
- `hold_slot` → H-789A804B

> I've held dock D4, 12:00 to 13:00, for 5 minutes. Shall I book it?

**10:15 DRV006** (4, 5: picks the same slot a moment later): OK, the 12:00 one then.
- `hold_slot` → SLOT_NO_LONGER_AVAILABLE

> Sorry, another truck has just taken that slot. Free right now (not reserved yet):  
> 1. Dock D1, 13:00 to 14:00  
> 2. Dock D2, 13:00 to 14:00  
> 3. Dock D3, 13:00 to 14:00  
> Which one would you like?

**10:15 DRV006** (5: picks from the fresh options): Fine, the first of those.
- `hold_slot` → H-621E0AA5

> I've held dock D1, 13:00 to 14:00, for 5 minutes. Shall I book it?

**10:15 DRV012** (4: confirms): yes
- `confirm_booking` → APT-C0001

> Booked: dock D4, 12:00 to 13:00. Your earlier slot is cancelled. Please report to the gate on arrival.

**10:15 DRV006** (confirms the alternative): yes, book it
- `confirm_booking` → APT-C0002

> Booked: dock D1, 13:00 to 14:00. Your earlier slot is cancelled. Please report to the gate on arrival.

**10:15 DRV013** (5: its first option has gone too): The first one please.
- `hold_slot` → SLOT_NO_LONGER_AVAILABLE

> Sorry, another truck has just taken that slot. Free right now (not reserved yet):  
> 1. Dock D2, 13:00 to 14:00  
> 2. Dock D3, 13:00 to 14:00  
> 3. Dock D4, 13:00 to 14:00  
> Which one would you like?

**10:15 DRV013** (picks from fresh options): The first one of those.
- `hold_slot` → H-A800A53C

> I've held dock D2, 13:00 to 14:00, for 5 minutes. Shall I book it?

**10:15 DRV013** (confirms): yes
- `confirm_booking` → APT-C0003

> Booked: dock D2, 13:00 to 14:00. Your earlier slot is cancelled. Please report to the gate on arrival.

**16:30. Evening.**

**16:30 DRV015** (6: no feasible slot): Evening traffic. ETA 6:30. Can the reefer unload tonight?
- `find_slot_options` → NO_FEASIBLE_SLOT
- `escalate_to_operations` → QUEUED_AWAITING_ACKNOWLEDGEMENT

> No dock that can take your load is free tonight: the only reefer dock is under maintenance from 18:00. I've passed this to the shift manager, who will call you. Nothing is booked yet.

**Shift manager acknowledges the escalation in the ops panel.**
