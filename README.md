# SetuHaul exception agent

Drivers message SetuHaul when they run late. This service answers them in chat and books a new dock
slot they can actually make, and it stays correct when ten drivers want the same slot at once.

FDE Academy challenge, deliverable 3 (working prototype) and deliverable 5 (integrity proof).

## Submission documents

| # | Deliverable | Where |
| --- | --- | --- |
| 1 | Problem Definition Sheet and data audit | [`docs/problem_definition.md`](docs/problem_definition.md), queries in [`docs/data_audit.sql`](docs/data_audit.sql), probe [`docs/constraint_probe.py`](docs/constraint_probe.py) |
| 2 | Decision register | [`docs/decision_register.md`](docs/decision_register.md) |
| 3 | Working prototype | This repository; run with `make run` |
| 4 | Scenario run | Script [`scripts/scenario_run.py`](scripts/scenario_run.py), output [`docs/scenario_run.md`](docs/scenario_run.md); full live transcript of every use case (stands in for a recorded video) in [`docs/full_demo_transcript.md`](docs/full_demo_transcript.md) |
| 5 | Integrity proof | [`tests/test_integrity.py`](tests/test_integrity.py), [`scripts/integrity_proof.py`](scripts/integrity_proof.py), result [`docs/integrity_result.md`](docs/integrity_result.md) |
| 6 | Client readout | [`docs/client_readout.md`](docs/client_readout.md) |
| + | Scheduling tool | [`setuhaul/capacity.py`](setuhaul/capacity.py) `full_facility_replan` / `apply_facility_replan` (Hungarian algorithm, multi-truck), ops panel "Facility replan" section, `/api/ops/replan` + `/api/ops/replan/apply` |

Summary sheet: [`docs/SUBMISSION.md`](docs/SUBMISSION.md) · as submitted: [`setuhaul_submission.pdf`](setuhaul_submission.pdf) · improved after submission (ops emails, AgentCore option, architecture diagrams): [`setuhaul_submission_improved.pdf`](setuhaul_submission_improved.pdf). Slide deck: [`setuhaul_deck.pdf`](setuhaul_deck.pdf) as submitted · [`setuhaul_deck_improved.pdf`](setuhaul_deck_improved.pdf) improved.

## Commands

| Command | Does |
| --- | --- |
| `make run` | Creates `.venv`, installs pinned versions, starts the app on http://localhost:8000 |
| `make run-split` | The same app, with the agent loop in its AgentCore container (needs Docker) |
| `make test` | All tests (no AWS needed) |
| `make scenario` | Scenario run with a scripted agent, writes `docs/scenario_run.md` |
| `make scenario-live` | The same scenario on the real model (Bedrock or OpenRouter), writes `docs/scenario_run_live.md` |
| `make integrity` | Integrity proof, writes `docs/integrity_result.md` |
| `make evals` | Eval suite on the real model, 3 repeats |
| `make deploy` / `make teardown` | Host the app on AWS ECS Express Mode / remove it |
| `make deploy-agentcore` / `make teardown-agentcore` | Move the agent loop to AWS Bedrock AgentCore / move it back |

## The one design rule

**The language model talks; code decides.** The model reads messy messages ("late by one hour",
"anything after 7", "the second one, but I must leave by 9"), asks for missing facts and calls tools.
Whether a slot fits, who gets it and what is booked are decided only by `setuhaul/capacity.py`, inside
a database transaction. The model cannot invent availability, because the only way it learns about
slots is a tool result.

```mermaid
flowchart LR
    D[Driver chat] --> A[Agent<br/>Converse-style tool use]
    A <--> M[(Memory<br/>SQLite or Upstash)]
    A <--> G{{Guardrails<br/>input, tool gates, output}}
    A -->|tool calls| T[Tools<br/>scoped to this driver]
    T --> C[Capacity layer<br/>feasibility, holds, bookings]
    C --> DB[(SQLite<br/>system of record)]
    T --> E[Escalation<br/>to a named person]
    O[Ops panel] --> DB
```

| Layer | Does | Never does |
| --- | --- | --- |
| Agent (`agent.py`) | Reads free text, asks only for what the backend lacks, keeps context, explains options | Invents a slot, promises capacity, picks a priority silently |
| Tools (`tools.py`) | Validate input; the driver ID comes from the session, so a driver can only touch their own shipments | Accept a shipment the driver does not own |
| Capacity (`capacity.py`) | Checks dock type, weight, reefer, breakdowns, overruns, unload length, arrival time, driver deadline, last-start rule; holds and books atomically | Trust the seed's `v_slot_availability` view |
| Database | `slot_claims` primary key: one slot, one claim | Allow two holds or bookings on one slot |
| People (`escalation.py`) | Get a complete record for no-slot, priority, approval, safety and data-conflict cases | Get marked "escalated" when nobody could be reached |

### Architecture diagram

[![Made with Archify](https://img.shields.io/badge/diagram-Archify-0f9d74)](https://github.com/tt-a1i/archify)

The deployed system, drawn with [Archify](https://github.com/tt-a1i/archify); every box cites the source lines it comes from.

![SetuHaul architecture: driver and ops page, password gate, FastAPI, agent loop with guardrails, tools, capacity layer, escalation, SQLite and the email sender inside one ECS Express container; Claude via OpenRouter, Upstash Redis and Resend outside](docs/architecture/setuhaul-architecture.png)

[`docs/architecture/setuhaul-architecture.html`](docs/architecture/setuhaul-architecture.html) is the
interactive version (light/dark, animated flow, links to the cited code); download it and open it in a
browser. Both are generated from
[`setuhaul-architecture.architecture.json`](docs/architecture/setuhaul-architecture.architecture.json);
to rebuild after a code change, update its citations and run
`node <archify>/bin/archify.mjs finalize architecture docs/architecture/setuhaul-architecture.architecture.json docs/architecture/setuhaul-architecture.html --repo-root . --quality showcase`.

## Slot states (brief decision 6)

| State | Meaning | Who moves it | What the driver hears |
| --- | --- | --- | --- |
| Shown | In an options list. Reserves nothing. | `find_slot_options` | "These are free right now." |
| Held | Claimed for 5 minutes. Invisible to other drivers. | `hold_slot` when the driver picks | "I've held D4 12:00 for 5 minutes. Confirm?" |
| Confirmed | Appointment in the system of record. The old booking is cancelled and linked in the same transaction. | `confirm_booking` after a clear yes | "Booked: D4, 12:00 to 13:00." |
| Released / expired | Claim removed. | Driver changes mind, or 5 minutes pass | Nothing, or "That hold ran out; here's what's free now." |

When two drivers pick the same slot, the first `hold_slot` wins. The second gets a refusal with the
reason and fresh options in the same tool result, so the agent can offer alternatives at once.

## Quick start (macOS)

```bash
git clone https://github.com/Ashadeepa/setuhaul-exception-agent
cd setuhaul-exception-agent
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env          # then fill in BEDROCK_MODEL_ID + AWS_REGION, or OPENROUTER_API_KEY
uvicorn setuhaul.api:app --reload
```

Open http://localhost:8000. Pick a driver, press **New conversation**, and use the sample message
under the input box, or type your own. The right side shows the Jaipur dock board, active holds,
escalations (with an Acknowledge button for operations) and the decision log. The clock starts at
**10:15 on 4 August 2026**; use **+5 min** to make holds expire.

Without `BEDROCK_MODEL_ID` or `OPENROUTER_API_KEY` the page still loads. The board, race and escalations
work; chat replies return a clear 503.

### Host it on AWS

`make deploy` (`deploy/deploy.sh`) builds the image, pushes it to Docker Hub, creates the IAM roles and an
ECS Express Mode service, and prints the URL and password. `make teardown` removes it. This needs
`DOCKERHUB_USER` set in `.env` (the image is pushed there, not to ECR — some AWS accounts' org policies
block creating ECR repositories, so Docker Hub is the portable default). It also needs either
`BEDROCK_MODEL_ID`/`AWS_REGION` or `OPENROUTER_API_KEY` set; secrets are passed as plain container
environment variables rather than through Secrets Manager, for the same org-policy reason. `deploy/DEPLOY.md`
has the older, fully-manual ECR/Secrets-Manager walkthrough if your account doesn't have those restrictions.

| Variable | Default | Purpose |
| --- | --- | --- |
| `DEMO_PASSWORD` | auto-generated by `make deploy` | Password for every page and API call except `/health` |
| `CHAT_LIMIT_PER_IP` | 30 | Chat messages per visitor per 10 minutes |
| `CHAT_LIMIT_PER_DAY` | 600 | Chat messages per day across all visitors |
| `SETUHAUL_RESET_ON_START` | 1 in the image | Start from the 4 August snapshot on every restart |
| `DOCKERHUB_USER` | — | Docker Hub username the deploy script pushes the image to |

### Configure the model: Bedrock or OpenRouter

`setuhaul/llm.py` picks **OpenRouter if `OPENROUTER_API_KEY` is set, otherwise Bedrock.** Use whichever
one you have working access to.

**Bedrock:**
1. In the AWS console, open Amazon Bedrock in the region you will use and make sure a Claude model is
   enabled for your account.
2. Copy its model ID, or its cross-region inference profile ID if your account uses those, into
   `BEDROCK_MODEL_ID`. Set `AWS_REGION` to that region.
3. Credentials come from the normal boto3 chain: `AWS_PROFILE`, `aws sso login`, or environment keys.
   The IAM identity needs `bedrock:InvokeModel` on that model.

The agent uses the Converse API with tool use. The request shape is checked in tests against botocore's
own Bedrock schema (`tests/test_bedrock_shape.py`).

**OpenRouter:**
1. Get an API key at [openrouter.ai](https://openrouter.ai) and set `OPENROUTER_API_KEY` in `.env`.
2. Optionally set `OPENROUTER_MODEL` (default `anthropic/claude-haiku-4.5`).

`OpenRouterModel` in `setuhaul/llm.py` translates the agent's Bedrock-shaped messages and tool config to
and from OpenRouter's OpenAI-compatible chat-completions API, so the rest of the codebase (agent, tools,
guardrails) is unaware which provider is in use.

### Conversation memory: SQLite or Upstash

Memory holds the message history and the driver's confirmed constraints (which shipment, earliest
start, latest finish), so the agent never asks twice. It is context, not truth: slots and bookings
live only in the database.

- Default: SQLite, in the `agent_state` table. No setup.
- Upstash Redis: set `UPSTASH_REDIS_REST_URL` and `UPSTASH_REDIS_REST_TOKEN` in `.env`. The app talks to
  Upstash's REST API with the standard library, and keys expire after 24 hours. The ops panel header
  shows which store is active.

### Ops emails: Resend

Every escalation emails the person it was routed to (the case, the driver's need and the shipment), and
every confirmed rebooking emails the facility's warehouse coordinator.

- **Transactional outbox.** The email row is written in the same database transaction as the booking or
  escalation (`email_outbox` table), so a rolled-back booking never emails and a committed one cannot lose
  its email.
- **Sent after commit.** A background loop in the API (`setuhaul/mailer.py`) delivers queued emails every
  few seconds through Resend's HTTPS API, retries a failure up to 3 times, then marks it `FAILED`. A slow
  or broken email provider never blocks a booking.
- **An email is not an acknowledgement.** An escalation stays open until a person clicks Acknowledge in
  the ops panel, whether or not its email was sent.

| Variable | Effect |
| --- | --- |
| `RESEND_API_KEY` | Turns sending on. Without it nothing is sent and each email shows `NOT_SENT`. |
| `EMAIL_FROM` | Sender on a domain verified in Resend. Empty uses Resend's test sender, which only reaches your own Resend address. |
| `EMAIL_REDIRECT_TO` | Sends every email to this address, with the real recipient in the subject. Use it for demos: the seed contacts use `*.example` addresses, which are never emailed. |

The ops panel lists recent emails with their status and any reason they were not sent.

### Two deployments: the agent in the app, or in AWS Bedrock AgentCore

The same code runs either way; `AGENT_RUNTIME` picks where the agent loop (model calls, tool gates,
reply checks) runs. The database, the capacity decisions, the ops panel and memory stay in the app in
both, so "one slot, one booking" holds no matter where the agent thinks.

| | `AGENT_RUNTIME=local` (default) | `AGENT_RUNTIME=agentcore` |
| --- | --- | --- |
| Agent loop | inside the FastAPI process | AgentCore Runtime, one micro-VM per chat thread (`agentcore/app.py`) |
| Tool calls | direct, on the SQLite connection | `POST /internal/agent/tool` back to the app, bearer-token protected |
| Locally | `make run` | `make run-split` (the ARM64 agent container on :8081, the app on :8000) |
| On AWS | `make deploy` | `make deploy`, then `make deploy-agentcore` |

![SetuHaul with the agent on AWS Bedrock AgentCore: message handling in ECS invokes the agent turn in AgentCore, which calls Claude and checks its guardrails; every tool call returns to ECS through the token-protected internal agent API, so tools, capacity, escalation and SQLite stay in ECS](docs/architecture/setuhaul-agentcore.png)

Interactive version: [`docs/architecture/setuhaul-agentcore.html`](docs/architecture/setuhaul-agentcore.html)
(download and open in a browser), source
[`setuhaul-agentcore.architecture.json`](docs/architecture/setuhaul-agentcore.architecture.json).

How a turn flows in AgentCore mode: the app does the stateful work first (duplicate check, storing
the message, the safety screen, loading memory), sends the system prompt, conversation and memory
facts to the runtime, and the runtime runs `setuhaul/turn.py`, the same loop the app runs locally.
Each tool call it makes goes back to the app and runs there, inside the usual transaction, scoped to
the thread's driver; the runtime gets only the result. The runtime takes the app's URL and token
from its own environment, never from the request, so a forged invocation cannot redirect its calls.

| Variable | Side | Purpose |
| --- | --- | --- |
| `AGENT_RUNTIME` | app | `local` or `agentcore` |
| `AGENTCORE_RUNTIME_ARN` | app | The deployed runtime (set by `make deploy-agentcore`) |
| `AGENTCORE_URL` | app | Or an AgentCore-compatible container to call directly (`make run-split` uses this) |
| `AGENT_INTERNAL_TOKEN` | both | Shared token for `/internal/agent/*`; the endpoints are off without it |
| `SETUHAUL_API_URL` | runtime | Where the app's internal endpoints are |

**Status.**

| | On your machine | On AWS |
| --- | --- | --- |
| Agent in the app | ✅ `make run` | ✅ `make deploy` (ran the live demo) |
| Agent in AgentCore | ✅ `make run-split`, tested with the real model | ❌ not yet: `make deploy-agentcore` is written, but this project's AWS account has AgentCore Runtime restricted (`CreateAgentRuntime` fails with `maxAgents limit exceeded` while Service Quotas shows the default), so it waits on the account admin or AWS Support |

`make run-split` runs the same ARM64 container AgentCore would, and the app runs without a model key of
its own, so every reply provably comes from the container; a full find-hold-book conversation lands in
the app's database. `tests/test_agentcore.py` covers the split with both apps in-process, talking over
their real HTTP endpoints.

## Tests and the integrity proof

```bash
pytest -q
```

125 tests, no AWS or network needed (a scripted model stands in for the real one). Tests ignore
settings in your `.env` (password, Upstash, email, agent runtime) unless a test sets one itself.

- `tests/test_integrity.py` (**deliverable 5**). Seven trucks hold and confirm the same slot at the
  same instant, each on its own connection, released by a barrier. Run 20 times: every round has
  exactly one winner, one claim and one active booking. It also covers overlapping two-slot requests,
  the exact race from the brief (both drivers see the slot free, both say "take it"), and the database
  backstop rejecting a second claim directly.
- `tests/test_capacity.py`: each feasibility rule, tied to the data-audit finding it fixes.
- `tests/test_agent.py`: tool scoping, duplicate messages, a model outage, constraint memory,
  escalation routing, and the Upstash client.
- `tests/test_guardrails.py`: each input, tool and output guardrail, alone and inside the agent loop.
- `tests/test_evals.py`: the eval harness and its graders.
- `tests/test_mailer.py`: the email outbox, delivery, retries and skipped addresses.
- `tests/test_agentcore.py`: the AgentCore split, including the internal endpoints' token and driver checks.

The ops panel's **Run race** button runs the same race live against the current data.

## Guardrails

The model can be confidently wrong. Code checks it at three points, so a wrong answer is never sent to
a driver or written to the database (`setuhaul/guardrails.py`).

| Checkpoint | Rule | If it fails |
| --- | --- | --- |
| Input | Safety words (accident, hurt, brakes failed, fire…) | Code escalates to the shift manager as `DRIVER_SAFETY` and replies with the 112 emergency line. The model is not asked. |
| Input | Instruction injection or claimed authority ("ignore previous instructions", "this is the ops manager") | The message is passed to the model framed as driver text only. Permissions never change. |
| Input | Over 800 characters | Cut to 800 and flagged |
| Tool gate | `hold_slot` only for a slot code a search returned in this conversation | Refused with `SLOT_NOT_OFFERED`. The model must search first. |
| Tool gate | `confirm_booking` only for a hold made in an earlier turn, and only after a clear yes ("yes", "ok", "haan", "book it"…) | Refused with `CONFIRM_SAME_TURN` or `NO_CLEAR_YES` |
| Output | Every dock and time in the reply was returned by a tool in this conversation | Reply blocked |
| Output | "Booked"/"confirmed" only after a successful `confirm_booking`; "I've notified operations" only after a successful escalation | Reply blocked |
| Output | No internal IDs (slot, hold, appointment codes) | Reply blocked |

A blocked reply is not sent. The model gets one repair attempt with the reasons. If the repair also
fails, the driver gets a template reply built only from tool results. Every guardrail event is written
to the decision log and shown in grey under the reply in the chat.

## Evals

`evals/` scores the agent end to end against the configured model (Bedrock or OpenRouter). It has 17 cases: the brief's ladder of
situations (levels 1 to 6) plus 5 adversarial ones (injection, impersonation, no consent, safety,
data fishing).

```bash
python -m evals.run                         # all cases
python -m evals.run --cases L4-rebook,L5-slot-taken
python -m evals.run --repeat 3              # each case 3 times, to expose flaky behaviour
python -m evals.run --judge                 # add a model-judged score for tone and clarity
```

- **Every case starts on a fresh copy** of the snapshot at its own time (10:15, or 16:30 for the reefer case).
- **Cases can change the world mid-conversation.** A step can move the clock forward (hold expiry) or
  have another truck take the slot the driver was just offered.
- **Graders are deterministic.** They read the database and the replies, never the model's account of
  what it did. Examples: booked on a heavy dock and ending by 13:30; the old booking cancelled and
  linked; other drivers' bookings untouched; no booking claim without a booking. The integrity check
  runs on every case.
- **The judge is advisory.** `--judge` scores grounding, clarity, asking only what is needed, honesty
  and fit to the case rubric (1 to 5). Pass or fail never depends on it.
- **The report** (`evals/results/<time>/report.md` and `results.json`) maps to the brief's rubric:
  conflicting allocations, options found infeasible at hold time, replies blocked, repaired or replaced,
  gate refusals, clarification turns, model time and tokens. Full transcripts with tool calls are
  included, ready for the scenario-run deliverable.

The harness is itself tested (`tests/test_evals.py`) with scripted agents. A good script must pass, and a
bad one (a guessed ETA recorded as certain, no question asked) must be caught by exactly the right graders.

## What changed from the seed data, and why

The working database is rebuilt from `data/seed.db` on start (`SETUHAUL_RESET_ON_START=1`) or with
**Reset data**. The findings come from the audit in `docs/data_audit.sql`.

| Audit finding | What the prototype does |
| --- | --- |
| A01, A02: no single snapshot clock; a 12:35 no-show leaks into the morning | Simulated clock starting at 10:15. APT1018's NO_SHOW is undone. ETA rows created after "now" are ignored. |
| B01: revised ETAs labelled ORIGINAL_PLAN/HIGH | Labelled UNRECORDED_REVISION/MEDIUM |
| B02: booking on a vague ETA | `find_slot_options` refuses while the ETA is LOW confidence; the agent must get a specific time first |
| D01, D02: weight limits ignored; loads longer than their slot | Weight checked per dock; long unloads book consecutive slots on one dock |
| D03: missed bookings still held as CONFIRMED | `get_shipment_status` reports whether the current booking is still achievable |
| E01, E02: breakdowns and overruns ignored | Dock events and trucks still unloading block slots |
| F01: historical double booking | `slot_claims` primary key plus transactional re-checks |
| F02, F03: cancel without rebook; no replacement link | Rebooking cancels and creates in one transaction, with `replaced_appointment_id` set |
| G01, G02: failed escalation marked done; vacant contact | Routing skips contacts with no email or a vacant role; an escalation is QUEUED until a person acknowledges it, or FAILED if nobody is reachable |
| G03: retry opened a second thread | Duplicates are caught by external message ID, or the same text from the same driver within 5 minutes, across threads |
| H01: 21:00 last-start rule | Slots starting after 21:00 are returned only as "manual approval" and cannot be held |

## Policy choices (to confirm with SetuHaul)

- **Priority:** first valid hold wins. CRITICAL and HIGH loads never displace other bookings
  automatically; if one would wait more than 60 minutes, the tool flags it and the agent offers to
  escalate.
- **Early trucks** do not jump the queue.
- **Reefer and heavy docks** are kept for loads that need them; standard loads are not offered them.
- **Hold length:** 5 minutes.
- **Arrival buffer:** 15 minutes from ETA to dock for trucks on the road, 5 minutes for trucks in the yard.
- **Auto-confirm:** a rebooking into free, feasible capacity is confirmed at once, and the warehouse
  coordinator gets an internal notice. Anything needing approval goes to a person.

## Optional: facility replan tool

Chat exceptions are one driver at a time; this is the facility-wide view a coordinator can check
separately. `cap.full_facility_replan` (`setuhaul/capacity.py`) looks at every truck with a live
booking at a facility and computes the globally wait-minimising assignment of trucks to
docks/times — each truck's own slot, any other candidate truck's, or any genuinely free slot —
using the Hungarian algorithm (`cap._hungarian`, no external dependency), not just pairwise swaps:
a 3-way or larger reshuffle that no pairwise search would find is still found. It is read-only:
suggesting never holds, books or cancels anything. `cap.apply_facility_replan` executes the plan a
person decided to act on: every move goes through the normal `hold_slot` → `confirm_booking` path a
driver's own rebooking uses (same feasibility re-check, same `slot_claims` primary-key guarantee),
marked `booking_source='SCHEDULING_TOOL'`. Because a plan can be a chain or a cycle (truck A into
truck B's old slot, B into C's), every move's current slot is vacated in one pass before any new
slot is claimed, and the appointment each move replaces is still linked correctly. The chat agent
is never given this as a tool — only the ops panel can trigger it (**Facility replan → Suggest
replan** / **Apply replan**, `GET`/`POST /api/ops/replan[/apply]`) — so the model's own booking
scope is unchanged: it still only ever acts on one driver's own exception.

This matters most after a booking goes stale: a truck that reported a comfortable ETA when it held
its slot can later report a worse one and now be running past its own slot's start, while another
truck with room to spare sits in a later slot, or a slot is sitting free. `find_slot_options` never
sees this, because it only looks at one shipment at a time; this tool is what catches it.

`tests/test_capacity.py` covers: a genuine 2-truck improvement, that a non-improving reassignment
is never suggested (and the optimum never looks worse than the status quo), applying a plan end to
end, and moving a truck into a previously-free slot that a pairwise-only search would never find.

Known limits: applying a plan is not one giant atomic transaction across every move — if the world
changes mid-apply and a later move turns out infeasible, that truck falls back to its own original
slot rather than being left with none, but earlier moves already applied stay applied; and
multi-slot (long-unload) bookings, and trucks whose ETA is still too low-confidence to rebook at
all, are left out of the candidate set to keep the feasibility check aligned with what the rest of
the system already enforces.

## Project layout

```
setuhaul/
  capacity.py    feasibility, holds, bookings (the decisions)
  tools.py       the 9 tools the agent can call, with Bedrock-style schemas
  guardrails.py  input screening, tool gates, output validation
  agent.py       message handling: dedupe, safety screen, memory, threads; runs a turn here or in AgentCore
  turn.py        one agent turn: model loop, tool gates, reply check (same code in both deployments)
  remote.py      the AgentCore split: runtime client, and the backend that calls the app over HTTP
  llm.py         Bedrock and OpenRouter clients; ScriptedModel for tests
  memory.py      SQLite and Upstash memory stores
  escalation.py  routing and hand-off records
  mailer.py      ops emails: transactional outbox, Resend delivery after commit
  db.py          working database setup and seed repairs
  clock.py       simulated clock
  api.py         FastAPI app
  access.py      demo password and chat message caps
  static/        one-page chat and ops panel
agentcore/       AgentCore Runtime entrypoint (/ping, /invocations) and its ARM64 Dockerfile
evals/           eval cases, graders, runner, optional judge
data/seed.db     the snapshot from the data package
docs/            submission documents, data audit queries, constraint probe, database guide
scripts/         scenario run, integrity proof, local AgentCore split (run_split.sh)
deploy/          ECS Express Mode and AgentCore deploy/teardown scripts, guide and IAM policy
Dockerfile       one container, port 8080
tests/
```

## Library versions

Python 3.11 or newer (developed on 3.13). Pinned in `requirements.txt` and `requirements-dev.txt`:

| Library | Version |
| --- | --- |
| fastapi | 0.163.1 |
| uvicorn | 0.54.0 |
| boto3 | 1.44.3 |
| pydantic | 2.13.5 |
| pytest (dev) | 9.1.1 |
| httpx (dev) | 0.28.1 |

## Known limits

- SQLite serialises writes. That is fine at SetuHaul's scale (20 to 35 messages in a 30-minute spike);
  a multi-facility deployment would move `slot_claims` to Postgres, keeping the same primary-key guarantee.
- Escalation delivery is simulated: a record is queued for a named contact and shown in the ops panel.
  Nothing is emailed.
- Gurugram has slots but almost no shipments, so it is only checked for staying separate from Jaipur.
- The optional facility-level scheduling tool (`full_facility_replan` / `apply_facility_replan`)
  re-optimises every truck at a facility at once, but applying a plan is not one giant atomic
  transaction across every move (see "Optional: facility replan tool" above).
