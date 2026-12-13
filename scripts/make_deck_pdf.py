"""Build setuhaul_deck_improved.pdf: the 16:9 slide deck, updated after submission.

The original, as submitted, stays unchanged in setuhaul_deck.pdf.
Run from the repository root:  python3 scripts/make_deck_pdf.py   (needs reportlab and Pillow)
"""
from pathlib import Path

from reportlab.lib.pagesizes import landscape
from reportlab.lib.units import inch
from reportlab.lib import colors
from reportlab.pdfgen import canvas
from reportlab.pdfbase.pdfmetrics import stringWidth

PAGE = (13.333 * inch, 7.5 * inch)  # 16:9
DARK = colors.HexColor("#15202B")
LIGHT = colors.HexColor("#FAF8F3")
PANEL = colors.HexColor("#EFEAE0")
ACCENT = colors.HexColor("#D98B2B")
MUTED = colors.HexColor("#51606B")
MUTEDLIGHT = colors.HexColor("#B9C6CC")
NAVY2 = colors.HexColor("#1E2B3A")
NAVY2B = colors.HexColor("#2C3B4C")

MX, MY = 0.9 * inch, 0.75 * inch  # margins

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "setuhaul_deck_improved.pdf"
c = canvas.Canvas(str(OUT), pagesize=landscape(PAGE))
c.setTitle("SetuHaul Exception Agent (Improved)")
c.setAuthor("Ashadeepa Debnath")
W, H = landscape(PAGE)


def wrap(text, font, size, max_w):
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if stringWidth(t, font, size) <= max_w:
            cur = t
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def bg(color):
    c.setFillColor(color)
    c.rect(0, 0, W, H, fill=1, stroke=0)


def eyebrow(text, x, y, dark_bg=False):
    c.setFont("Helvetica-Bold", 11)
    c.setFillColor(ACCENT if dark_bg else DARK)
    c.drawString(x, y, text.upper())


def title(text, x, y, size=30, color=DARK, font="Helvetica-Bold", max_w=None):
    c.setFont(font, size)
    c.setFillColor(color)
    if max_w:
        for i, line in enumerate(wrap(text, font, size, max_w)):
            c.drawString(x, y - i * (size * 1.15), line)
    else:
        c.drawString(x, y, text)


def body(text, x, y, size=13, color=MUTED, max_w=6 * inch, leading=1.35, font="Helvetica"):
    c.setFont(font, size)
    c.setFillColor(color)
    for i, line in enumerate(wrap(text, font, size, max_w)):
        c.drawString(x, y - i * (size * leading), line)


def card(x, y, w, h, fill=PANEL, border=None):
    c.setFillColor(fill)
    if border:
        c.setStrokeColor(border)
        c.roundRect(x, y, w, h, 8, fill=1, stroke=1)
    else:
        c.roundRect(x, y, w, h, 8, fill=1, stroke=0)


def arrow(x, y, w=0.4 * inch, h=0.18 * inch):
    c.setFillColor(ACCENT)
    c.setStrokeColor(ACCENT)
    p = c.beginPath()
    p.moveTo(x, y + h * 0.2); p.lineTo(x + w * 0.6, y + h * 0.2); p.lineTo(x + w * 0.6, y - h * 0.1)
    p.lineTo(x + w, y + h * 0.5); p.lineTo(x + w * 0.6, y + h * 1.1); p.lineTo(x + w * 0.6, y + h * 0.8)
    p.lineTo(x, y + h * 0.8); p.close()
    c.drawPath(p, fill=1, stroke=0)


# ---- Slide 1: cover ----
bg(LIGHT)
eyebrow("FDE Academy Challenge — Deliverable 3 · Improved", MX, H - MY - 20)
title("SetuHaul Exception Agent", MX, H - MY - 80, size=40)
body("Turning late-truck messages into booked dock slots — without ever double-booking one.",
     MX, H - MY - 125, size=16, color=MUTED, max_w=9.5 * inch)
body("Updated after submission: emails to operations, an AWS Bedrock AgentCore option, and architecture "
     "diagrams that cite the code.", MX, H - MY - 175, size=12.5, color=MUTED, max_w=9.5 * inch)
body("Ashadeepa Debnath", MX, MY + 10, size=13, color=MUTED)
c.showPage()

# ---- Slide 2: problem ----
bg(LIGHT)
eyebrow("The problem", MX, H - MY - 20)
title("Drivers run late. The data can't be trusted to catch it.", MX, H - MY - 55, size=24, max_w=11 * inch)
cards = [
    ("Messy messages", "“Running late”, “anything after 7”, “second one but I must leave by 9” — no structured ETA, no shipment ID."),
    ("Unreliable records", "A historical double booking, seven bookings the truck can't meet, loads on docks too light for their weight."),
    ("No single clock", "Rows span 07:10–16:30 with no as-of time, so a 12:35 no-show can leak into a 10:15 view of what's free."),
]
cw, gap = 3.5 * inch, 0.35 * inch
cy, ch = H - MY - 3.1 * inch, 1.9 * inch
for i, (h, b) in enumerate(cards):
    cx = MX + i * (cw + gap)
    card(cx, cy, cw, ch)
    title(h, cx + 0.3 * inch, cy + ch - 0.45 * inch, size=15)
    body(b, cx + 0.3 * inch, cy + ch - 0.8 * inch, size=11.5, max_w=cw - 0.6 * inch)
c.showPage()

# ---- Slide 3: the rule (dark) ----
bg(DARK)
eyebrow("The one design rule", MX, H - MY - 20, dark_bg=True)
title("The model talks. Code decides.", MX, H - MY - 1.3 * inch, size=34, color=LIGHT, max_w=10.5 * inch)
body("The agent reads messy messages and asks for what's missing — but whether a slot fits, who gets it, "
     "and what's booked is decided only inside a database transaction. The model never invents availability.",
     MX, H - MY - 2.3 * inch, size=15, color=MUTEDLIGHT, max_w=9.5 * inch)
c.showPage()

# ---- Slide 4: technical architecture (application) ----
bg(LIGHT)
eyebrow("Technical architecture: application", MX, H - MY - 20)
title("Driver chat to booked slot, with guardrails on every step", MX, H - MY - 55, size=22, max_w=11.3 * inch)

bw, bgap = 2.15 * inch, 0.32 * inch
by1, bh1 = H - MY - 2.2 * inch, 0.8 * inch
by2, bh2 = by1 - 1.05 * inch, 0.75 * inch
row1 = ["Driver chat\nFastAPI + static JS", "Agent: tool loop\nOpenRouter / Bedrock", "Capacity layer\nPython module", "SQLite\nsystem of record"]
row2 = ["Memory: SQLite\nor Upstash REST", "Guardrails: input,\ntool gate, output", "Escalation: emailed,\noutbox → Resend", "Ops panel:\npolls /api/ops/state"]


def diagram_box(label, bx, by, bw, bh, size=10.5):
    card(bx, by, bw, bh)
    c.setFont("Helvetica-Bold", size)
    c.setFillColor(DARK)
    lines = []
    for part in label.split("\n"):
        lines.extend(wrap(part, "Helvetica-Bold", size, bw - 0.25 * inch))
    ty = by + bh / 2 + (len(lines) - 1) * size * 0.6
    for ln in lines:
        tw = stringWidth(ln, "Helvetica-Bold", size)
        c.drawString(bx + (bw - tw) / 2, ty, ln)
        ty -= size * 1.2


bx = MX
centers1 = []
for i, label in enumerate(row1):
    diagram_box(label, bx, by1, bw, bh1)
    centers1.append(bx + bw / 2)
    if i < len(row1) - 1:
        arrow(bx + bw + 0.04 * inch, by1 + bh1 / 2 - 0.09 * inch, w=bgap - 0.08 * inch)
    bx += bw + bgap

bx = MX
centers2 = []
for label in row2:
    diagram_box(label, bx, by2, bw, bh2, size=10)
    centers2.append(bx + bw / 2)
    bx += bw + bgap

c.setStrokeColor(MUTED)
c.setLineWidth(1.3)
for cx1, cx2 in zip(centers1, centers2):
    c.line(cx1, by1, cx2, by2 + bh2)

body("Tools are the only way the agent learns about slots, so it cannot invent availability; guardrails check "
     "input, every tool call and every reply; a database transaction is the only place a slot is held or booked.",
     MX, by2 - 0.45 * inch, size=12.5, max_w=11.3 * inch)
c.showPage()

# ---- Slide 4b: technical architecture (deployment) ----
bg(LIGHT)
eyebrow("Technical architecture: deployment", MX, H - MY - 20)
title("One container, one command, behind HTTPS", MX, H - MY - 55, size=24)

drow1 = ["Docker build\nlinux/amd64", "Docker Hub\nimage registry", "AWS ECS Express Mode\n1 Fargate task, fixed", "Load balancer\nHTTPS public URL"]
dw = [2.0 * inch, 2.0 * inch, 2.6 * inch, 2.4 * inch]
dgap = 0.3 * inch
dby1, dbh1 = H - MY - 2.2 * inch, 0.8 * inch
bx = MX
dcenters1 = []
for i, label in enumerate(drow1):
    diagram_box(label, bx, dby1, dw[i], dbh1)
    dcenters1.append(bx + dw[i] / 2)
    if i < len(drow1) - 1:
        arrow(bx + dw[i] + 0.04 * inch, dby1 + dbh1 / 2 - 0.09 * inch, w=dgap - 0.08 * inch)
    bx += dw[i] + dgap

drow2 = ["IAM roles:\nexecution, task, infra", "OpenRouter API\nClaude, outbound HTTPS", "Upstash Redis\nREST, outbound HTTPS",
         "Resend\nops emails, outbound HTTPS"]
dw2, dgap2 = 2.6 * inch, 0.3 * inch
dby2, dbh2 = dby1 - 1.05 * inch, 0.8 * inch
dx2 = [MX + i * (dw2 + dgap2) for i in range(len(drow2))]
dcenters2 = []
for i, label in enumerate(drow2):
    diagram_box(label, dx2[i], dby2, dw2, dbh2, size=10)
    dcenters2.append(dx2[i] + dw2 / 2)

c.setStrokeColor(MUTED)
c.setLineWidth(1.3)
for cx2 in dcenters2:
    c.line(dcenters1[2], dby1, cx2, dby2 + dbh2)

body("make deploy runs every step: builds and pushes the image, creates the IAM roles and the Express "
     "service, waits for a healthy response, and prints the URL and password. make teardown removes it all.",
     MX, dby2 - 0.45 * inch, size=12.5, max_w=11.3 * inch)
c.showPage()

# ---- Slide 4c: two deployments ----
bg(LIGHT)
eyebrow("Technical architecture: two deployments", MX, H - MY - 20)
title("The agent can think in AWS Bedrock AgentCore; decisions stay in the app", MX, H - MY - 55, size=22,
      max_w=11.5 * inch)
flow = ["Message handling\nECS: dedupe, safety, memory", "Agent turn + guardrails\nAgentCore micro-VM",
        "Internal agent API\nECS: token + driver check", "Tools, capacity, SQLite\nECS: one transaction"]
fw, fgap = 2.5 * inch, 0.45 * inch
fy, fh = H - MY - 2.15 * inch, 0.85 * inch
fx = MX
fcenters = []
for i, label in enumerate(flow):
    diagram_box(label, fx, fy, fw, fh, size=10)
    fcenters.append(fx + fw / 2)
    if i < len(flow) - 1:
        arrow(fx + fw + 0.06 * inch, fy + fh / 2 - 0.09 * inch, w=fgap - 0.12 * inch)
    fx += fw + fgap
diagram_box("Claude via OpenRouter\ncalled by the agent turn", fcenters[1] - fw / 2, fy - 1.1 * inch, fw, 0.75 * inch,
            size=10)
c.setStrokeColor(MUTED)
c.setLineWidth(1.3)
c.line(fcenters[1], fy, fcenters[1], fy - 0.35 * inch)
dep_cards = [
    ("AGENT_RUNTIME=local (default)", "The agent loop runs inside the app container. make run, make deploy. This is "
     "what ran the live demo."),
    ("AGENT_RUNTIME=agentcore", "Each chat turn goes to AgentCore; every tool call comes back to the app, so SQLite "
     "and every booking stay in one place. make run-split, make deploy-agentcore."),
]
dcw2, dcg2 = 5.6 * inch, 0.35 * inch
dcy2, dch2 = fy - 3.05 * inch, 1.45 * inch
for i, (h, b) in enumerate(dep_cards):
    cx = MX + i * (dcw2 + dcg2)
    card(cx, dcy2, dcw2, dch2)
    title(h, cx + 0.3 * inch, dcy2 + dch2 - 0.42 * inch, size=13.5, font="Courier-Bold")
    body(b, cx + 0.3 * inch, dcy2 + dch2 - 0.75 * inch, size=11, max_w=dcw2 - 0.6 * inch)
body("Status: verified locally with the real model (the app runs with no model key, so every reply comes from the "
     "AgentCore container). Not yet on AWS: AgentCore Runtime is restricted on this account.",
     MX, dcy2 - 0.4 * inch, size=12, max_w=11.5 * inch)
c.showPage()

# ---- Slide 4d: verified architecture diagrams ----
bg(LIGHT)
eyebrow("Architecture diagrams", MX, H - MY - 20)
title("Drawn from the code: every box cites the lines it comes from", MX, H - MY - 55, size=22, max_w=11.5 * inch)
imgs = [ROOT / "docs/architecture/setuhaul-architecture.png", ROOT / "docs/architecture/setuhaul-agentcore.png"]
labels = ["Default: agent in the app (ECS)", "Option: agent on AWS Bedrock AgentCore"]
from reportlab.lib.utils import ImageReader
readers = [ImageReader(str(p)) for p in imgs]
ratios = [r.getSize()[0] / r.getSize()[1] for r in readers]
ih_max = H - 2 * MY - 1.75 * inch
igap = 0.4 * inch
ih = min(ih_max, (W - 2 * MX - igap) / sum(ratios))
ix, iy = MX, MY + 0.55 * inch
for r, ratio, label in zip(readers, ratios, labels):
    iw = ih * ratio
    card(ix - 0.08 * inch, iy - 0.08 * inch, iw + 0.16 * inch, ih + 0.16 * inch, fill=colors.white, border=PANEL)
    c.drawImage(r, ix, iy, width=iw, height=ih)
    c.setFont("Helvetica-Bold", 11)
    c.setFillColor(DARK)
    c.drawString(ix, iy - 0.32 * inch, label)
    ix += iw + igap
body("Made with Archify, which verified all 68 citations against the repository before rendering.",
     MX, MY - 0.05 * inch, size=11, max_w=11.5 * inch)
c.showPage()

# ---- Slide 5: integrity ----
bg(LIGHT)
eyebrow("Integrity proof", MX, H - MY - 20)
title("Seven trucks race for one slot — only one wins, every time", MX, H - MY - 55, size=22, max_w=11.3 * inch)
stats = [("350", "competing requests sent"), ("50", "bookings made, one per round"), ("0", "double bookings")]
scw, sgap = 3.5 * inch, 0.35 * inch
scy, sch = H - MY - 3.0 * inch, 1.8 * inch
for i, (num, cap_) in enumerate(stats):
    cx = MX + i * (scw + sgap)
    card(cx, scy, scw, sch, fill=NAVY2, border=NAVY2B)
    c.setFont("Helvetica-Bold", 44)
    c.setFillColor(ACCENT)
    tw = stringWidth(num, "Helvetica-Bold", 44)
    c.drawString(cx + (scw - tw) / 2, scy + sch - 0.85 * inch, num)
    c.setFont("Helvetica", 12)
    c.setFillColor(MUTEDLIGHT)
    tw2 = stringWidth(cap_, "Helvetica", 12)
    c.drawString(cx + (scw - tw2) / 2, scy + sch - 1.25 * inch, cap_)
body("Each truck holds its own database connection; a write lock plus a unique-slot primary key means the "
     "first valid hold wins and every later claim is refused with fresh alternatives.",
     MX, scy - 0.45 * inch, size=12.5, max_w=11.3 * inch)
c.showPage()

# ---- Slide 5b: optional scheduling tool ----
bg(LIGHT)
eyebrow("Optional: scheduling tool", MX, H - MY - 20)
title("A facility-wide view, not just one driver at a time", MX, H - MY - 55, size=22, max_w=11.3 * inch)
sch_cards = [
    ("Suggest: the globally optimal plan", "Looks at every truck with a live booking at a facility and finds the wait-minimising assignment to a dock/time — its own slot, another truck's, or any free slot — using the Hungarian algorithm, not just pairwise swaps."),
    ("Apply: executes it safely", "Each move goes through the same hold-then-confirm path a driver's own rebooking uses. Chains and cycles are vacated first so one move never blocks another."),
]
scw2, sgap2 = 5.6 * inch, 0.35 * inch
scy2, sch2 = H - MY - 3.2 * inch, 2.0 * inch
for i, (h, b) in enumerate(sch_cards):
    cx = MX + i * (scw2 + sgap2)
    card(cx, scy2, scw2, sch2)
    title(h, cx + 0.3 * inch, scy2 + sch2 - 0.45 * inch, size=15)
    body(b, cx + 0.3 * inch, scy2 + sch2 - 0.8 * inch, size=11.5, max_w=scw2 - 0.6 * inch)
body("Ops-only, never a tool the chat agent can reach for itself: the model still only ever books one "
     "driver's own exception. A person triggers Suggest, reviews the plan, then Apply.",
     MX, scy2 - 0.45 * inch, size=12.5, max_w=11.3 * inch)
c.showPage()

# ---- Slide 6: results table ----
bg(LIGHT)
eyebrow("Scenario run", MX, H - MY - 20)
title("Four drivers, four different days — one correctly escalated", MX, H - MY - 55, size=22, max_w=11.3 * inch)
rows = [
    ("Driver", "Situation", "Outcome"),
    ("DRV013", "Delayed, new ETA given", "Rebooked"),
    ("DRV006", "Delayed, new ETA given", "Rebooked"),
    ("DRV012", "Delayed, new ETA given", "Rebooked"),
    ("DRV015", "Evening traffic, reefer load, ETA past the 21:00 last-start cutoff", "Escalated to operations"),
]
tx, ty, rh = MX, H - MY - 1.3 * inch, 0.5 * inch
colw = [1.6 * inch, 6.8 * inch, 2.9 * inch]
for ri, row in enumerate(rows):
    y = ty - ri * rh
    if ri == 0:
        c.setFont("Helvetica-Bold", 12)
        c.setFillColor(DARK)
    else:
        c.setFont("Helvetica", 12)
        c.setFillColor(MUTED)
    cx = tx
    for ci, cell in enumerate(row):
        c.drawString(cx, y, cell)
        cx += colw[ci]
    c.setStrokeColor(PANEL)
    c.line(tx, y - 10, tx + sum(colw), y - 10)
body("No feasible slot exists for DRV015 before the cutoff — the agent says so plainly and hands off to a "
     "person instead of inventing an answer.", MX, ty - len(rows) * rh - 0.3 * inch, size=12.5, max_w=11.3 * inch)
c.showPage()

# ---- Slide 7: close (dark) ----
bg(DARK)
eyebrow("Try it", MX, H - MY - 20, dark_bg=True)
title("One command to run it, one to host it", MX, H - MY - 55, size=24, color=LIGHT, max_w=11 * inch)
dcw, dgap = 5.6 * inch, 0.35 * inch
dcy, dch = H - MY - 2.9 * inch, 1.5 * inch
dcards = [("Run it locally", "make run → localhost:8000. make run-split: the agent in its AgentCore container. "
                              "make test: 125 tests, no AWS needed."),
          ("Deploy it", "make deploy → AWS ECS Express Mode. make deploy-agentcore → the agent on Bedrock AgentCore.")]
for i, (h, b) in enumerate(dcards):
    cx = MX + i * (dcw + dgap)
    card(cx, dcy, dcw, dch, fill=NAVY2, border=NAVY2B)
    title(h, cx + 0.3 * inch, dcy + dch - 0.4 * inch, size=14, color=LIGHT)
    body(b, cx + 0.3 * inch, dcy + dch - 0.78 * inch, size=11.5, color=MUTEDLIGHT, max_w=dcw - 0.6 * inch, font="Courier")
body("What's not built yet: Postgres at multi-facility scale, the AgentCore runtime on AWS (account access "
     "pending), and WhatsApp or SMS delivery. Ops emails need a Resend key and a verified domain.",
     MX, dcy - 0.4 * inch, size=12, color=MUTEDLIGHT, max_w=11 * inch)
c.showPage()

c.save()
print(f"wrote {OUT}")
