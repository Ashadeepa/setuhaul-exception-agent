# SetuHaul Logistics: submission

**Name:** Ashadeepa Debnath

**Repo link:** https://github.com/Ashadeepa/setuhaul-exception-agent

**Live demo link (if deployed):** https://se-19792574b11348ba9b457499b4c5f1d4.ecs.us-east-1.on.aws/ (AWS ECS Express Mode, us-east-1; password-protected, password shared separately). Deployed with `make deploy`; guide in [`deploy/DEPLOY.md`](https://github.com/Ashadeepa/setuhaul-exception-agent/blob/main/deploy/DEPLOY.md).

**Stack used:** Python 3.13, FastAPI, SQLite (system of record), Amazon Bedrock (Claude, Converse API with tool use), Upstash Redis for conversation memory (optional; SQLite by default), plain HTML/JavaScript chat and ops panel, pytest. Hosting: Docker on AWS ECS Express Mode. Library versions are pinned in the README and `requirements.txt`.

## 1. Problem Definition Sheet and data audit

**Link:** https://github.com/Ashadeepa/setuhaul-exception-agent/blob/main/docs/problem_definition.md (queries: `docs/data_audit.sql`)

**Top data issue you found:** The snapshot already contains a double booking. Slot D1 10:00 on 4 August (`SLOT-JAI-003`) held two confirmed bookings (APT1007 and APT1012A) from 1 August until 09:40 on 4 August. The database's two uniqueness rules also accept 8 of 9 bad bookings tested, including a 31,000 kg load on a 20,000 kg dock and a booking on a broken dock.

## 2. Decision register

**Link:** https://github.com/Ashadeepa/setuhaul-exception-agent/blob/main/docs/decision_register.md

**How you order competing requests:** The first valid hold wins: requests are served in the order they reach the database write lock, and feasibility is re-checked inside it. Priority never moves another truck's booking automatically. If a CRITICAL or HIGH load would wait more than 60 minutes, code flags it and the case goes to a person. Early trucks do not jump the queue, and reefer and heavy docks are kept for loads that need them.

## 3. Prototype

**How to run it (one command):** `make run` (creates a virtual environment, installs pinned versions, starts http://localhost:8000). Set `BEDROCK_MODEL_ID` and `AWS_REGION` in `.env` first (copy `.env.example`). `make test` runs all 103 tests with no AWS needed.

## 4. Scenario run

**Link:** script https://github.com/Ashadeepa/setuhaul-exception-agent/blob/main/scripts/scenario_run.py · output https://github.com/Ashadeepa/setuhaul-exception-agent/blob/main/docs/scenario_run.md

Four drivers interleaved on one shared Jaipur schedule cover all six required points: a vague delay clarified, later options compared, three requests on the same schedule, two trucks competing for D4 12:00, a picked option that disappears and is re-offered, and an escalation. Measures: 0 conflicting allocations, 2 stale picks caught at hold time, 3 of 4 resolved without takeover, 1 of 1 escalations with a complete acknowledged record, 0 priority-policy violations.

**Which case escalates and why:** DRV015's reefer load (SHP1015) at 16:30. The driver now arrives at 18:30, but the only reefer dock at Jaipur, D5, is under maintenance from 18:00 to 22:00, so no slot can take the load tonight. The agent escalates to the shift manager with the shipment, ETA, booking check, options at that moment and the transcript, and tells the driver nothing is booked yet. The shift manager acknowledges it in the ops panel.

## 5. Integrity test

**Link:** https://github.com/Ashadeepa/setuhaul-exception-agent/blob/main/docs/integrity_result.md (test: `tests/test_integrity.py`)

**Result:** 350 competing requests sent (7 trucks racing for the same slot at the same instant, 50 rounds), 50 bookings made (one per round), 0 double bookings. A second claim inserted directly, bypassing the code, is rejected by the database.

## 6. Client readout

**Link:** https://github.com/Ashadeepa/setuhaul-exception-agent/blob/main/docs/client_readout.md

**Optional scheduling tool:** Not attempted.

## What does not work yet

- **Automated runs use a scripted model.** The live demo uses Claude on Bedrock, but all tests and the committed scenario run use a scripted stand-in so they run without AWS. The Bedrock request format is checked against AWS's own schema; `make scenario-live` and `make evals` run the same checks against Bedrock.
- **Escalations are not delivered.** They are recorded and shown in the ops panel for acknowledgement; no email or WhatsApp is sent.
- **One driver at a time.** There is no facility-wide re-planning (the optional scheduling tool).
- **Upstash memory** is written against Upstash's REST API and unit-tested with a fake server, but not run against a real Upstash database.
- **SQLite means one running copy.** That is fine at SetuHaul's scale, but a multi-facility rollout would move the claims table to Postgres.
- **Arrival times are the driver's word**, since there is no GPS. Driver wait is planned wait (arrival plus 15 minutes to slot start), not measured gate-in to dock-in.
