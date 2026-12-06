"""Builds docs/ARC-User-Guide.pdf: how the app works, step by step.

Rebuild after changing the app (from the arc folder):
    uv run --no-project --with reportlab python docs/make_guide.py
Uses the Arial fonts that ship with macOS and the ARC logo in ui/brand/.
Build: uv run --no-project --with reportlab --with svglib python docs/make_guide.py
 Pass another output path as the first argument if needed.
"""
import sys
from pathlib import Path
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.graphics.shapes import Drawing, Rect, String, Line, Polygon
from reportlab.platypus import (BaseDocTemplate, Frame, PageTemplate, Paragraph, Spacer, Table, TableStyle,
                                PageBreak, KeepTogether, NextPageTemplate, Flowable)

OUT = sys.argv[1] if len(sys.argv) > 1 else str(Path(__file__).with_name("ARC-User-Guide.pdf"))
F = "/System/Library/Fonts/Supplemental/"
pdfmetrics.registerFont(TTFont("Arial", F + "Arial.ttf"))
pdfmetrics.registerFont(TTFont("Arial-Bold", F + "Arial Bold.ttf"))
pdfmetrics.registerFont(TTFont("Arial-Italic", F + "Arial Italic.ttf"))
pdfmetrics.registerFontFamily("Arial", normal="Arial", bold="Arial-Bold", italic="Arial-Italic", boldItalic="Arial-Bold")

ACCENT = colors.HexColor("#11425D")   # Neptune's Wrath (readable on paper)
LIME = colors.HexColor("#DDFF55")     # Isotonic Water (on the dark cover only)
INK = colors.HexColor("#0A2230")
DIM = colors.HexColor("#4C5E6B")
RULE = colors.HexColor("#DCD7DF")
SOFT = colors.HexColor("#F6F2E8")   # Cheviot
WARN_BG = colors.HexColor("#FBF3E2")
WARN = colors.HexColor("#A87410")
DARK = colors.HexColor("#002233")   # Midnight Dreams

PAGE_W, PAGE_H = A4
M = 20 * mm

s = {}
s["body"] = ParagraphStyle("body", fontName="Arial", fontSize=10, leading=14.5, textColor=INK, spaceAfter=6)
s["lede"] = ParagraphStyle("lede", parent=s["body"], fontSize=11.5, leading=16.5, textColor=DIM, spaceAfter=10)
s["h1"] = ParagraphStyle("h1", fontName="Arial-Bold", fontSize=22, leading=26, textColor=INK, spaceBefore=0, spaceAfter=4)
s["eyebrow"] = ParagraphStyle("eyebrow", fontName="Arial-Bold", fontSize=8.5, leading=11, textColor=ACCENT, spaceAfter=4)
s["h2"] = ParagraphStyle("h2", fontName="Arial-Bold", fontSize=13, leading=17, textColor=INK, spaceBefore=12, spaceAfter=5)
s["h3"] = ParagraphStyle("h3", fontName="Arial-Bold", fontSize=10.5, leading=14, textColor=INK, spaceBefore=8, spaceAfter=3, keepWithNext=1)
s["h2"].keepWithNext = 1
s["bullet"] = ParagraphStyle("bullet", parent=s["body"], leftIndent=12, bulletIndent=2, spaceAfter=3)
s["step"] = ParagraphStyle("step", parent=s["body"], spaceAfter=0)
s["small"] = ParagraphStyle("small", parent=s["body"], fontSize=8.5, leading=12, textColor=DIM)
s["code"] = ParagraphStyle("code", fontName="Courier", fontSize=8.6, leading=11.5, textColor=INK)
s["cell"] = ParagraphStyle("cell", parent=s["body"], fontSize=9, leading=12.5, spaceAfter=0)
s["cellb"] = ParagraphStyle("cellb", parent=s["cell"], fontName="Arial-Bold")
s["toc"] = ParagraphStyle("toc", parent=s["body"], fontSize=10.5, leading=19, spaceAfter=0)


def P(t, st="body"):
    return Paragraph(t, s[st])


def bullets(items, st="bullet"):
    return [Paragraph(i, s[st], bulletText="•") for i in items]


def steps(items):
    """Numbered steps in a two-column table with accent numbers."""
    rows = [[Paragraph(f"<font color='#E2501A'><b>{i}</b></font>", s["step"]), Paragraph(t, s["step"])]
            for i, t in enumerate(items, 1)]
    t = Table(rows, colWidths=[8 * mm, PAGE_W - 2 * M - 8 * mm])
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                           ("RIGHTPADDING", (0, 0), (-1, -1), 4), ("TOPPADDING", (0, 0), (-1, -1), 2.5),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5)]))
    return t


def box(text, kind="note"):
    bg, edge, label = {"note": (SOFT, DIM, "Note"), "warn": (WARN_BG, WARN, "Good to know"),
                       "tip": (SOFT, ACCENT, "Tip")}[kind]
    t = Table([[Paragraph(f"<b><font color='{edge.hexval().replace('0x', '#')}'>{label}.</font></b> {text}", s["cell"])]],
              colWidths=[PAGE_W - 2 * M])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), bg), ("LINEBEFORE", (0, 0), (0, -1), 2.2, edge),
                           ("LEFTPADDING", (0, 0), (-1, -1), 9), ("RIGHTPADDING", (0, 0), (-1, -1), 9),
                           ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    return KeepTogether([Spacer(1, 3), t, Spacer(1, 6)])


def table(rows, widths, head=True):
    data = [[Paragraph(c, s["cellb"] if (head and r == 0) or c_i == 0 and not head else s["cell"]) for c_i, c in enumerate(row)]
            for r, row in enumerate(rows)]
    t = Table(data, colWidths=widths, repeatRows=1 if head else 0)
    st = [("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 0), (-1, -1), 0.4, RULE),
          ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5),
          ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]
    if head:
        st += [("BACKGROUND", (0, 0), (-1, 0), SOFT), ("LINEBELOW", (0, 0), (-1, 0), 0.8, INK)]
    t.setStyle(TableStyle(st))
    return t


def code(lines):
    t = Table([[Paragraph(l.replace(" ", "&nbsp;").replace("<", "&lt;"), s["code"])] for l in lines], colWidths=[PAGE_W - 2 * M])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), SOFT), ("LEFTPADDING", (0, 0), (-1, -1), 8),
                           ("TOPPADDING", (0, 0), (-1, -1), 1.2), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.2),
                           ("TOPPADDING", (0, 0), (-1, 0), 6), ("BOTTOMPADDING", (0, -1), (-1, -1), 6)]))
    return KeepTogether([t, Spacer(1, 8)])


def chapter(num, eyebrow, title, lede):
    return [PageBreak(), P(f"STEP {num} · {eyebrow}" if num else eyebrow, "eyebrow"), P(title, "h1"),
            Rule(), P(lede, "lede")]


class Rule(Flowable):
    def __init__(self, w=None, color=ACCENT, thick=1.6, space=8):
        super().__init__()
        self.w, self.color, self.thick, self.space = w, color, thick, space

    def wrap(self, aw, ah):
        self.aw = aw
        return aw, self.space + 4

    def draw(self):
        self.canv.setStrokeColor(self.color)
        self.canv.setLineWidth(self.thick)
        self.canv.line(0, self.space, 28 * mm, self.space)


def workflow():
    w = PAGE_W - 2 * M
    d = Drawing(w, 150)
    labels = [("1", "Overview", "add folders, scan,\nanalyse"), ("2", "Library", "browse, search,\ncorrect tags"),
              ("3", "Track DNA", "one track in depth,\ncorrect values"), ("4", "Explorer", "filter, similar,\ntags & crates"),
              ("5", "Set Architect", "brief, spine,\nplace tracks"), ("6", "Transition Lab", "score, mix points,\nhear the mix"),
              ("7", "Rekordbox & USB", "Rekordbox, M3U8,\nUSB, backups")]
    n = 4
    bw, bh, gx = (w - (n - 1) * 10) / n, 52, 10
    for i, (num, name, sub) in enumerate(labels):
        row, col = divmod(i, n)
        x = col * (bw + gx) + (row * (bw + gx) / 2)
        y = 150 - 8 - bh - row * (bh + 26)
        d.add(Rect(x, y, bw, bh, rx=4, ry=4, fillColor=SOFT if i not in (0, 6) else colors.HexColor("#C0D6EA"),
                   strokeColor=ACCENT if i in (0, 6) else RULE, strokeWidth=1))
        d.add(String(x + 8, y + bh - 15, num, fontName="Arial-Bold", fontSize=10, fillColor=ACCENT))
        d.add(String(x + 20, y + bh - 15, name, fontName="Arial-Bold", fontSize=10, fillColor=INK))
        for k, line in enumerate(sub.split("\n")):
            d.add(String(x + 8, y + bh - 30 - k * 10.5, line, fontName="Arial", fontSize=8, fillColor=DIM))
        if i < len(labels) - 1 and (i + 1) % n:
            ax = x + bw + 1.5
            d.add(Line(ax, y + bh / 2, ax + gx - 3, y + bh / 2, strokeColor=ACCENT, strokeWidth=1))
            d.add(Polygon([ax + gx - 3, y + bh / 2 + 2.5, ax + gx - 0.5, y + bh / 2, ax + gx - 3, y + bh / 2 - 2.5],
                          fillColor=ACCENT, strokeColor=ACCENT))
    # wrap arrow from box 4 down to row 2
    x4 = 3 * (bw + gx) + bw / 2
    y4 = 150 - 8 - bh
    x5 = 0 * (bw + gx) + (bw + gx) / 2 + bw / 2
    d.add(Line(x4, y4, x4, y4 - 13, strokeColor=ACCENT, strokeWidth=1))
    d.add(Line(x4, y4 - 13, x5, y4 - 13, strokeColor=ACCENT, strokeWidth=1))
    d.add(Line(x5, y4 - 13, x5, y4 - 23, strokeColor=ACCENT, strokeWidth=1))
    d.add(Polygon([x5 - 2.5, y4 - 21, x5, y4 - 25.5, x5 + 2.5, y4 - 21], fillColor=ACCENT, strokeColor=ACCENT))
    return d


# ----------------------------------------------------------------- page decoration ---
LOGO = Path(__file__).resolve().parent.parent / "ui" / "brand" / "arc-yellow.svg"


def draw_logo(c, x, y, width):
    """The ARC wordmark (ui/brand/arc-yellow.svg) with its letters' bottom-left at (x, y), `width` wide."""
    from svglib.svglib import svg2rlg
    from reportlab.graphics import renderPDF
    d = svg2rlg(str(LOGO))
    k = width / 191.5                       # the letters span x 45-236.5 and y 118-163.6 of the 283.5 box
    d.scale(k, k)
    renderPDF.draw(d, c, x - 45 * k, y - (283.5 - 163.6) * k)


def cover(c, doc):
    c.saveState()
    c.setFillColor(DARK)
    c.rect(0, 0, PAGE_W, PAGE_H, fill=1, stroke=0)
    draw_logo(c, M, PAGE_H - 48 * mm, 42 * mm)
    c.setFillColor(colors.HexColor("#F6F2E8"))
    c.setFont("Arial-Bold", 38)
    c.drawString(M, PAGE_H - 105 * mm, "How the app works")
    c.setFont("Arial", 16)
    c.setFillColor(colors.HexColor("#C0D6EA"))
    c.drawString(M, PAGE_H - 117 * mm, "A step-by-step guide, from your music folders to Rekordbox")
    c.setStrokeColor(LIME)
    c.setLineWidth(2)
    c.line(M, PAGE_H - 127 * mm, M + 28 * mm, PAGE_H - 127 * mm)
    c.setFont("Arial", 9.5)
    c.setFillColor(colors.HexColor("#8FA6B8"))
    y = 38 * mm
    for line in ["Local and offline · macOS on Apple Silicon", "Engine 0.5.2 · December 2026 · covers Phases 2–6 and 8",
                 "Music files are only moved (to the Trash) when you remove a duplicate yourself."]:
        c.drawString(M, y, line)
        y -= 14
    c.restoreState()


def page(c, doc):
    c.saveState()
    c.setFont("Arial", 8)
    c.setFillColor(DIM)
    c.drawString(M, 12 * mm, "ARC · How the app works")
    c.drawRightString(PAGE_W - M, 12 * mm, str(doc.page))
    c.setStrokeColor(RULE)
    c.setLineWidth(0.5)
    c.line(M, 15.5 * mm, PAGE_W - M, 15.5 * mm)
    c.restoreState()


doc = BaseDocTemplate(OUT, pagesize=A4, leftMargin=M, rightMargin=M, topMargin=M, bottomMargin=22 * mm,
                      title="ARC: How the app works", author="ARC",
                      subject="Step-by-step user guide")
frame = Frame(M, 22 * mm, PAGE_W - 2 * M, PAGE_H - M - 22 * mm, id="f", leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
doc.addPageTemplates([PageTemplate("cover", [frame], onPage=cover), PageTemplate("page", [frame], onPage=page)])

W = PAGE_W - 2 * M
story = [NextPageTemplate("page"), PageBreak()]

# ----------------------------------------------------------------- contents ---
story += [P("CONTENTS", "eyebrow"), P("What's in this guide", "h1"), Rule(), Spacer(1, 6)]
toc = [("", "The app in one page", "what it does, the seven screens, the rules it keeps"),
       ("", "Install and start", "first-time setup, starting the app, where your data lives"),
       ("1", "Overview", "add music folders, scan, analyse, check library health"),
       ("2", "Library", "browse, search and correct tags"),
       ("3", "Track DNA", "everything measured about one track, and how to correct it"),
       ("4", "Explorer", "filters, similar tracks, overlooked tracks, tags and crates"),
       ("5", "Set Architect", "a brief, a spine of target curves, explained recommendations"),
       ("6", "Transition Lab", "every transition scored, mix points, audio preview, Mix mode"),
       ("7", "Rekordbox & USB", "Rekordbox import, Rekordbox XML, M3U8, USB preparation, backups"),
       ("", "Your data and safety", "what is never changed, backups and recovery"),
       ("", "Limits to know about", "what isn't measured perfectly or isn't confirmed yet"),
       ("", "Reference", "command line, glossary")]
rows = [[Paragraph(f"<font color='#E2501A'><b>{n}</b></font>", s["toc"]), Paragraph(f"<b>{t}</b>", s["toc"]),
         Paragraph(f"<font color='#5C5A55'>{d}</font>", s["toc"])] for n, t, d in toc]
t = Table(rows, colWidths=[9 * mm, 42 * mm, W - 51 * mm])
t.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.4, RULE), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                       ("LEFTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
story += [t]

# ----------------------------------------------------------------- overview ---
story += [PageBreak(), P("OVERVIEW", "eyebrow"), P("The app in one page", "h1"), Rule(),
          P("ARC analyses the music in your folders and helps you prepare DJ sets: what each track sounds "
            "like, which tracks belong together, how a set should rise and fall, and how two tracks will sound when you mix "
            "them. It runs entirely on your Mac. The finished set goes to Rekordbox as a playlist with cue points.", "lede"),
          P("The seven screens, in the order you use them", "h2"), workflow(), Spacer(1, 6),
          P("You work left to right the first time: add your folders and let the analysis run once (about an hour for "
            "1,000 tracks), then explore, build a set, check its transitions and export it. After that, new tracks are "
            "analysed in seconds and you can jump between screens freely."),
          P("Two parts working together", "h2"),
          *bullets(["<b>The app window</b> (the screens in this guide), a native macOS app.",
                    "<b>The engine</b>, a local analysis service the app starts by itself and stops when you quit. It "
                    "only listens on your own Mac (127.0.0.1), so nothing is reachable from the network."]),
          P("The rules it keeps", "h2"),
          table([["Rule", "What it means for you"],
                 ["Your music is read-only", "Files are only ever opened for reading. Edits you make (titles, BPM, key, mood…) "
                  "are stored in the app's database as corrections layered on top of the file tags. The only exception: a "
                  "duplicate you choose to remove is moved to the Trash, and can be restored."],
                 ["Nothing leaves your Mac", "No account, no cloud, no API key. The only download is the analysis models, "
                  "once, at setup."],
                 ["No invented values", "Every BPM, key, energy or mood value is measured from the audio and shows its "
                  "confidence. A track that isn't analysed says so. BPM and key written by other software are labelled "
                  "<i>tag</i> or <i>rekordbox</i> and kept separate."],
                 ["Explanations, not verdicts", "Every recommendation and score lists its reasons and its problems."],
                 ["You decide", "Every musical value can be corrected, every flag can be accepted as intentional, "
                  "and nothing is placed in a set unless you place it."],
                 ["Rekordbox is never written", "Its library is read from a copy. Sets go to Rekordbox as an XML file "
                  "that you import yourself."]], [42 * mm, W - 42 * mm])]

# ----------------------------------------------------------------- install ---
story += [PageBreak(), P("GETTING STARTED", "eyebrow"), P("Install and start", "h1"), Rule(),
          P("Download ARC, drag it to Applications, and open it. Everything it needs is inside the app.", "lede"),
          P("Install the downloaded app", "h2"),
          *bullets(["Download the <i>.dmg</i> from the latest release: "
                    "<font face='Courier'>github.com/josephkatsitadze/arc/releases/latest</font>. It needs a Mac with "
                    "Apple Silicon (M1 or later).",
                    "Open the <i>.dmg</i> and drag <b>ARC</b> onto <b>Applications</b>.",
                    "<b>The first time only:</b> macOS refuses to open ARC, because it is not signed with a paid Apple "
                    "Developer ID. Open <b>System Settings → Privacy &amp; Security</b>, scroll to the message about ARC, "
                    "click <b>Open Anyway</b> and confirm.",
                    "If macOS says the app <i>is damaged</i>, run "
                    "<font face='Courier'>xattr -dr com.apple.quarantine /Applications/ARC.app</font> in Terminal once, "
                    "then open it again.",
                    "Optional: <font face='Courier'>brew install ffmpeg</font> for the Transition Lab's audio previews and "
                    "rare file formats. Everything else works without it."]),
          box("The app carries its own analysis engine and the pretrained models (from the Essentia project, "
              "essentia.upf.edu, CC BY-NC-SA 4.0). It works offline and sends nothing about your library anywhere. "
              "Your data lives outside the app (below), so a newer version can replace it without losing anything.", "note"),
          P("Building it yourself (developers)", "h2"),
          code(["cd arc/engine && uv sync --all-extras   # engine + analysis",
                "uv run python -m djint models download             # models, ~34 MB",
                "cd ../ui && npm install && npx tauri dev            # run while developing",
                "cd .. && ./scripts/build-macos.sh                   # the downloadable .app and .dmg"]),
          P("A development build runs the engine from the project's <font face='Courier'>engine/.venv</font>. If you see "
            "<i>“The analysis engine is not reachable”</i>, start it by hand with "
            "<font face='Courier'>cd engine &amp;&amp; uv run python -m djint serve</font> and the app connects to it."),
          P("Where your data lives", "h2"),
          table([["What", "Where"],
                 ["Database (everything you do in the app)", "~/Library/Application Support/ARC DJ/library.db"],
                 ["Analysis files (waveforms, curves, sound fingerprints)", "…/ARC DJ/features/"],
                 ["Backups of the database", "…/ARC DJ/backups/ (newest 20)"],
                 ["Copies of Rekordbox's database read by imports", "…/ARC DJ/rekordbox/ (newest 3)"],
                 ["Rendered transition previews (a cache)", "…/ARC DJ/previews/ (newest 40)"],
                 ["Analysis models", "…/ARC DJ/models/"],
                 ["Exports", "~/Music/ARC Exports/ unless you choose another place"],
                 ["Log", "~/Library/Logs/ARC DJ/engine.log"]], [70 * mm, W - 70 * mm])]

# ----------------------------------------------------------------- 1 dashboard ---
story += chapter(1, "OVERVIEW", "Add your music and analyse it",
                 "The Overview page is where your library comes in. You add folders once; after that, a rescan picks up new, "
                 "changed, moved and missing files, and the analysis only processes what's new.")
story += [P("Add folders and scan", "h2"),
          steps(["Open <b>Overview</b> in the sidebar (the app starts there).",
                 "Under <b>Library folders</b>, click <b>Add folder…</b> and choose a folder that holds music "
                 "(for example <i>~/Music/DJ Library</i>). Sub-folders are included. Add as many folders as you like.",
                 "Click <b>Scan all</b>. The sidebar shows progress. The scan reads tags, technical details (format, "
                 "sample rate, bit depth) and artwork from FLAC, WAV, AIFF, MP3, M4A/AAC/ALAC, OGG, Opus and WMA.",
                 "Later, <b>Rescan</b> a single folder or scan all again. Unchanged files are skipped, so a rescan of "
                 "1,000 tracks takes about a second. A moved or renamed file is recognised and keeps all its analysis."]),
          P("Needs your attention", "h2"),
          P("At the top of the Overview, a short list shows anything that needs you: new tracks not analysed yet, files made "
            "from a lossy source, duplicate files and unreadable files. Each item has one button that takes you straight to "
            "the fix. When nothing needs you, it says <i>All good</i>."),
          P("Analyse", "h2"),
          steps(["Under <b>Audio analysis</b>, click <b>Analyse library</b> (later: <b>Analyse N new tracks</b>, or <b>All tracks analysed</b> when there is nothing to do). It runs in the background on 10 of the M2 Max's cores; "
                 "the sidebar shows tracks done and the time left. The app stays usable while it runs.",
                 "Stage one (signal analysis) measures BPM and beat grid, key, loudness, the 3-band waveform, energy "
                 "and drive per bar, groove, and the song structure. Stage two (the models) adds mood, vocals, style "
                 "and the sound fingerprint used for similarity.",
                 "To pause, click <b>Stop after current tracks</b>. Starting again continues where it stopped. "
                 "<b>Re-analyse all</b> is only needed after an analysis update."]),
          box("On this library: about 16 minutes for the signal analysis and 40 minutes for the models, for 1,045 tracks. "
              "This happens once; new tracks take seconds each.", "note"),
          P("Read the health panels", "h2"),
          *bullets(["<b>Library health</b>: formats, resolutions, genre tags and how much of the library is analysed.",
                    "<b>Check against your existing tags</b>: compares the BPM and key the app measured with the ones "
                    "written in your files by other software, and lists the disagreements so you can listen and decide.",
                    "<b>Lossless check</b>: which files are really lossless. See below.",
                    "<b>Duplicates</b>: files with identical audio (same recording, even with different tags or names). "
                    "<b>Review and move extra copies to the Trash</b> opens Explorer › Duplicates.",
                    "<b>Unreadable files</b>: files that couldn't be read, with the reason. Fix or remove them and rescan.",
                    "<b>Scan history</b>, and <b>Back up database now</b> for a manual backup."]),
          P("Is it really lossless?", "h2"),
          P("Looks for the steep high-frequency cut-off that MP3 and AAC encoders leave (about 16 kHz at 128 kbps, 19–20.5 kHz at 256–320 kbps). The cut-off survives conversion to FLAC, WAV or AIFF; genuine recordings roll off gradually. Also flags 88.2/96 kHz files with nothing above ~24 kHz (upsampled) and 24-bit files that only use 16 bits (padded)."),
          table([["Badge", "Meaning"],
                 ["Green tick", "No lossy traces: content reaches the top of the band without a cliff."],
                 ["LOSSY", "Made from a lossy file. The note gives the cut-off and the likely bitrate of the source."],
                 ["?", "Possibly from a lossy file: a cut-off at 19.5–20.7 kHz, typical of 256–320 kbps but also of some masters."],
                 ["UP", "Upsampled: a high-resolution file made from 44.1/48 kHz audio."],
                 ["16b", "A 24-bit file whose samples only use 16 bits."],
                 ["–", "Can't judge: too little high-frequency content for a cut-off to show."]], [22 * mm, W - 22 * mm]),
          box("This is evidence, not proof. High-bitrate AAC can leave no cut-off at all, and a mastering filter can look like a "
              "320 kbps MP3. Sort the Library by <b>Lossless</b> to see the flagged files first; double-click one for its "
              "measurements in Track DNA. Nothing is changed.", "note")]

# ----------------------------------------------------------------- 2 library ---
story += chapter(2, "LIBRARY", "Browse and correct", "A fast table of every track, with the measured BPM, key, "
                 "energy and drive next to the file's own tags.")
story += [steps(["Open <b>Library</b>. Click a column header to sort; click again to reverse.",
                 "Search with the box at the top (or Cmd+F): it matches title, artist, release, genre, label and path. "
                 "Filter by format with the buttons next to it.",
                 "Click a track to open its details on the right: file, tags, technical details and analysis status. "
                 "Use the arrow keys to move through the list.",
                 "Edit a title, artist or other tag in the details panel. The edit is stored in the app (marked "
                 "<i>Edited in ARC, file unchanged</i>); the file itself is never written.",
                 "Double-click an analysed track to open it in <b>Track DNA</b>."]),
          box("BPM and key written by other software (Rekordbox, Beatport, Mixed In Key) are shown as <i>tag</i> values, "
              "never mixed into the app's own measurements. When the two disagree, that's worth a listen.", "tip")]

# ----------------------------------------------------------------- 3 dna ---
story += chapter(3, "TRACK DNA", "One track in depth", "Everything the analysis measured about one track, how sure it "
                 "is, and where each value came from. This is also where you correct the analysis.")
story += [P("What you see", "h2"),
          table([["Panel", "What it shows"],
                 ["Header", "BPM (from the fitted beat grid, with half/double alternatives), key in Camelot and musical "
                  "notation with its confidence, energy and drive, your rating, tags, style."],
                 ["Waveform and timeline", "The 3-band waveform with energy and drive per bar, the sections and the mix points."],
                 ["Structure", "Sections (intro, groove, breakdown, build, drop, outro…) on the 4-bar phrase grid, each "
                  "with its energy and drive."],
                 ["Mix points", "Where the track can be mixed in and out, aligned to phrases."],
                 ["Sound profile", "Measured character: low end, brightness, percussiveness, density, swing, kick "
                  "consistency, pulse clarity, dynamics…"],
                 ["Emotional character", "13 mood axes (darkness, hypnotic, tension, euphoria, melancholy, warmth…), "
                  "each with a confidence. Switch between <b>measured</b> and <b>mood</b> on the radar."],
                 ["Vocals, Groove, Technical", "Vocal presence and how much of the track has voice; groove labels; "
                  "loudness (LUFS), peak, grid quality and the raw measurements behind every value."]],
                [38 * mm, W - 38 * mm]),
          P("Correct a value", "h2"),
          steps(["Click a value marked <i>Click to correct</i> (BPM, key, energy, drive, a mood axis, vocals or style).",
                 "Type or choose the right value (keys accept 8A or Am) and press Enter. Escape cancels.",
                 "Your value wins everywhere in the app and is marked as yours; the original measurement is kept "
                 "underneath. Click <b>revert</b> to go back to it."]),
          P("Hot cues", "h2"),
          P("The <b>Hot cues</b> panel under the waveform holds eight pads, A to H, like the pads on a Pioneer player. "
            "The strip above the pads zooms in to four bars either side of the playhead: bright lines are bar starts, "
            "faint lines are beats, and dashed grey lines are the cues Rekordbox already has for the track."),
          steps(["Play the track, or click the waveform or the zoom strip to move the playhead.",
                 "Click an empty pad (or press 1–8) to drop a cue there. It snaps to the nearest <b>beat</b> or "
                 "<b>bar</b>, or stays where it is with <b>free</b>.",
                 "Click a set pad (or press its number) to jump there and play. Shift+1–8 moves a pad to the playhead.",
                 "With a pad selected: type a name, pick a colour, nudge it a beat or a bar (10 or 100 ms when free), "
                 "<b>Cue</b> to jump without playing, or <b>Delete</b>.",
                 "<b>Copy from Rekordbox</b> brings Rekordbox's own hot cues for the track into empty pads.",
                 "<b>Auto cues</b> fills the empty pads from the track's structure: Intro (green), Kick in (aqua), "
                 "Breakdown (blue), Build-up (yellow), Drop (red), Peak (orange, when there is no drop), Mix out (pink) "
                 "and Outro (purple), in track order. When pads are short the most useful go first: intro, drops, "
                 "breakdowns, mix out. Click one to read why it is there. <b>Redo auto</b> replaces only automatic cues."]),
          box("Automatic cues come from the structure analysis, which is a heuristic: check them by ear before a gig. "
              "Drops, breakdowns and the kick coming in are moved to the bar where the low end really changes, on "
              "Rekordbox's grid when the track is in your Rekordbox import. Your own cues are never moved or removed, and "
              "a cue you move, rename or recolour becomes yours. The Rekordbox XML export can also fill every track that "
              "has no cues of yours.", "note"),
          box("Cues snap to Rekordbox's own beat grid when the track is in your Rekordbox import (the grid the players "
              "quantise to), otherwise to our analysed grid. The panel says which. Hot cues are kept in the app only; "
              "they reach Rekordbox through the XML export (chapter 7). Players show the nearest colour of their own palette.",
              "tip"),
          P("Search for another analysed track at the top, use <b>Find similar →</b> to jump to the Explorer with this track "
            "as the reference, and the back button (Cmd+[) to return to where you came from.")]

# ----------------------------------------------------------------- 4 explorer ---
story += chapter(4, "EXPLORER", "Find the right tracks", "Search the library by how tracks sound and feel, not only by "
                 "BPM and key. Three views: Find, Overlooked and Duplicates.")
story += [P("Find: filters", "h2"),
          steps(["Open <b>Explorer</b>. Set any combination of filters: BPM range, key (type <i>mixes with… 8A or Am</i> "
                 "to get compatible keys), energy, drive, mood, groove, texture, vocals, style, genre tag, your tags, "
                 "crates and rating, plus free text.",
                 "Mood and other label filters cycle with each click: <b>require</b> → <b>exclude</b> → ignore.",
                 "Results update instantly (a filter query takes a few milliseconds). Try <b>example search</b> to see a "
                 "worked combination.",
                 "Click <b>save as smart crate</b> to keep the filter: the crate refills itself as the library changes."]),
          P("Find similar", "h2"),
          P("Click <b>Find similar</b> on any track. Results are ranked by overall similarity of sound, mood, groove, "
            "energy, tempo and key, and every result says <i>why</i> it's similar, aspect by aspect. Adjust the weight "
            "of each aspect if, for example, you care about groove more than key."),
          P("Overlooked, Duplicates", "h2"),
          *bullets(["<b>Overlooked</b>: good tracks you haven't touched (never opened, rated, tagged or crated), close in "
                    "sound to the ones you love.",
                    "<b>Duplicates</b>: every group of copies of the same recording, and below them, <i>versions</i> "
                    "(different mixes or edits) for reference only."]),
          P("Remove duplicates", "h2"),
          steps(["Open <b>Explorer › Duplicates</b> (or <i>Review and move extra copies</i> on the Overview page). Each group shows "
                 "every copy with its format, lossless check, size, and whether it is in Rekordbox (<b>RB</b>), your sets, "
                 "crates or has hot cues. <i>suggested keep</i> marks the best copy: real lossless, then higher resolution, "
                 "then the one you already use.",
                 "Click <b>trash</b> on the copies you don't want, or <b>Select suggested (identical only)</b> to pick every "
                 "extra copy in the identical groups. Nothing is selected until you do. Groups marked <i>to check</i> are not "
                 "byte-identical: listen first.",
                 "Click <b>Review &amp; move to Trash…</b>. The review lists every file, the copy that stays, and warnings, "
                 "for example a file in your Rekordbox collection.",
                 "Confirm. The files go to the macOS Trash; sets, crates, rating, tags and hot cues move to the kept copy; "
                 "the database is backed up first.",
                 "Changed your mind? <b>Moved to the Trash</b> at the bottom has <b>Restore</b> for every file still in the Trash."]),
          box("A copy inside a folder you use as a playlist disappears from that folder. A removed file that is in your "
              "Rekordbox collection shows as missing in Rekordbox: relink it to the kept file there. The app never edits Rekordbox.", "warn"),
          P("Tags, crates and ratings", "h2"),
          *bullets(["<b>Tags</b>: your own labels (for example <i>warm-up</i> or <i>B2B with Sam</i>). Add them from the "
                    "results or from Track DNA.",
                    "<b>Crates</b>: hand-picked lists you add tracks to, or smart crates from a saved filter. Deleting a "
                    "crate never touches the tracks.",
                    "<b>Ratings</b>: 0–5 per track. They feed Overlooked, and they go to Rekordbox with your exports."])]

# ----------------------------------------------------------------- 5 architect ---
story += chapter(5, "SET ARCHITECT", "Plan the set", "Describe the set you want to play, shape how it should rise and "
                 "fall, then fill each position from recommendations that explain themselves. Nothing is filled in "
                 "for you.")
story += [P("1. Write the brief", "h2"),
          steps(["Click <b>+ New set</b> and give it a name.",
                 "Pick a preset as a starting point: Dark &amp; Hypnotic, Deep &amp; Emotional, Energetic &amp; Driving, "
                 "Progressive Journey, Peak-Time Techno, Underground Groovy, Melodic &amp; Cinematic, Warm-Up or Closing Set.",
                 "Adjust the brief: duration and number of tracks, styles, BPM range and starting/ending BPM, starting, "
                 "peak and ending energy, drive, emotional direction, atmosphere to want or avoid, vocals, breakdowns, "
                 "the shape of the set and how many peaks.",
                 "Edit the <b>narrative stages</b> (for example opening → build → peak → release): rename them, change "
                 "their length, move them earlier or later, add or remove them, or <b>reset stages to the shape</b>."]),
          P("2. Shape the spine", "h2"),
          P("The spine shows the target curves for energy, drive, emotional intensity and BPM across the set, generated "
            "from the brief. Drag any point to draw your own curve; resetting returns to the brief. As you place tracks, "
            "their real values are drawn over the targets, with the peaks, valleys and transitions marked."),
          P("3. Fill the positions", "h2"),
          steps(["Click a position on the spine or in the track strip, then open <b>Recommendations</b>.",
                 "Each candidate gets an overall fit (0–100) from ten criteria: character, energy, drive, emotion, groove, "
                 "BPM, harmony, texture, structure and narrative. Each lists the reasons it fits and the problems it has.",
                 "<b>Other directions</b> offers good candidates that take the set somewhere different.",
                 "Click <b>place</b> to put a track in the position. Add or remove positions with <b>+ position</b> and "
                 "<b>remove position</b>. Drag tracks between positions to reorder them, or drag a track onto the spine."]),
          P("4. Read the analysis", "h2"),
          P("The set is checked as you build it: an early peak, energy that stays high too long, too little contrast, too "
            "many dips, valleys that build anticipation (good), a repetitive second half, a disconnected ending, abrupt "
            "changes and key clashes. An unfinished set is judged <i>so far</i>: the ending is only judged once the last "
            "position is filled."),
          box("The small step badge between two tracks opens that transition in the Transition Lab.", "tip")]

# ----------------------------------------------------------------- 6 lab ---
story += chapter(6, "TRANSITION LAB", "Check and hear every transition", "Every pair of consecutive tracks is scored "
                 "and explained, you can move the mix points, and you can hear the two real files mixed together before "
                 "you ever load them on the decks.")
story += [P("Choose a pair", "h2"),
          *bullets(["<b>From a set</b>: every transition of a set with its score; the weakest ones are marked, and a "
                    "pencil marks pairs where you moved the mix points.",
                    "<b>Any two tracks</b>: pick A, then B (suggestions default to tracks similar to A).",
                    "<b>Mix mode</b>: drop one track in and get the tracks that could follow it (below)."]),
          P("Why this score", "h2"),
          P("A score from 1 to 100 built from twelve criteria, each with a sentence explaining it: BPM difference, harmonic "
            "relationship, energy and drive difference, mood and groove compatibility, frequency density and bassline "
            "interaction in the overlap, vocal overlap, structural compatibility, available intro/outro, and phrase "
            "alignment. A one-line summary sums it up."),
          P("Flags", "h2"),
          P("Warnings for abrupt energy changes, conflicting basslines, too much vocal overlap, very similar tracks back to "
            "back, near-identical arrangements, harmonic clashes, off-phrase mix points and big tempo changes. None are "
            "rules: tick <b>intentional</b> and that problem stops counting against the score. Harmonic mixing is not "
            "mandatory. " + "Under <b>Your verdict</b>, rate the transition with up to five stars and write notes (for example <i>loop A's "
            "last 8 bars, filter B's hats</i>); both are saved with the pair."),
          P("Mix points", "h2"),
          steps(["The app suggests where to start the overlap in A and which bar of B lands there, on the 4-bar phrase "
                 "grid: B's intro plays under A's last beat-driven bars, so B's main section arrives as A leaves.",
                 "Click either track's overview to move its point. It snaps to 4-bar phrases; hold Option for single bars.",
                 "Choose the overlap length (4, 8, 16, 32 or 64 bars). Reset returns to the suggestion. Your mix points "
                 "are saved for that pair and used by the export."]),
          P("Preview: hear it", "h2"),
          steps(["Choose an approach: <b>blend</b> (long blend with a bass swap), <b>EQ</b> (EQ blend) or <b>cut</b>.",
                 "Set the bar where the bass changes hands (or the cut happens), B's level, which track sets the tempo "
                 "(A or B), and <b>key lock</b> (time-stretch, pitch stays) or <b>vinyl</b> (resample, pitch follows "
                 "tempo). Choose how many bars to hear before and after.",
                 "Click <b>Render</b>. The engine mixes the two original files into a preview in under a second or so. "
                 "Space plays and pauses. Click the mix view to jump to a moment.",
                 "Render other approaches and switch between versions: playback stays at the same moment, so you can "
                 "compare them directly."]),
          P("<b>Align kicks</b> measures where each track's kicks really are and lines B up with A, because analysed beat "
            "grids can be tens of milliseconds off. When a track has no steady kick at that point, the preview uses the "
            "grids and says so. The <b>nudge</b> control moves B earlier or later by hand: your ears have the final word."),
          P("Mix mode: what comes next?", "h2"),
          P("For digging and practice: one track in, a ranked shortlist of what could follow it, each with its mix points "
            "worked out and a preview to hear. It follows four steps."),
          steps(["<b>Prepare the library.</b> Key, BPM and energy come from the analysis (Overview › Analyse). Correct "
                 "anything wrong in Track DNA first: the suggestions are only as good as these values.",
                 "<b>Drop a track in.</b> Choose <b>Mix mode</b>, then drag a track from the Library onto deck A (or "
                 "search for it). Every analysed track is scored against it in a few seconds. Each suggestion shows the "
                 "score, BPM and the tempo change needed, key, energy change, where to leave A and where B comes in "
                 "(time and bar, on the 4-bar phrase grid) and any flags; key clashes are red.",
                 "<b>Audition.</b> Click the play button to render the blend from the real files, 4 bars before the mix point to 8 "
                 "after, and listen for melodic clashes the key labels miss. Click a suggestion to open the full pair "
                 "view: move the mix points, try other approaches, rate it.",
                 "<b>Decide by ear.</b> Rate the pair; 2 stars or less removes it from future suggestions, and ticking a "
                 "flag <i>intentional</i> stops it counting. Click <b>Save mix cues</b> to put an orange "
                 "<i>Out → B</i> hot cue on A and an aqua <i>In ← A</i> cue on B, in empty pads only. Click <b>A</b> on a "
                 "suggestion to make it the next deck A and keep going."]),
          P("Filters: <b>direction</b> (any, lift, hold or cool down, by energy), <b>maximum tempo change</b> (3, 6 or "
            "10%, counting half and double time) and <b>compatible keys only</b>. <b>Left out</b> says how many tracks "
            "each rule removed. Other copies of the same song are never suggested."),
          box("The score is a shortlist, not a verdict. It can't hear two melodies fight or know your crowd: the "
              "preview and your own ears decide.", "note")]

# ----------------------------------------------------------------- 7 export ---
story += chapter(7, "REKORDBOX & USB", "Take the set to Rekordbox and the decks", "Bring in your Rekordbox library, send sets "
                 "back as playlists with cue points, prepare a USB drive and manage backups. Rekordbox's own database is "
                 "never written.")
story += [P("A. Import your Rekordbox library (read-only)", "h2"),
          steps(["Under <b>Rekordbox library</b>, click <b>Import from Rekordbox</b>. The app copies Rekordbox's "
                 "database into its own data folder and reads the copy, so the original is never opened for writing. "
                 "Rekordbox can stay open. (No Rekordbox 6/7 on this Mac? In Rekordbox use File › Export Collection in xml "
                 "format, then <b>Import rekordbox.xml…</b>)",
                 "The app matches Rekordbox's tracks to yours by file path, then by file name and size, and imports the "
                 "playlist tree, Rekordbox's BPM, key, rating, colour, comment and play count, your memory and hot cues, "
                 "and Rekordbox's beat grids.",
                 "Read <b>Our analysis against Rekordbox's</b>: how often the BPM, key, beat grid and bar starts agree.",
                 "Open any playlist to see its tracks, and click <b>Make crate</b> to use it in the Explorer and Set Architect."]),
          box("Import again whenever your Rekordbox library changes: each import replaces the previous one and is preceded "
              "by a backup of the app's database.", "note"),
          P("B. Export a set as a Rekordbox playlist", "h2"),
          steps(["Under <b>Export playlists</b>, tick one or more sets or crates.",
                 "Choose what to include: <b>our BPM and key</b>; <b>memory cues</b> at each set's mix-out and mix-in "
                 "points (from the Transition Lab); <b>your hot cues A–H</b> from Track DNA (with automatic ones for tracks without "
                 "cues of their own, if you like); and <b>our beat grid</b>, off by default and not recommended (see "
                 "<i>Limits</i>).",
                 "Click <b>Rekordbox XML…</b> and choose where to save. If a file with that name exists, it is renamed "
                 "and kept, not overwritten.",
                 "Read the notes under the result: missing files, and any track where our bar and Rekordbox's bar "
                 "disagree (check that cue in Rekordbox)."]),
          P("Then, in Rekordbox", "h3"),
          steps(["Rekordbox › Preferences › Advanced › Database › <b>rekordbox xml</b>: choose the exported file.",
                 "If the <i>rekordbox xml</i> tree isn't visible in the browser, turn it on under View › Layout.",
                 "Open rekordbox xml › <b>ARC</b>, right-click the playlist and choose <b>Import Playlist</b>.",
                 "New tracks come in with their cues and are analysed by Rekordbox as usual. Tracks already in your "
                 "collection are left as they were.",
                 "To give tracks already in your collection ARC's cues: back up Rekordbox (File › Library › Backup "
                 "Library), open the playlist under rekordbox xml › ARC, select all its tracks (Cmd-A), right-click and choose "
                 "<b>Import To Collection</b>. The file also carries each track's own Rekordbox cues, loops and beat grid, "
                 "so they are kept; ARC's cues go on the pads you don't use in Rekordbox."]),
          box("Import To Collection replaces a track's cues with the file's. ARC can only keep the Rekordbox cues it knows: "
              "import your Rekordbox library into ARC (section A) just before exporting, and read the export notes, "
              "which list any track ARC's import doesn't know. Cue colours come back in Rekordbox's default colour.", "warn"),
          box("Cue points are placed on Rekordbox's own beat grid for every track the Rekordbox import knows, so they "
              "line up with what the players show. Import your Rekordbox library before exporting.", "tip"),
          P("C. M3U8 playlist", "h2"),
          P("Choose one set or crate and click <b>M3U8…</b> for a plain playlist file that most players and DJ software can "
            "open. It is only a list of tracks: no cues, BPM or key. Use the Rekordbox XML for those."),
          P("D. Prepare a USB drive", "h2"),
          steps(["Connect the drive and choose it under <b>USB preparation</b> (<b>Refresh</b> if it doesn't appear). "
                 "Choose the set or crate.",
                 "Read the check: each file's format, sample rate and bit depth against a Pioneer player profile, "
                 "the drive's file system (APFS and NTFS can't be read by Pioneer players; FAT32 or exFAT can) and "
                 "whether everything fits.",
                 "For the full Pioneer USB library (with waveforms and analysis for the players), import the XML in "
                 "Rekordbox and export to the drive from Rekordbox.",
                 "Or click <b>Copy files to drive</b> to copy the files (originals untouched) with a playlist into "
                 "<i>ARC/&lt;set name&gt;/</i> on the drive, for browsing the drive's folders on the player."]),
          P("E. Backups", "h2"),
          P("The <b>Backups</b> panel shows the database's integrity check and every backup. <b>Back up now</b> makes one; "
            "<b>Restore…</b> puts the database back to that moment (sets, crates, ratings, corrections, transitions). "
            "The current state is backed up first, so a restore can itself be undone."),
          P("<b>Recent exports</b> lists every file written, with <b>Show</b> to reveal it in Finder.")]

# ----------------------------------------------------------------- safety ---
story += [PageBreak(), P("YOUR DATA", "eyebrow"), P("Your data and safety", "h1"), Rule(),
          table([["Part", "What happens"],
                 ["Music files", "Only read. Never renamed, tagged or rewritten; your corrections live in the app's database. The one "
                  "exception: a duplicate you choose to remove is moved to the Trash (never deleted) and can be restored."],
                 ["Rekordbox library", "Never written. Imports read a copy of its database; exports are new XML files "
                  "that you import yourself. The app refuses to write anything inside Rekordbox's folder."],
                 ["Exported files", "Written in one go (no half-written files). An existing file with the same name is "
                  "renamed with the date and kept."],
                 ["The app's database", "Backed up once a day, before every update of its structure, before each "
                  "Rekordbox import and before removing a folder, plus whenever you ask. The newest 20 are kept."],
                 ["Damage", "Checked every time the engine starts. A damaged database is set aside (never deleted) and "
                  "the newest good backup is restored automatically; the Rekordbox &amp; USB screen tells you what happened."],
                 ["Interruptions", "A scan or analysis that stops (quit, crash, power) continues where it left off."],
                 ["Going online", "Only to check for updates: once a day ARC asks GitHub for its latest release; nothing "
                  "about you or your library is sent. A new version shows a notice in the sidebar; <b>Download</b> opens its "
                  "page, and you install it by dragging the new ARC onto Applications (your library is kept). Click the "
                  "version under the ARC logo to check now or turn this off."],
                 ["Network", "The engine only listens on your own Mac. Nothing is uploaded."]], [34 * mm, W - 34 * mm]),
          P("Speed on this Mac (M2 Max, 1,045 tracks)", "h2"),
          table([["Operation", "Time"],
                 ["Library page of 500 rows, sorted / searched", "14 ms / 10 ms"],
                 ["Explorer filter query / similar tracks", "3 ms / 6 ms"],
                 ["Explorer index (built once, then reused)", "1.1 s"],
                 ["Scoring all transitions of an 11-track set", "41 ms"],
                 ["Rendering a transition preview", "about 1.2 s"],
                 ["Rekordbox XML of a set, with cues", "53 ms"],
                 ["Full analysis of the library (once)", "about 16 min + 40 min"]], [110 * mm, W - 110 * mm])]

# ----------------------------------------------------------------- limits ---
story += [PageBreak(), P("HONESTLY", "eyebrow"), P("Limits to know about", "h1"), Rule(),
          P("The app shows uncertainty instead of hiding it. These are the known limits.", "lede"),
          table([["Limit", "What to do"],
                 ["<b>Beat grids are not exact.</b> Compared with Rekordbox's grids on this library, 39% of tracks are "
                  "within 10 ms and bar starts agree on 47%.",
                  "Use <b>align kicks</b> and <b>nudge</b> in the preview. Exported cues use Rekordbox's grid. Leave "
                  "grid export off. Improving the analyser's grid placement is planned."],
                 ["<b>Key detection</b> agrees with Rekordbox on about 59% of tracks (many differences are neighbouring "
                  "keys). Confidence is shown per track.",
                  "Listen when it matters, and correct the key in Track DNA; your value wins everywhere."],
                 ["<b>Mood is an estimate</b>, from models trained on general music, not on your taste.",
                  "Each axis shows its confidence. Correct values you disagree with."],
                 ["<b>Rekordbox XML import not yet confirmed</b> in Rekordbox on this Mac.",
                  "Try it with one playlist you know before relying on it."],
                 ["<b>XDJ-AZ file limits not confirmed</b> from an official source. The USB check uses a conservative "
                  "profile and marks anything above 48 kHz as <i>check</i>.",
                  "Check the player's manual for high-resolution files."],
                 ["<b>The app isn't self-contained yet</b>: it runs the engine from the project folder.",
                  "Keep the arc folder in place. A standalone build is the remaining Phase 8 work."],
                 ["<b>Smart playlists from Rekordbox</b> come in by name only (their rules aren't imported).",
                  "Make a smart crate in the Explorer instead."]], [W / 2, W / 2])]

# ----------------------------------------------------------------- reference ---
story += [PageBreak(), P("REFERENCE", "eyebrow"), P("Command line and glossary", "h1"), Rule(),
          P("Everything the app does can also be run from Terminal, in the <font face='Courier'>engine</font> folder:"),
          code(["cd arc/engine",
                "uv run python -m djint serve               # start the engine by hand",
                "uv run python -m djint add \"/Users/you/Music/DJ Library\"",
                "uv run python -m djint scan                # find new, changed, moved files",
                "uv run python -m djint analyse            # incremental, resumable (--limit N, --force)",
                "uv run python -m djint rescore            # recompute energy/drive/mood from measurements",
                "uv run python -m djint validate           # compare measured BPM/key with file tags",
                "uv run python -m djint models verify      # check the model files",
                "uv run python -m djint stats | duplicates | bench",
                "uv run pytest -q                          # the test suite"]),
          P("Glossary", "h2"),
          table([["Term", "Meaning"],
                 ["Bar / phrase", "A bar is 4 beats. Dance music is built in phrases of 4, 8, 16 or 32 bars; mixing on "
                  "phrase boundaries keeps both tracks' changes in step."],
                 ["Beat grid", "The positions of every beat in a track. Beat-matching and cue points depend on it."],
                 ["Camelot key", "Keys written as 1–12 with A (minor) or B (major). Neighbouring numbers and the same "
                  "number A↔B mix harmonically."],
                 ["Energy / drive", "Energy: how intense the track feels. Drive: how strongly it pushes forward "
                  "(kick, bass, rhythmic density). Both 1–10, measured per bar."],
                 ["Bass swap", "The moment the incoming track's bass replaces the outgoing one, so two basslines don't clash."],
                 ["Key lock / vinyl", "Key lock time-stretches to change tempo without changing pitch; vinyl changes "
                  "both, like a turntable."],
                 ["Memory cue", "A marked position in Rekordbox that shows on the waveform; it doesn't use a hot cue pad."],
                 ["Hot cue", "A position stored on one of the pads A–H; pressing the pad jumps there instantly."],
                 ["LUFS", "Perceived loudness. Used to level the two decks in the preview."],
                 ["Smart crate", "A saved Explorer filter that refills itself as the library changes."]], [32 * mm, W - 32 * mm])]

doc.build(story)
print("ok", OUT)
