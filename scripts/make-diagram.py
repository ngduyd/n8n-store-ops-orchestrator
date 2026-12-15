#!/usr/bin/env python3
import os
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "docs", "workflow-diagram.png")

W, H = 1600, 1000
BG = "#f5f7fa"
PARENT_FILL = "#ffffff"
PARENT_EDGE = "#2d3a4b"
NODE_FILL = "#e8f0fe"
NODE_EDGE = "#3b6fb6"
SUB_FILL = "#fdf3e3"
SUB_EDGE = "#c4842a"
RESPOND_FILL = "#e7f6ec"
RESPOND_EDGE = "#2f8a4c"
ERROR_FILL = "#fdeaea"
ERROR_EDGE = "#c0392b"
TEXT = "#1c2733"
MUTED = "#4a5a6a"
ARROW = "#2d3a4b"
FONT_DIR = "/usr/share/fonts/TTF"


def load_font(size, bold=False):
    files = ["DejaVuSans-Bold.ttf", "DejaVuSans.ttf"] if bold else ["DejaVuSans.ttf"]
    for name in files:
        path = os.path.join(FONT_DIR, name)
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


F_TITLE = load_font(30, True)
F_SUBTITLE = load_font(17)
F_PARENT = load_font(19, True)
F_NODE = load_font(16, True)
F_SMALL = load_font(14)
F_TINY = load_font(13)


def box(draw, rect, fill, edge, radius=12, width=2):
    draw.rounded_rectangle(rect, radius=radius, fill=fill, outline=edge, width=width)


def centered(draw, box_rect, text, font, fill=TEXT):
    x0, y0, x1, y1 = box_rect
    l, t, r, b = draw.textbbox((0, 0), text, font=font)
    draw.text((x0 + (x1 - x0 - (r - l)) / 2 - l, y0 + (y1 - y0 - (b - t)) / 2 - t), text, font=font, fill=fill)


def wrap(draw, text, font, width):
    words = text.split()
    lines = []
    line = ""
    for word in words:
        candidate = (line + " " + word).strip()
        if draw.textlength(candidate, font=font) <= width or not line:
            line = candidate
        else:
            lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines


def node(draw, rect, label, fill=NODE_FILL, edge=NODE_EDGE, sublabel=None):
    box(draw, rect, fill, edge)
    if sublabel:
        x0, y0, x1, y1 = rect
        for line in wrap(draw, label, F_NODE, x1 - x0 - 20)[:1]:
            draw.text((x0 + 10, y0 + 8), line, font=F_NODE, fill=TEXT)
        y = y0 + 32
        for line in wrap(draw, sublabel, F_TINY, x1 - x0 - 20):
            draw.text((x0 + 10, y), line, font=F_TINY, fill=MUTED)
            y += 17
    else:
        centered(draw, rect, label, F_NODE)


def arrow(draw, points, color=ARROW, width=3, head=12):
    draw.line(points, fill=color, width=width, joint="curve")
    x0, y0 = points[-2]
    x1, y1 = points[-1]
    if x1 == x0:
        d = 1 if y1 > y0 else -1
        draw.polygon([(x1, y1), (x1 - head * 0.6, y1 - d * head), (x1 + head * 0.6, y1 - d * head)], fill=color)
    else:
        d = 1 if x1 > x0 else -1
        draw.polygon([(x1, y1), (x1 - d * head, y1 - head * 0.6), (x1 - d * head, y1 + head * 0.6)], fill=color)


def line(draw, points, color=ARROW, width=3):
    draw.line(points, fill=color, width=width, joint="curve")


def main():
    img = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(img)

    draw.text((40, 24), "Store Ops Orchestrator — workflow map", font=F_TITLE, fill=TEXT)
    draw.text(
        (40, 68),
        "POST /webhook/store-ops → Intake & Normalize → Route by Event Type → one of four Execute Sub-workflow nodes → Aggregate & Record → Respond 200.",
        font=F_SUBTITLE,
        fill=MUTED,
    )

    parent = (40, 108, W - 40, H - 72)
    box(draw, parent, PARENT_FILL, PARENT_EDGE, radius=18, width=3)
    draw.text((66, 124), "Parent: store-ops-orchestrator", font=F_PARENT, fill=TEXT)

    row1_y0, row1_y1 = 160, 244
    wh = (70, row1_y0, 230, row1_y1)
    intake = (290, row1_y0, 530, row1_y1)
    switch = (590, row1_y0, 900, row1_y1)
    attach = (960, row1_y0, 1220, row1_y1)
    respond_422 = (1100, 830, 1520, 910)
    node(draw, wh, "Webhook", sublabel="POST /webhook/store-ops · responseMode: responseNode")
    node(draw, intake, "Intake & Normalize", sublabel="gate: intake · validates type, builds envelope")
    node(draw, switch, "Route by Event Type", sublabel="Switch v3: lead/order · message · feed · approval/report · fallback extra")
    node(draw, attach, "Attach Store Snapshot", sublabel="copies parent stats + approvals into snapshot")
    node(draw, respond_422, "Respond 422 Invalid", fill=ERROR_FILL, edge=ERROR_EDGE, sublabel="unknown type: ok:false status:invalid errors:['unknown_type']")

    cy1 = (row1_y0 + row1_y1) // 2
    arrow(draw, [(wh[2], cy1), (intake[0], cy1)])
    arrow(draw, [(intake[2], cy1), (switch[0], cy1)])
    arrow(draw, [(switch[2], cy1), (attach[0], cy1)])

    sub_y0, sub_y1 = 340, 622
    sub_w = 290
    sub_xs = [70, 400, 730, 1060]
    subs = [
        ("Execute: Lead & Order Router", "sub-lead-order-router", [
            "When Executed by Another Workflow → Kind?",
            "Order path: Order: Validate → Order: Dedup & Route",
            "Lead path: Lead: Validate → Lead: Dedup, Score & Route",
            "Converge on Return Result",
            "Gates: order.validate, order.dedup, order.route,",
            "lead.validate, lead.dedup, lead.score_route",
        ]),
        ("Execute: Inbox Triage", "sub-inbox-triage", [
            "When Executed by Another Workflow → Triage: Normalize",
            "Triage: Normalize → Triage: Classify → Triage: Route",
            "Branches: Result: Spam | Lead | Support | Billing | Other",
            "Converge on Return Result",
            "Gates: triage.normalize, triage.classify,",
            "triage.route, triage.result",
        ]),
        ("Execute: Feed Monitor", "sub-feed-monitor", [
            "When Executed by Another Workflow → Feed: Normalize",
            "Feed: Normalize → Feed: Dedup",
            "Has New Items? → Result: New Items | Result: No Changes",
            "Converge on Return Result",
            "Gates: feed.normalize, feed.dedup, feed.result",
        ]),
        ("Execute: Report & Approval", "sub-report-approval", [
            "When Executed by Another Workflow → Kind?",
            "Approval path: Approval: Decide",
            "Report path: Report: Build",
            "Converge on Return Result",
            "Gates: approval.decide, report.build",
        ]),
    ]

    sub_rects = []
    for x, (title, subname, lines) in zip(sub_xs, subs):
        rect = (x, sub_y0, x + sub_w, sub_y1)
        sub_rects.append(rect)
        box(draw, rect, SUB_FILL, SUB_EDGE, radius=12, width=2)
        draw.text((x + 14, sub_y0 + 10), title, font=F_NODE, fill=TEXT)
        draw.text((x + 14, sub_y0 + 34), subname, font=F_SMALL, fill=SUB_EDGE)
        y = sub_y0 + 64
        for entry in lines:
            for chunk in wrap(draw, entry, F_TINY, sub_w - 28):
                draw.text((x + 14, y), chunk, font=F_TINY, fill=MUTED)
                y += 18
            y += 3

    bus_y = 290
    line(draw, [(745, row1_y1), (745, bus_y)])
    line(draw, [(sub_xs[0] + sub_w // 2, bus_y), (sub_xs[-1] + sub_w // 2, bus_y)])
    for rect in sub_rects:
        cx = (rect[0] + rect[2]) // 2
        arrow(draw, [(cx, bus_y), (cx, sub_y0)])
    draw.text((240, 262), "lead | order → Execute: Lead & Order Router · message → Inbox Triage · feed → Feed Monitor",
              font=F_TINY, fill=MUTED)

    attach_x = 1210
    arrow(draw, [(attach_x, row1_y1), (attach_x, 312), (sub_rects[3][0] + sub_w // 2, 312), (sub_rects[3][0] + sub_w // 2, sub_y0)],
          color=SUB_EDGE, width=3)
    draw.text((1230, 310), "approval | report", font=F_TINY, fill=SUB_EDGE)

    out_bus_y = 664
    agg = (560, 712, 860, 800)
    respond_200 = (1020, 712, 1280, 800)
    for rect in sub_rects:
        cx = (rect[0] + rect[2]) // 2
        line(draw, [(cx, sub_y1), (cx, out_bus_y)])
    line(draw, [(sub_xs[0] + sub_w // 2, out_bus_y), (sub_xs[-1] + sub_w // 2, out_bus_y)])
    agg_cx = (agg[0] + agg[2]) // 2
    arrow(draw, [(agg_cx, out_bus_y), (agg_cx, agg[1])])
    node(draw, agg, "Aggregate & Record", sublabel="merge stats_delta · events_processed +1 · store/apply approvals · gate: aggregate")
    node(draw, respond_200, "Respond 200", fill=RESPOND_FILL, edge=RESPOND_EDGE, sublabel="ok:true · event_id, type, decision, data, approval_id, approval, report, trace")
    arrow(draw, [(agg[2], (agg[1] + agg[3]) // 2), (respond_200[0], (respond_200[1] + respond_200[3]) // 2)])

    line(draw, [(880, row1_y1), (880, 274), (1500, 274), (1500, 870)])
    arrow(draw, [(1500, 870), (respond_422[2], 870)], color=ERROR_EDGE)
    draw.text((900, 252), "fallback (extra): unknown type", font=F_TINY, fill=ERROR_EDGE)

    draw.text((66, H - 58), "Sub-workflows keep dedup state in their own static data (seenLeads, seenOrders, seenFeed); the parent keeps stats and approvals.", font=F_TINY, fill=MUTED)
    draw.text((66, H - 36), "Every error is returned in-band (decision + failing gate ok:false); only an unknown event type returns HTTP 422.", font=F_TINY, fill=MUTED)

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    img.save(OUT)
    print(OUT)


if __name__ == "__main__":
    main()
