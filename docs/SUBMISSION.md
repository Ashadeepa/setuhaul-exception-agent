# SetuHaul Logistics: submission

**Name:** Ashadeepa Debnath

**Repo link:** https://github.com/Ashadeepa/setuhaul-exception-agent

**Live demo link (if deployed):** https://se-19792574b11348ba9b457499b4c5f1d4.ecs.us-east-1.on.aws/ (any username; password is the `DEMO_PASSWORD` value in `.env`). Deployed via `make deploy` (`deploy/deploy.sh`): AWS ECS Express Mode, image on Docker Hub (some AWS accounts' org policies block creating ECR repositories, so Docker Hub is the portable default), password-protected.

**Stack used:** Python 3.13, FastAPI, SQLite (system of record), Claude via OpenRouter (Converse-style tool use; the code also supports AWS Bedrock directly, `setuhaul/llm.py` picks whichever is configured), Upstash Redis for conversation memory (optional; SQLite by default), plain HTML/JavaScript chat and ops panel, pytest. Library versions are pinned in the README and `requirements.txt`.

## 1. Problem Definition Sheet and data audit

**Link:** https://github.com/Ashadeepa/setuhaul-exception-agent/blob/main/docs/problem_definition.md (queries: `docs/data_audit.sql`)

**Top data issue you found:** The snapshot already contains a double booking. Slot D1 10:00 on 4 August (`SLOT-JAI-003`) held two confirmed bookings (APT1007 and APT1012A) from 1 August until 09:40 on 4 August. The database's two uniqueness rules also accept 8 of 9 bad bookings tested, including a 31,000 kg load on a 20,000 kg dock and a booking on a broken dock.

## 2. Decision register

**Link:** https://github.com/Ashadeepa/setuhaul-exception-agent/blob/main/docs/decision_register.md

**How you order competing requests:** The first valid hold wins: requests are served in the order they reach the database write lock, and feasibility is re-checked inside it. Priority never moves another truck's booking automatically. If a CRITICAL or HIGH load would wait more than 60 minutes, code flags it and the case goes to a person. Early trucks do not jump the queue, and reefer and heavy docks are kept for loads that need them.

## 3. Prototype

**How to run it (one command):** `make run` (creates a virtual environment, installs pinned versions, starts http://localhost:8000). Set `BEDROCK_MODEL_ID` + `AWS_REGION`, or `OPENROUTER_API_KEY`, in `.env` first (copy `.env.example`). `make test` runs all 104 tests with no AWS or network needed.

## 4. Scenario run

**Link:** script https://github.com/Ashadeepa/setuhaul-exception-agent/blob/main/scripts/scenario_run.py · output https://github.com/Ashadeepa/setuhaul-exception-agent/blob/main/docs/scenario_run.md · full live transcript of every use case (stands in for a recorded video): https://github.com/Ashadeepa/setuhaul-exception-agent/blob/main/docs/full_demo_transcript.md (`python -m evals.run`, 17/17 cases, real model)

Four drivers interleaved on one shared Jaipur schedule cover all six required points: a vague delay clarified, later options compared, three requests on the same schedule, two trucks competing for D4 12:00, a picked option that disappears and is re-offered, and an escalation. Measures: 0 conflicting allocations, 2 stale picks caught at hold time, 3 of 4 resolved without takeover, 1 of 1 escalations with a complete acknowledged record, 0 priority-policy violations.

**Which case escalates and why:** DRV015's reefer load (SHP1015) at 16:30. The driver now arrives at 18:30, but the only reefer dock at Jaipur, D5, is under maintenance from 18:00 to 22:00, so no slot can take the load tonight. The agent escalates to the shift manager with the shipment, ETA, booking check, options at that moment and the transcript, and tells the driver nothing is booked yet. The shift manager acknowledges it in the ops panel.

## 5. Integrity test

**Link:** https://github.com/Ashadeepa/setuhaul-exception-agent/blob/main/docs/integrity_result.md (test: `tests/test_integrity.py`)

**Result:** 350 competing requests sent (7 trucks racing for the same slot at the same instant, 50 rounds), 50 bookings made (one per round), 0 double bookings. A second claim inserted directly, bypassing the code, is rejected by the database.

## 6. Client readout

**Link:** https://github.com/Ashadeepa/setuhaul-exception-agent/blob/main/docs/client_readout.md

**Optional scheduling tool:** Attempted, minimal scope. `cap.suggest_facility_replan` (`setuhaul/capacity.py`) looks across every truck with a live booking at a facility and suggests swapping two trucks' docks/times where that lowers both trucks' total wait and both sides stay feasible. Read-only: it never books, holds or cancels anything — a person decides. Ops panel: **Facility replan → Suggest replan** (`GET /api/ops/replan`). Tests: `tests/test_capacity.py::test_facility_replan_suggests_profitable_swap` and `test_facility_replan_no_suggestion_when_nothing_to_gain`.

## What does not work yet

- **Live run uses OpenRouter, not Bedrock.** Bedrock access was blocked by an AWS org policy during this submission; the real model calls went through OpenRouter instead. The Bedrock request format is still checked against AWS's own schema (`tests/test_bedrock_shape.py`), and `setuhaul/llm.py`'s `BedrockModel` works unchanged if Bedrock access is available.
- **Escalations are not delivered.** They are recorded and shown in the ops panel for acknowledgement; no email or WhatsApp is sent.
- **Facility replan is pairwise only.** It does not re-optimise more than two trucks at once, and multi-slot (long-unload) bookings are excluded from swap candidates.
- **SQLite means one running copy.** That is fine at SetuHaul's scale, but a multi-facility rollout would move the claims table to Postgres.
- **Arrival times are the driver's word**, since there is no GPS. Driver wait is planned wait (arrival plus 15 minutes to slot start), not measured gate-in to dock-in.
