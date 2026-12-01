"""Compile the Markdown architecture document (doc/*.md) + diagrams into a PDF with ReportLab.

Supports: #..#### headings, paragraphs, **bold**, `code`, bullet/numbered lists (2-level),
pipe tables, fenced code blocks, images ![caption](file.png) (wide ones on landscape pages),
cover page, table of contents, PDF outline, running header/footer.
"""
import glob, os, re, sys
from PIL import Image as PILImage
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT, TA_CENTER
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (BaseDocTemplate, Frame, PageTemplate, Paragraph, Spacer, Table, TableStyle,
                                Image, PageBreak, NextPageTemplate, KeepTogether, XPreformatted, CondPageBreak)
from reportlab.platypus.tableofcontents import TableOfContents

DOC_DIR, IMG_DIR = "doc", "diagrams"
OUT = sys.argv[1] if len(sys.argv) > 1 else "Klara-Software-Architecture-v1.0.pdf"
DPI = 170
FONT_DIR = "/usr/share/fonts/truetype/dejavu/"
pdfmetrics.registerFont(TTFont("DV", FONT_DIR + "DejaVuSans.ttf"))
pdfmetrics.registerFont(TTFont("DV-B", FONT_DIR + "DejaVuSans-Bold.ttf"))
pdfmetrics.registerFont(TTFont("DV-I", FONT_DIR + "DejaVuSans-Oblique.ttf"))
pdfmetrics.registerFont(TTFont("DV-BI", FONT_DIR + "DejaVuSans-BoldOblique.ttf"))
pdfmetrics.registerFont(TTFont("DVM", FONT_DIR + "DejaVuSansMono.ttf"))
pdfmetrics.registerFontFamily("DV", normal="DV", bold="DV-B", italic="DV-I", boldItalic="DV-BI")

ACCENT = colors.HexColor("#2B6CB0"); INK = colors.HexColor("#1A202C"); MUTED = colors.HexColor("#4A5568")
PAGE_P, PAGE_L = A4, landscape(A4)
M = 18 * mm
PW = PAGE_P[0] - 2 * M            # portrait text width
LW, LH = PAGE_L[0] - 2 * M, PAGE_L[1] - 2 * M - 14 * mm

S = {
    "body": ParagraphStyle("body", fontName="DV", fontSize=9.2, leading=12.6, textColor=INK, spaceAfter=5),
    "h1": ParagraphStyle("h1", fontName="DV-B", fontSize=16, leading=20, textColor=ACCENT, spaceBefore=6, spaceAfter=8),
    "h2": ParagraphStyle("h2", fontName="DV-B", fontSize=12.5, leading=16, textColor=INK, spaceBefore=10, spaceAfter=5),
    "h3": ParagraphStyle("h3", fontName="DV-B", fontSize=10.5, leading=14, textColor=MUTED, spaceBefore=8, spaceAfter=4),
    "cell": ParagraphStyle("cell", fontName="DV", fontSize=7.6, leading=9.6, textColor=INK),
    "cellh": ParagraphStyle("cellh", fontName="DV-B", fontSize=7.6, leading=9.6, textColor=colors.white),
    "caption": ParagraphStyle("caption", fontName="DV-I", fontSize=8.2, leading=10.5, textColor=MUTED, alignment=TA_CENTER, spaceBefore=3, spaceAfter=10),
    "code": ParagraphStyle("code", fontName="DVM", fontSize=7.3, leading=9.2, textColor=INK),
    "bullet": ParagraphStyle("bullet", fontName="DV", fontSize=9.2, leading=12.6, textColor=INK, leftIndent=12, bulletIndent=2, spaceAfter=2.5),
    "bullet2": ParagraphStyle("bullet2", fontName="DV", fontSize=9.0, leading=12.2, textColor=INK, leftIndent=26, bulletIndent=15, spaceAfter=2),
    "toc1": ParagraphStyle("toc1", fontName="DV-B", fontSize=9.5, leading=13, leftIndent=0),
    "toc2": ParagraphStyle("toc2", fontName="DV", fontSize=8.6, leading=11, leftIndent=14),
}

EMOJI = {"❤️": "Like", "❤": "Like", "👎": "Dislike", "➕": "Save", "⏭": "Skip", "️": ""}

def inline(text):
    for k, v in EMOJI.items():
        text = text.replace(k, v)
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    codes = []
    def keep(m):
        codes.append(m.group(1)); return f"\x00{len(codes)-1}\x00"
    text = re.sub(r"`([^`]+)`", keep, text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"(?<![\w*])\*([^*\n]+)\*(?![\w*])", r"<i>\1</i>", text)
    text = re.sub(r"\x00(\d+)\x00", lambda m: '<font face="DVM" size="-0.5" color="#2D3748">' + codes[int(m.group(1))] + "</font>", text)
    return text

class Doc(BaseDocTemplate):
    def __init__(self, fn):
        super().__init__(fn, pagesize=PAGE_P, leftMargin=M, rightMargin=M, topMargin=M + 6 * mm, bottomMargin=M,
                         title="Klara — Software Architecture Specification v1.0", author="Klara project",
                         subject="Module design, data, state flows, performance, implementation, maintenance")
        fp = Frame(M, M, PW, PAGE_P[1] - 2 * M - 6 * mm, id="fp")
        fl = Frame(M, M, LW, PAGE_L[1] - 2 * M - 6 * mm, id="fl")
        self.addPageTemplates([
            PageTemplate("cover", [Frame(M, M, PW, PAGE_P[1] - 2 * M, id="fc")], onPage=self.cover_bg, pagesize=PAGE_P),
            PageTemplate("portrait", [fp], onPage=self.decor, pagesize=PAGE_P),
            PageTemplate("landscape", [fl], onPage=self.decor, pagesize=PAGE_L),
        ])
        self.heading_count = 0

    def beforeDocument(self):
        self.heading_count = 0

    def cover_bg(self, c, d):
        c.saveState(); c.setFillColor(ACCENT); c.rect(0, PAGE_P[1] - 70 * mm, PAGE_P[0], 70 * mm, fill=1, stroke=0); c.restoreState()

    def decor(self, c, d):
        w, h = c._pagesize
        c.saveState(); c.setFont("DV", 7.5); c.setFillColor(MUTED)
        c.drawString(M, h - M + 1 * mm, "Klara — Software Architecture Specification v1.0 (draft)")
        c.drawRightString(w - M, h - M + 1 * mm, "14 November 2026")
        c.setStrokeColor(colors.HexColor("#CBD5E0")); c.line(M, h - M - 0.5 * mm, w - M, h - M - 0.5 * mm)
        c.drawRightString(w - M, M - 7 * mm, f"Page {d.page}")
        c.restoreState()

    def afterFlowable(self, f):
        if isinstance(f, Paragraph) and getattr(f, "_toc_level", None) is not None:
            lvl, txt = f._toc_level, f.getPlainText()
            key = f"h{self.heading_count}"; self.heading_count += 1
            self.canv.bookmarkPage(key)
            self.canv.addOutlineEntry(txt, key, level=lvl, closed=lvl > 0)
            self.notify("TOCEntry", (lvl, txt, self.page, key))

def heading(text, level):
    style = {1: "h1", 2: "h2", 3: "h3"}[level]
    p = Paragraph(inline(text), S[style])
    p._toc_level = {1: 0, 2: 1}.get(level)
    return p

def make_table(rows):
    ncol = max(len(r) for r in rows)
    rows = [r + [""] * (ncol - len(r)) for r in rows]
    fs = 7.6 if ncol <= 6 else (6.9 if ncol <= 8 else 6.2)
    cs = ParagraphStyle("c", parent=S["cell"], fontSize=fs, leading=fs * 1.27)
    hs = ParagraphStyle("h", parent=S["cellh"], fontSize=fs, leading=fs * 1.27)
    # column widths proportional to content length (sqrt-damped), with minimums
    lens = [max(len(re.sub(r"[`*]", "", r[i])) for r in rows) for i in range(ncol)]
    weights = [max(4, min(l, 60)) ** 0.8 for l in lens]
    tot = sum(weights); widths = [PW * w / tot for w in weights]
    minw = 12 * mm if ncol <= 8 else 9 * mm
    from reportlab.pdfbase.pdfmetrics import stringWidth
    def longest_word(i):
        words = [w for r in rows for w in re.sub(r"[`*]", "", r[i]).split()]
        return min(max((stringWidth(w, "DV-B", fs) for w in words), default=0) + 8, 30 * mm)
    floors = [max(minw, longest_word(i)) for i in range(ncol)]
    if sum(floors) > PW:
        floors = [f * PW / sum(floors) for f in floors]
    # distribute remaining width by content weight on top of floors
    rest = PW - sum(floors)
    widths = [f + rest * w / tot for f, w in zip(floors, weights)]
    data = [[Paragraph(inline(c), hs if i == 0 else cs) for c in r] for i, r in enumerate(rows)]
    t = Table(data, colWidths=widths, repeatRows=1, hAlign="LEFT")
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), ACCENT), ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F4F6FA")]),
        ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#CBD5E0")),
        ("LEFTPADDING", (0, 0), (-1, -1), 3.5), ("RIGHTPADDING", (0, 0), (-1, -1), 3.5),
        ("TOPPADDING", (0, 0), (-1, -1), 2.2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.2)]))
    return [t, Spacer(1, 7)]

def make_code(lines):
    out = []
    for ln in lines:
        while len(ln) > 118:
            out.append(ln[:118]); ln = "    " + ln[118:]
        out.append(ln)
    txt = "\n".join(out).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    x = XPreformatted(txt, S["code"])
    t = Table([[x]], colWidths=[PW], hAlign="LEFT")
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F7FAFC")),
                           ("BOX", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E0")),
                           ("LEFTPADDING", (0, 0), (-1, -1), 6), ("TOPPADDING", (0, 0), (-1, -1), 4),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
    return [t, Spacer(1, 7)]

def make_figure(caption, fn, state):
    path = os.path.join(IMG_DIR, fn)
    wpx, hpx = PILImage.open(path).size
    w_in, h_in = wpx / DPI * 72, hpx / DPI * 72          # natural size in points
    portrait_scale = min(1.0, PW / w_in, (PAGE_P[1] - 2 * M - 40 * mm) / h_in)
    cap = Paragraph(inline(caption), S["caption"])
    if portrait_scale >= 0.70:
        img = Image(path, width=w_in * portrait_scale, height=h_in * portrait_scale)
        return [KeepTogether([img, cap])]
    s = min(1.0, LW / w_in, LH / h_in)
    img = Image(path, width=w_in * s, height=h_in * s)
    return [NextPageTemplate("landscape"), PageBreak(), img, cap, NextPageTemplate("portrait"), PageBreak()]

def parse(md):
    story, lines, i = [], md.split("\n"), 0
    para, state = [], {}
    def flush():
        if para:
            story.append(Paragraph(inline(" ".join(para)), S["body"])); para.clear()
    while i < len(lines):
        ln = lines[i]
        if ln.startswith("```"):
            flush(); j = i + 1; block = []
            while j < len(lines) and not lines[j].startswith("```"):
                block.append(lines[j]); j += 1
            story += make_code(block); i = j + 1; continue
        if ln.startswith("|"):
            flush(); rows = []
            while i < len(lines) and lines[i].startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
                    rows.append(cells)
                i += 1
            story += make_table(rows); continue
        m = re.match(r"!\[(.*?)\]\((.*?)\)", ln.strip())
        if m:
            flush(); story += make_figure(m.group(1), os.path.basename(m.group(2)), state); i += 1; continue
        m = re.match(r"^(#{1,4})\s+(.*)", ln)
        if m:
            flush(); lvl = len(m.group(1))
            if lvl == 1:
                i += 1; continue           # document title handled by cover
            if lvl == 2:
                story.append(CondPageBreak(60 * mm))
            story.append(heading(m.group(2), min(lvl - 1, 3))); i += 1; continue
        m = re.match(r"^(\s*)(-|\d+\.)\s+(.*)", ln)
        if m:
            flush(); indent = len(m.group(1)); marker = m.group(2)
            text = m.group(3); j = i + 1
            while j < len(lines) and lines[j].startswith(" " * (indent + 2)) and not re.match(r"^\s*(-|\d+\.)\s", lines[j]):
                text += " " + lines[j].strip(); j += 1
            style = S["bullet2"] if indent >= 2 else S["bullet"]
            bullet = "•" if marker == "-" else marker
            story.append(Paragraph(inline(text), style, bulletText=bullet)); i = j; continue
        if not ln.strip():
            flush(); i += 1; continue
        para.append(ln.strip()); i += 1
    flush()
    return story

def cover():
    title = ParagraphStyle("t", fontName="DV-B", fontSize=26, leading=32, textColor=colors.white)
    sub = ParagraphStyle("s", fontName="DV", fontSize=12.5, leading=17, textColor=colors.white)
    meta = ParagraphStyle("m", fontName="DV", fontSize=10, leading=15, textColor=INK)
    rows = [["Document", "Software Architecture Specification"], ["System", "Klara — Discord music bot, landing site, dashboard"],
            ["Version", "1.0 (draft for review)"], ["Date", "14 November 2026"],
            ["Supersedes", "design/klara-app-design.md v0.1"],
            ["Companions", "requirements/klara-bot-requirements-v0.md · deployment/docker-deployment.md"],
            ["Scope", "Architecture style, module separation and dependencies, contracts, media-source strategy, data model and ERDs, state flows, runtime scenarios, design patterns, performance and specification assumptions, security, observability, implementation plan, maintenance risks"]]
    t = Table([[Paragraph(f"<b>{a}</b>", meta), Paragraph(inline(b), meta)] for a, b in rows], colWidths=[35 * mm, PW - 35 * mm])
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 0), (-1, -1), 0.3, colors.HexColor("#CBD5E0")),
                           ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    return [Spacer(1, 14 * mm), Paragraph("Klara", title), Paragraph("Software Architecture Specification", title),
            Spacer(1, 4 * mm), Paragraph("Modular monolith · PostgreSQL event log · Docker Swarm + Cloudflare Tunnel", sub),
            Spacer(1, 40 * mm), t, NextPageTemplate("portrait"), PageBreak()]

def main():
    md = "\n".join(open(f, encoding="utf-8").read() for f in sorted(glob.glob(os.path.join(DOC_DIR, "*.md"))))
    toc = TableOfContents(); toc.levelStyles = [S["toc1"], S["toc2"]]; toc.dotsMinLevel = 0
    story = cover() + [Paragraph("Contents", S["h1"]), toc, PageBreak()] + parse(md)
    Doc(OUT).multiBuild(story)
    print("written", OUT)

if __name__ == "__main__":
    main()
