# SetuHaul driver-exception assistant: client readout

For: Head of Operations and the Jaipur warehouse planner · 28 Nov 2026 · Ashadeepa

## What it does

When a driver is running late, they message the assistant instead of phoning the warehouse. It asks only what it cannot look up (usually a firm arrival time), shows the dock slots their truck can actually use, holds the one they pick for 5 minutes, and books it when they say yes. Their old slot is released at the same moment. Anything it cannot settle safely goes to a named person with the full story attached.

## The rules it follows

1. **It never double-books.** Two drivers can see the same free slot, but only the first to pick it gets it. The second is told at once and offered the next free slots. In testing, 350 competing requests produced 50 bookings and no double bookings.
2. **First come, first served.** A priority load is never moved ahead of a truck that already has a booking. If a critical or high-priority load would wait more than an hour, the assistant offers to pass it to you to decide.
3. **An early truck does not jump the queue.**
4. **Reefer and heavy docks are kept for loads that need them.** Standard loads are not offered D5 or D6.
5. **It checks every dock rule.** Dock type, weight limit, breakdowns, maintenance, trucks still unloading, unload time, the driver's own deadline, and the 21:00 last start. It checks these again when a slot is booked, not only when it is shown.
6. **A person decides:** safety incidents (the driver is also told to call 112), loads with no possible slot tonight, starts after 21:00, priority conflicts, and data that contradicts itself.

## What it found in your current data

- **One slot (D1, 10:00 on 4 August) was double-booked** from 1 August until one booking was cancelled on the morning of 4 August.
- **Seven confirmed bookings can no longer be met**, but still block their slots.
- **Two bookings exceed the dock's weight limit** (D1 and D3 take 20,000 kg).
- **A broken dock (D3) is still taking bookings.**
- **One escalation was marked done although its email failed.** It went to an address that is not on your contact list, and there is no night contact at Jaipur.
- **Four drivers are planned on two trucks or in two places at once.**

## Limits today

- It is a prototype running on a copy of 4 August's data, not connected to your live systems.
- It plans one driver at a time. It does not re-plan the whole facility's day.
- Arrival times are the driver's word. There is no GPS.
- Unloading crews are not modelled, only docks.
- An escalation is recorded and shown on a panel for your team. It does not yet send email or WhatsApp.

## Decisions we need from you

1. **Priority:** should a critical load in transit ever take a slot from a normal truck already in the yard? If so, who approves?
2. **Hold time:** is 5 minutes right for a driver deciding at the roadside?
3. **Night cover:** who receives escalations at Jaipur after 21:00, and on which channel?
4. **Dock weight limits:** do they mean load weight or the whole vehicle? If the whole vehicle, more loads move to D2, D4 and D6.
5. **21:00:** may a slot start at exactly 21:00 without approval?

## Open risks

- **Wrong data in, wrong options out.** The double booking and the impossible truck plans need fixing at the source.
- **Language model errors.** Every slot, booking and "I've told operations" the assistant mentions is checked against the system before the driver sees it. Its wording can still be unclear, which the trial will show.
- **Busy evenings.** With the only reefer dock in maintenance from 18:00, reefer loads arriving late will escalate every time until that schedule changes.

**Suggested next step:** a two-week trial at Jaipur with real drivers on the day shift, measuring calls avoided, driver waiting time and how often your team is pulled in.
