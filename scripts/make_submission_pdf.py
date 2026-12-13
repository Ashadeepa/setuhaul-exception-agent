"""Build setuhaul_submission_improved.pdf: the submission form updated after submitting.

The original, as submitted, stays unchanged in setuhaul_submission.pdf.

Run from the repository root:  python3 scripts/make_submission_pdf.py
Needs ReportLab (pip install reportlab); it is not an app dependency, so it is not in requirements.txt.
"""
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

REPO = "https://github.com/Ashadeepa/setuhaul-exception-agent"
OUT = Path(__file__).resolve().parent.parent / "setuhaul_submission_improved.pdf"

base = getSampleStyleSheet()
TITLE = ParagraphStyle("T", parent=base["Title"], fontName="Helvetica", fontSize=19, alignment=0, leading=23,
                       spaceAfter=2)
SUBTITLE = ParagraphStyle("S", parent=base["Normal"], fontSize=8.5, textColor=colors.HexColor("#666666"),
                          spaceAfter=10)
HEAD = ParagraphStyle("H", parent=base["Normal"], fontName="Helvetica", fontSize=12.5, leading=15,
                      spaceBefore=8, spaceAfter=1.5, textColor=colors.HexColor("#1a1a1a"))
BODY = ParagraphStyle("B", parent=base["Normal"], fontSize=9, leading=12.6, spaceAfter=1)


def link(path_or_url: str, text: str | None = None) -> str:
    url = path_or_url if path_or_url.startswith("http") else f"{REPO}/blob/main/{path_or_url}"
    return f"<link href='{url}' color='#1a56db'>{text or path_or_url}</link>"


def section(heading: str, *lines: str) -> list:
    return [Paragraph(heading, HEAD)] + [Paragraph(line, BODY) for line in lines]


story = [
    Paragraph("SetuHaul Exception Agent — Submission (Improved)", TITLE),
    Paragraph("FDE Academy challenge, deliverable submission form — improved version, updated after submission: "
              "ops emails, an AWS Bedrock AgentCore option and architecture diagrams. The original is "
              f"{link('setuhaul_submission.pdf')}.", SUBTITLE),

    *section("Name", "Ashadeepa Debnath"),
    *section("Repo link", link(REPO)),
    *section("Live demo link (if deployed)",
             "Not running right now: the AWS demo was torn down after the live demo to stop charges. "
             "<b>make deploy</b> brings it back on AWS ECS Express Mode in about 10 minutes and prints a new "
             "URL; any username, with the password it prints. Locally: <b>make run</b> → http://localhost:8000."),
    *section("Stack used",
             "Python 3.13, FastAPI 0.163.1, Uvicorn 0.54.0, Pydantic 2.13.5, SQLite (system of record), Claude via "
             "OpenRouter (anthropic/claude-haiku-4.5); the code also supports AWS Bedrock directly (setuhaul/llm.py). "
             "Upstash Redis for conversation memory. Resend for emails to operations (escalations and rebookings, "
             "sent from a transactional outbox after commit). Deployed as one container on AWS ECS Express Mode; "
             "optionally the agent loop runs on AWS Bedrock AgentCore Runtime instead (AGENT_RUNTIME=agentcore), "
             "with the database still in the app. Architecture diagrams (made with Archify, every box citing its "
             f"source lines): {link('docs/architecture/setuhaul-architecture.png', 'ECS')} · "
             f"{link('docs/architecture/setuhaul-agentcore.png', 'AgentCore')}."),

    *section("1. Problem Definition Sheet and data audit",
             f"{link('docs/problem_definition.md')} · queries: {link('docs/data_audit.sql')}"),
    *section("Top data issue you found",
             "No single snapshot clock — rows span 07:10 to 16:30, so a 12:35 no-show leaks into what should be a "
             "10:15 view, making already-taken slots look free."),

    *section("2. Decision register", link("docs/decision_register.md")),
    *section("How you order competing requests",
             "First valid hold wins — requests are served in the order they reach the database's write lock. "
             "Priority (CRITICAL/HIGH loads) never displaces another truck's booking automatically; if a priority "
             "load would wait more than 60 minutes, the tool flags it and the agent offers to escalate to a person "
             "instead."),

    *section("3. Prototype: how to run it",
             link(REPO),
             "One command: <b>make run</b> → http://localhost:8000. <b>make test</b> runs all 125 tests with no AWS "
             "or network. <b>make run-split</b> runs the same app with the agent loop in its AgentCore container "
             "(Docker)."),

    *section("4. Scenario run",
             "Screen recording of the app (rebooking, the integrity race, the facility replan tool): "
             f"{link('setuhaul_live_demo.mp4')}",
             f"Narrated slide explainer: {link('setuhaul_demo.mp4')}",
             f"Scripted run: {link('docs/scenario_run.md')} · Live-model run: {link('docs/scenario_run_live.md')}",
             "Full live transcript of all 17 cases (the brief's ladder plus 5 adversarial cases): "
             f"{link('docs/full_demo_transcript.md')}"),
    *section("Which case escalates and why",
             "DRV015, 16:30 — reefer load, evening-traffic ETA 18:30. The only reefer dock at Jaipur (D5) is under "
             "maintenance from 18:00, so no slot can take the load tonight. The agent escalates to the shift manager "
             "with the shipment, ETA, booking check and transcript, queues an email to them, and tells the driver "
             "nothing is booked yet, instead of inventing an answer. The case stays open until a person "
             "acknowledges it."),

    *section("5. Integrity test",
             f"{link('docs/integrity_result.md')} · test: {link('tests/test_integrity.py')}"),
    *section("Result (requests sent, bookings made, double bookings)",
             "350 competing requests sent, 50 bookings made, 0 double bookings (50 rounds × 7 trucks racing for the "
             "same slot)."),

    *section("6. Client readout", link("docs/client_readout.md")),

    *section("Optional scheduling tool",
             "Attempted, full facility-wide version. cap.full_facility_replan (setuhaul/capacity.py) computes the "
             "globally wait-minimising assignment of every truck with a live booking at a facility to a dock/time "
             "(its own slot, another truck's, or any free slot) using a hand-written Hungarian algorithm, not just "
             "pairwise swaps. cap.apply_facility_replan executes a plan through the same hold-then-confirm path a "
             "driver's own rebooking uses, vacating every move's current slot first so chains and cycles do not block "
             "each other. The chat agent is never given this as a tool; only the ops panel can trigger it (Facility "
             "replan → Suggest replan / Apply replan), so the model's own booking scope is unchanged. Tested in "
             "tests/test_capacity.py."),

    *section("What does not work yet",
             "SQLite serialises writes (fine at this scale; would move to Postgres for a multi-facility deployment). "
             "Ops emails need a Resend key and a verified sending domain; the seed's contacts use placeholder "
             "*.example addresses, so demos redirect every email to one inbox (EMAIL_REDIRECT_TO). The AgentCore "
             "version is built and verified locally but not yet deployed: this AWS account has AgentCore Runtime "
             "restricted. Applying a facility replan is not one atomic transaction across every move: a later move "
             "that turns out infeasible falls back to its own original slot, but earlier moves already applied stay "
             "applied. Gurugram has slots but almost no shipments, so it is only checked for staying separate from "
             "Jaipur."),
]

SimpleDocTemplate(str(OUT), pagesize=A4, leftMargin=0.85 * inch, rightMargin=0.85 * inch,
                  topMargin=0.7 * inch, bottomMargin=0.7 * inch,
                  title="SetuHaul Exception Agent — Submission (Improved)", author="Ashadeepa Debnath").build(story)
print(f"wrote {OUT}")
