"""ReportLab (A4) generator for Milestone 4: Title, Certificate, Index, and Experiment pages."""

import textwrap
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from typing import Iterable
from xml.sax.saxutils import escape

from PIL import Image
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import ImageReader
from reportlab.platypus import (
    BaseDocTemplate,
    CondPageBreak,
    Flowable,
    Frame,
    NextPageTemplate,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

from record_config import ACADEMIC_YEAR, BRANCH, LAB_NAME, SEMESTER, YEAR

PAGE_W, PAGE_H = A4
TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
LOGO_PATH = TEMPLATES_DIR / "rgm_logo.jpg"

# Ink colors matching the printed record templates
BLACK_INK = HexColor("#111111")
BLUE_INK = HexColor("#154389")
WHITE = HexColor("#FFFFFF")
CODE_BG = HexColor("#F5F7FA")
CODE_BORDER = HexColor("#CBD5E1")
ERROR_INK = HexColor("#991B1B")

# Experiment page border & content frame geometry
EXP_BORDER_MX = 36
EXP_BORDER_MY = 38
EXP_INNER_PAD = 14
EXP_FRAME_X = EXP_BORDER_MX + EXP_INNER_PAD
EXP_FRAME_Y = EXP_BORDER_MY + EXP_INNER_PAD
EXP_FRAME_W = PAGE_W - 2 * EXP_FRAME_X
EXP_FRAME_H = PAGE_H - 2 * EXP_FRAME_Y
CODE_WRAP_CHARS = 86


class _PageMarker(Flowable):
    """Zero-size flowable that records the exact document page number when drawn."""

    def __init__(self, tracker: dict, key: str, exp_index: int):
        super().__init__()
        self.tracker = tracker
        self.key = key
        self.exp_index = exp_index
        self.width = 0
        self.height = 0

    def draw(self):
        page_num = self.canv.getPageNumber()
        entry = self.tracker.setdefault(self.exp_index, {})
        entry[self.key] = page_num


def _luminance_to_ink_image(
    color_rgb: tuple[int, int, int],
    opacity: float = 1.0,
) -> BytesIO:
    """Convert rgm_logo.jpg into a crisp, smooth single-color (monochrome) PNG on white."""
    src = Image.open(LOGO_PATH).convert("RGB")
    pixels = src.load()
    w, h = src.size

    out = Image.new("RGB", (w, h), (255, 255, 255))
    out_px = out.load()
    cr, cg, cb = color_rgb

    for y in range(h):
        for x in range(w):
            r, g, b = pixels[x, y]
            # Smooth luminance + simple channel cues so no jagged threshold bands appear
            lum = 0.299 * r + 0.587 * g + 0.114 * b

            # Distance from pure neutral/warm-white highlight
            # Warm yellow/orange gradient has high R and low B; keep it very light
            # while dark outlines, blue gear, red text/bolt, and "(ESTD-1995)" stay crisp.
            if b < 80 and r > 150:
                # Warm yellow/orange/red region: measure "redness" smoothly
                # Red text/bolt has very low G; yellow/orange fill has higher G
                ink = max(0.0, min(0.85, (145.0 - g) / 110.0))
                # Softly tint deep orange edges just slightly so gradient stays smooth
                if lum < 120:
                    ink = max(ink, (130.0 - lum) / 160.0)
            else:
                # Outlines, blue gear, monitor, cream ribbon, white background
                ink = max(0.0, min(1.0, (220.0 - lum) / 170.0))
                if lum < 85:
                    ink = min(1.0, ink * 1.18)

            strength = max(0.0, min(1.0, ink)) * opacity
            nr = int(round(255.0 * (1.0 - strength) + cr * strength))
            ng = int(round(255.0 * (1.0 - strength) + cg * strength))
            nb = int(round(255.0 * (1.0 - strength) + cb * strength))
            out_px[x, y] = (nr, ng, nb)

    buf = BytesIO()
    out.save(buf, format="PNG")
    buf.seek(0)
    return buf


@lru_cache(maxsize=4)
def _get_logo_bytes(color_rgb: tuple[int, int, int], opacity: float) -> bytes:
    """Cache generated monochrome logo PNG bytes so each request stays fast."""
    return _luminance_to_ink_image(color_rgb, opacity).getvalue()


def _logo_reader(color_rgb: tuple[int, int, int], opacity: float = 1.0) -> ImageReader:
    return ImageReader(BytesIO(_get_logo_bytes(color_rgb, opacity)))


def _draw_centered_text(c, text: str, y: float, font: str, size: float, color=BLACK_INK) -> None:
    c.saveState()
    c.setFont(font, size)
    c.setFillColor(color)
    c.drawCentredString(PAGE_W / 2.0, y, text)
    c.restoreState()


def _draw_underlined_centered(
    c,
    text: str,
    y: float,
    font: str,
    size: float,
    color=BLUE_INK,
    line_width: float = 1.1,
    offset: float = 2.5,
) -> None:
    c.saveState()
    c.setFont(font, size)
    c.setFillColor(color)
    c.setStrokeColor(color)
    c.setLineWidth(line_width)
    c.drawCentredString(PAGE_W / 2.0, y, text)
    tw = c.stringWidth(text, font, size)
    x1 = (PAGE_W - tw) / 2.0
    c.line(x1, y - offset, x1 + tw, y - offset)
    c.restoreState()


def _fit_font_size(c, text: str, font: str, max_size: float, max_width: float, min_size: float = 9.0) -> float:
    """Shrink font size if text would exceed max_width."""
    size = max_size
    while size > min_size and c.stringWidth(text, font, size) > max_width:
        size -= 0.5
    return size


def _draw_dotted_field(
    c,
    x_start: float,
    x_end: float,
    y: float,
    value: str = "",
    value_font: str = "Helvetica-Bold",
    value_size: float = 12.0,
    color=BLUE_INK,
    align: str = "center",
) -> None:
    """Draw a dotted line from x_start to x_end and print value just above it."""
    c.saveState()
    c.setStrokeColor(color)
    c.setLineWidth(0.9)
    c.setDash(1.2, 2.2)
    c.line(x_start, y - 3.6, x_end, y - 3.6)
    c.setDash()

    if value:
        avail = max(10.0, x_end - x_start - 6.0)
        size = _fit_font_size(c, value, value_font, value_size, avail, min_size=8.0)
        c.setFont(value_font, size)
        c.setFillColor(color)
        if align == "left":
            c.drawString(x_start + 3.0, y + 0.5, value)
        else:
            cx = (x_start + x_end) / 2.0
            c.drawCentredString(cx, y + 0.5, value)
    c.restoreState()


def _draw_title_page(
    canvas,
    student_name: str,
    reg_no: str,
    lab_name: str = LAB_NAME,
    semester: str = SEMESTER,
) -> None:
    """Render Page 1: Title page (black monochrome, double-line student box)."""
    canvas.saveState()
    cx = PAGE_W / 2.0

    # Heading (exact text from wording.txt)
    _draw_centered_text(canvas, "RGM", PAGE_H - 122, "Helvetica-Bold", 66, BLACK_INK)
    _draw_centered_text(
        canvas,
        "COLLEGE OF ENGINEERING AND TECHNOLOGY",
        PAGE_H - 152,
        "Helvetica-Bold",
        17.5,
        BLACK_INK,
    )
    _draw_centered_text(
        canvas,
        "AUTONOMOUS (ESTD. 1995)",
        PAGE_H - 178,
        "Helvetica-Bold",
        16,
        BLACK_INK,
    )
    _draw_centered_text(
        canvas,
        "Accredited by NAAC OF UGC, New Delhi With A + Grade",
        PAGE_H - 202,
        "Helvetica",
        12.5,
        BLACK_INK,
    )
    _draw_centered_text(
        canvas,
        "NANDYAL - 518501, KURNOOL DIST, (A.P.)",
        PAGE_H - 222,
        "Helvetica",
        12,
        BLACK_INK,
    )
    _draw_centered_text(
        canvas,
        "(Affiliated to J.N.T. University Anantapur, Ananthapuram)",
        PAGE_H - 241,
        "Helvetica",
        11.5,
        BLACK_INK,
    )

    # Black monochrome logo (already includes "(ESTD-1995)")
    logo_size = 205
    canvas.drawImage(
        _logo_reader((17, 17, 17), opacity=1.0),
        cx - logo_size / 2.0,
        PAGE_H - 472,
        width=logo_size,
        height=logo_size,
        preserveAspectRatio=True,
        mask="auto",
    )

    # Double-line box dimensions
    box_w = 340
    box_h = 172
    box_x = cx - box_w / 2.0
    box_y = PAGE_H - 702

    # Subject line directly above the double-line box
    subj_y = box_y + box_h + 14
    canvas.setFont("Helvetica", 13.5)
    canvas.setFillColor(BLACK_INK)
    canvas.drawString(box_x + 4, subj_y, "Subject")
    subj_label_w = canvas.stringWidth("Subject ", "Helvetica", 13.5)
    canvas.setFont("Helvetica-Bold", 14)
    subj_size = _fit_font_size(canvas, lab_name, "Helvetica-Bold", 14, box_w - subj_label_w - 8)
    canvas.setFont("Helvetica-Bold", subj_size)
    canvas.drawString(box_x + 4 + subj_label_w + 4, subj_y, lab_name)
    canvas.setStrokeColor(BLACK_INK)
    canvas.setLineWidth(0.8)
    canvas.line(box_x + 4 + subj_label_w + 2, subj_y - 4.8, box_x + box_w - 2, subj_y - 4.8)

    # Double-line rectangular box
    gap = 3.5
    canvas.setStrokeColor(BLACK_INK)
    canvas.setLineWidth(1.4)
    canvas.rect(box_x, box_y, box_w, box_h, stroke=1, fill=0)
    canvas.setLineWidth(0.9)
    canvas.rect(box_x + gap, box_y + gap, box_w - 2 * gap, box_h - 2 * gap, stroke=1, fill=0)

    # Fields inside box (exact labels from wording.txt)
    year_and_sem = f"{YEAR} year, {semester} sem"
    rows = [
        ("Name :", student_name),
        ("Branch :", BRANCH),
        ("Year :", year_and_sem),
        ("Regd. No.", reg_no),
    ]
    start_y = box_y + box_h - 36
    step_y = 38
    label_x = box_x + 18
    val_x = box_x + 92
    max_val_w = (box_x + box_w - 16) - val_x

    for idx, (label, val) in enumerate(rows):
        ry = start_y - idx * step_y
        canvas.setFont("Helvetica", 12.5)
        canvas.setFillColor(BLACK_INK)
        canvas.drawString(label_x, ry, label)

        vsize = _fit_font_size(canvas, val, "Helvetica-Bold", 12.5, max_val_w, min_size=8.5)
        canvas.setFont("Helvetica-Bold", vsize)
        canvas.drawString(val_x, ry, val)

    canvas.restoreState()


def _draw_certificate_page(
    canvas,
    student_name: str,
    reg_no: str,
    lab_name: str = LAB_NAME,
    semester: str = SEMESTER,
) -> None:
    """Render Page 2: Certificate page (blue ink, double border, faint watermark)."""
    canvas.saveState()

    # Double rounded blue border matching certificate.jpeg
    mx = 36
    my = 34
    gap = 3.5
    canvas.setStrokeColor(BLUE_INK)
    canvas.setLineWidth(1.6)
    canvas.roundRect(mx, my, PAGE_W - 2 * mx, PAGE_H - 2 * my, 8, stroke=1, fill=0)
    canvas.setLineWidth(0.9)
    canvas.roundRect(
        mx + gap,
        my + gap,
        PAGE_W - 2 * (mx + gap),
        PAGE_H - 2 * (my + gap),
        6,
        stroke=1,
        fill=0,
    )

    # Faint blue logo watermark in the center
    wm_size = 330
    canvas.drawImage(
        _logo_reader((21, 67, 137), opacity=0.11),
        (PAGE_W - wm_size) / 2.0,
        (PAGE_H - wm_size) / 2.0 - 15,
        width=wm_size,
        height=wm_size,
        preserveAspectRatio=True,
        mask="auto",
    )

    # College heading (exact text from wording.txt)
    _draw_centered_text(canvas, "RGM COLLEGE OF", PAGE_H - 80, "Times-Bold", 20, BLUE_INK)
    _draw_centered_text(
        canvas,
        "ENGINEERING AND TECHNOLOGY",
        PAGE_H - 106,
        "Times-Bold",
        20,
        BLUE_INK,
    )
    _draw_centered_text(canvas, "AUTONOMOUS", PAGE_H - 127, "Times-Bold", 13.5, BLUE_INK)
    _draw_centered_text(canvas, "(ESTD. 1995)", PAGE_H - 144, "Times-Bold", 11.5, BLUE_INK)
    _draw_centered_text(
        canvas,
        "Accredited by NAAC of UGC, New Delhi with \u2018A\u2019 Grade",
        PAGE_H - 168,
        "Times-BoldItalic",
        13.5,
        BLUE_INK,
    )
    _draw_centered_text(
        canvas,
        "Nandyal - 518 501. Kurnool (Dist.) A.P.",
        PAGE_H - 187,
        "Times-Bold",
        11.5,
        BLUE_INK,
    )

    # Certificate title
    _draw_underlined_centered(
        canvas,
        "LABORATORY CERTIFICATE",
        PAGE_H - 252,
        "Times-BoldItalic",
        20,
        BLUE_INK,
        line_width=1.2,
        offset=3.0,
    )

    # Certificate body lines with dotted blanks for filled values
    left = mx + 26
    right = PAGE_W - mx - 26
    font = "Helvetica"
    size = 12.8
    line_gap = 38
    y = PAGE_H - 340

    canvas.setFont(font, size)
    canvas.setFillColor(BLUE_INK)

    # Line 1: This is certify that Mr. / Miss {student_name}
    p1 = "This is certify that Mr. / Miss "
    canvas.drawString(left, y, p1)
    _draw_dotted_field(
        canvas,
        left + canvas.stringWidth(p1, font, size),
        right,
        y,
        student_name,
        value_font="Helvetica-Bold",
        value_size=12.5,
    )

    # Line 2: Regd. No {reg_no} of {year} year {semester} has successfully
    y -= line_gap
    cursor = left
    t_reg = "Regd. No "
    canvas.drawString(cursor, y, t_reg)
    cursor += canvas.stringWidth(t_reg, font, size)
    reg_end = cursor + 112
    _draw_dotted_field(canvas, cursor, reg_end, y, reg_no, value_size=11.5)
    cursor = reg_end + 3

    t_of = "of "
    canvas.drawString(cursor, y, t_of)
    cursor += canvas.stringWidth(t_of, font, size)
    yr_end = cursor + 52
    _draw_dotted_field(canvas, cursor, yr_end, y, YEAR, value_size=11.5)
    cursor = yr_end + 3

    t_yr = "year "
    canvas.drawString(cursor, y, t_yr)
    cursor += canvas.stringWidth(t_yr, font, size)
    sem_label = f"{semester} sem"
    sem_end = cursor + 68
    _draw_dotted_field(canvas, cursor, sem_end, y, sem_label, value_size=11.5)
    cursor = sem_end + 4

    canvas.drawString(cursor, y, "has successfully")

    # Line 3: completed the experiments in {lab_name} lab of the {branch}
    y -= line_gap
    cursor = left
    t_comp = "completed the experiments in "
    canvas.drawString(cursor, y, t_comp)
    cursor += canvas.stringWidth(t_comp, font, size)
    lab_end = cursor + 148
    _draw_dotted_field(canvas, cursor, lab_end, y, lab_name, value_size=11.5)
    cursor = lab_end + 4

    t_labof = "lab of the "
    canvas.drawString(cursor, y, t_labof)
    cursor += canvas.stringWidth(t_labof, font, size)
    _draw_dotted_field(canvas, cursor, right, y, BRANCH, value_size=11.5)

    # Line 4: Branch prescribed by the RGMCET (Autonomous), Nandyal.
    y -= line_gap
    canvas.drawString(
        left,
        y,
        "Branch prescribed by the RGMCET (Autonomous), Nandyal.",
    )

    # Line 5: for the academic year {academic_year}
    y -= line_gap
    t_acad = "for the academic year "
    canvas.drawString(left, y, t_acad)
    acad_start = left + canvas.stringWidth(t_acad, font, size)
    _draw_dotted_field(canvas, acad_start, acad_start + 135, y, ACADEMIC_YEAR, value_size=12.0)

    # Signature lines (left blank intentionally)
    sig1_y = 240
    canvas.setFont("Helvetica", 12)
    canvas.setFillColor(BLUE_INK)
    canvas.drawString(left, sig1_y, "Signature of the Staff Member")
    hod_label = "Signature of the HOD"
    canvas.drawRightString(right, sig1_y, hod_label)

    date_y = 148
    t_date = "Date "
    canvas.drawString(left, date_y, t_date)
    date_x = left + canvas.stringWidth(t_date, "Helvetica", 12)
    _draw_dotted_field(canvas, date_x, date_x + 125, date_y, "")

    sig2_y = 84
    canvas.drawString(left, sig2_y, "Signature of the Internal Examiner")
    canvas.drawRightString(right, sig2_y, "Signature of the External Examiner")

    canvas.restoreState()


def _draw_index_page_chrome(canvas, doc) -> None:
    """Render Page 3+ chrome: blue logo on left, college heading, INDEX title, faint watermark."""
    canvas.saveState()

    # Subtle centered blue watermark behind the index table
    wm_size = 290
    canvas.drawImage(
        _logo_reader((21, 67, 137), opacity=0.07),
        (PAGE_W - wm_size) / 2.0,
        (PAGE_H - 135 - wm_size) / 2.0 + 18,
        width=wm_size,
        height=wm_size,
        preserveAspectRatio=True,
        mask="auto",
    )

    # Blue monochrome logo on the left of the heading (matching index.jpeg)
    logo_size = 64
    canvas.drawImage(
        _logo_reader((21, 67, 137), opacity=0.95),
        40,
        PAGE_H - 118,
        width=logo_size,
        height=logo_size,
        preserveAspectRatio=True,
        mask="auto",
    )

    # College heading (exact text from wording.txt)
    _draw_centered_text(
        canvas,
        "RGM COLLEGE OF ENGINEERING AND TECHNOLOGY",
        PAGE_H - 48,
        "Times-Bold",
        16.5,
        BLUE_INK,
    )
    _draw_centered_text(canvas, "(AUTONOMOUS)", PAGE_H - 64, "Times-Bold", 11.5, BLUE_INK)
    _draw_centered_text(canvas, "(ESTD-1995)", PAGE_H - 77, "Times-Bold", 10, BLUE_INK)
    _draw_centered_text(
        canvas,
        "Accredited by NAAC of UGC, New Delhi with \u2018A\u2019 Grade",
        PAGE_H - 93,
        "Times-BoldItalic",
        11.5,
        BLUE_INK,
    )
    _draw_centered_text(
        canvas,
        "Nandyal - 518 501. Kurnool (Dist.) A.P.",
        PAGE_H - 107,
        "Times-Bold",
        10.5,
        BLUE_INK,
    )
    _draw_underlined_centered(
        canvas,
        "INDEX",
        PAGE_H - 129,
        "Times-Bold",
        16,
        BLUE_INK,
        line_width=1.2,
        offset=2.0,
    )

    canvas.restoreState()


def _draw_experiment_page_chrome(
    canvas,
    doc,
    reg_no: str,
    first_exp_doc_page: int | None,
) -> None:
    """Render four-side border, reg_no outside top-right, and experiment page number at bottom."""
    canvas.saveState()

    # Four-side rectangular border
    canvas.setStrokeColor(BLACK_INK)
    canvas.setLineWidth(1.0)
    canvas.rect(
        EXP_BORDER_MX,
        EXP_BORDER_MY,
        PAGE_W - 2 * EXP_BORDER_MX,
        PAGE_H - 2 * EXP_BORDER_MY,
        stroke=1,
        fill=0,
    )

    # Registration number ONLY (no label) outside the border at top center
    canvas.setFont("Helvetica-Bold", 9.5)
    canvas.setFillColor(BLACK_INK)
    canvas.drawCentredString(PAGE_W / 2.0, PAGE_H - EXP_BORDER_MY + 8, reg_no)

    # Page number centered at bottom, starting at 1 from the first experiment page
    if first_exp_doc_page is not None:
        exp_page_num = doc.page - first_exp_doc_page + 1
        if exp_page_num >= 1:
            canvas.setFont("Helvetica", 9.5)
            canvas.drawCentredString(PAGE_W / 2.0, 20, str(exp_page_num))

    canvas.restoreState()


def _wrap_monospace_lines(text: str, width: int = CODE_WRAP_CHARS) -> list[str]:
    """Wrap raw code/output text safely to fit inside the bordered box without clipping."""
    if not text:
        return []
    # Normalize line endings and keep trailing blank lines minimal
    raw_lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    while len(raw_lines) > 1 and raw_lines[-1] == "":
        raw_lines.pop()

    wrapped: list[str] = []
    for line in raw_lines:
        expanded = line.expandtabs(4)
        if expanded == "":
            wrapped.append("")
            continue
        chunks = textwrap.wrap(
            expanded,
            width=width,
            expand_tabs=False,
            replace_whitespace=False,
            drop_whitespace=False,
            break_long_words=True,
            break_on_hyphens=False,
        )
        wrapped.extend(chunks if chunks else [""])
    return wrapped


def _build_code_block(
    text: str,
    line_style: ParagraphStyle,
    empty_label: str = "(No output)",
    text_color=BLACK_INK,
) -> Table:
    """Build a multi-page splittable monospace block with wrapping and zero data loss."""
    lines = _wrap_monospace_lines(text)
    if not lines:
        lines = [empty_label]

    style = ParagraphStyle(
        f"{line_style.name}_{text_color.hexval()}",
        parent=line_style,
        textColor=text_color,
    )

    rows = []
    for line in lines:
        if line == "":
            markup = "&nbsp;"
        else:
            # Escape XML chars and preserve indentation/consecutive spaces
            markup = escape(line).replace(" ", "&nbsp;")
        rows.append([Paragraph(markup, style)])

    tbl = Table(rows, colWidths=[EXP_FRAME_W], splitByRow=1)
    tbl.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 0.6, CODE_BORDER),
                ("BACKGROUND", (0, 0), (-1, -1), CODE_BG),
                ("LEFTPADDING", (0, 0), (-1, -1), 7),
                ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                ("TOPPADDING", (0, 0), (-1, -1), 1.0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 1.0),
                ("TOPPADDING", (0, 0), (-1, 0), 6),
                ("BOTTOMPADDING", (0, -1), (-1, -1), 6),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    return tbl


def _build_text_paragraphs(text: str, style: ParagraphStyle) -> list[Paragraph]:
    """Split multi-line prose into wrappable Paragraphs preserving line breaks."""
    raw_lines = str(text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    while len(raw_lines) > 1 and raw_lines[-1] == "":
        raw_lines.pop()

    paras: list[Paragraph] = []
    for line in raw_lines:
        if line.strip() == "":
            paras.append(Paragraph("&nbsp;", style))
        else:
            paras.append(Paragraph(escape(line), style))
    return paras


def _format_range(start_page: int, end_page: int) -> str:
    """Format an experiment's 1-based page range, e.g. '1' or '1-4'."""
    if start_page == end_page:
        return str(start_page)
    return f"{start_page}-{end_page}"


def _render_pdf_pass(
    student_name: str,
    reg_no: str,
    items_list: list[dict],
    page_ranges: dict[int, str],
    first_exp_doc_page: int | None,
    lab_name: str = LAB_NAME,
    semester: str = SEMESTER,
) -> tuple[bytes, dict[int, dict[str, int]]]:
    """Build the full PDF in a single ReportLab pass and return bytes plus recorded page markers."""
    tracker: dict[int, dict[str, int]] = {}
    buf = BytesIO()
    doc = BaseDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=36,
        rightMargin=36,
        topMargin=36,
        bottomMargin=32,
        title=f"Lab Record - {reg_no}",
        author="College Lab Platform",
    )

    full_frame = Frame(0, 0, PAGE_W, PAGE_H, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    index_frame = Frame(
        36,
        30,
        PAGE_W - 72,
        PAGE_H - 178,
        leftPadding=0,
        rightPadding=0,
        topPadding=0,
        bottomPadding=0,
        id="index_frame",
    )
    experiment_frame = Frame(
        EXP_FRAME_X,
        EXP_FRAME_Y,
        EXP_FRAME_W,
        EXP_FRAME_H,
        leftPadding=0,
        rightPadding=0,
        topPadding=0,
        bottomPadding=0,
        id="experiment_frame",
    )

    doc.addPageTemplates(
        [
            PageTemplate(
                id="title_page",
                frames=[full_frame],
                onPage=lambda c, d: _draw_title_page(c, student_name, reg_no, lab_name, semester),
            ),
            PageTemplate(
                id="certificate_page",
                frames=[full_frame],
                onPage=lambda c, d: _draw_certificate_page(c, student_name, reg_no, lab_name, semester),
            ),
            PageTemplate(
                id="index_page",
                frames=[index_frame],
                onPage=_draw_index_page_chrome,
            ),
            PageTemplate(
                id="experiment_page",
                frames=[experiment_frame],
                onPage=lambda c, d: _draw_experiment_page_chrome(
                    c, d, reg_no, first_exp_doc_page
                ),
            ),
        ]
    )

    # Index styles
    header_style = ParagraphStyle(
        "IndexHeader",
        fontName="Helvetica-Bold",
        fontSize=9.5,
        leading=11.5,
        textColor=BLUE_INK,
        alignment=1,
    )
    cell_center_style = ParagraphStyle(
        "IndexCellCenter",
        fontName="Helvetica",
        fontSize=10,
        leading=12.5,
        textColor=BLUE_INK,
        alignment=1,
    )
    exp_name_style = ParagraphStyle(
        "IndexExpName",
        fontName="Helvetica",
        fontSize=10,
        leading=13,
        textColor=BLUE_INK,
        alignment=0,
        wordWrap="LTR",
    )
    empty_style = ParagraphStyle(
        "IndexEmpty",
        fontName="Helvetica-Oblique",
        fontSize=10,
        leading=13,
        textColor=BLUE_INK,
        alignment=1,
    )

    # Experiment page styles
    exp_hdr_left = ParagraphStyle(
        "ExpHdrLeft",
        fontName="Helvetica-Bold",
        fontSize=10.5,
        leading=13,
        textColor=BLACK_INK,
        alignment=0,
    )
    exp_hdr_center = ParagraphStyle(
        "ExpHdrCenter",
        fontName="Helvetica-Bold",
        fontSize=12,
        leading=14.5,
        textColor=BLACK_INK,
        alignment=1,
    )
    exp_hdr_right = ParagraphStyle(
        "ExpHdrRight",
        fontName="Helvetica",
        fontSize=10,
        leading=13,
        textColor=BLACK_INK,
        alignment=2,
    )
    section_heading_style = ParagraphStyle(
        "ExpSectionHeading",
        fontName="Helvetica-Bold",
        fontSize=11,
        leading=14,
        textColor=BLACK_INK,
        spaceBefore=10,
        spaceAfter=4,
        keepWithNext=True,
    )
    block_heading_style = ParagraphStyle(
        "ExpBlockHeading",
        parent=section_heading_style,
        keepWithNext=False,
    )
    body_style = ParagraphStyle(
        "ExpBody",
        fontName="Helvetica",
        fontSize=10,
        leading=13.5,
        textColor=BLACK_INK,
        wordWrap="LTR",
    )
    code_line_style = ParagraphStyle(
        "ExpCodeLine",
        fontName="Courier",
        fontSize=8.5,
        leading=10.5,
        textColor=BLACK_INK,
        wordWrap="LTR",
    )
    stderr_label_style = ParagraphStyle(
        "ExpStderrLabel",
        fontName="Helvetica-Bold",
        fontSize=9,
        leading=12,
        textColor=ERROR_INK,
        spaceBefore=4,
        spaceAfter=2,
        keepWithNext=True,
    )

    # Build Index table (exact column headers from wording.txt)
    headers = [
        Paragraph("Sl.<br/>No.", header_style),
        Paragraph("Date", header_style),
        Paragraph("Name of the Experiment", header_style),
        Paragraph("Page<br/>No.", header_style),
        Paragraph("Marks", header_style),
        Paragraph("Remarks", header_style),
    ]
    table_data = [headers]

    for idx, item in enumerate(items_list, start=1):
        exp_date = item.get("experiment_date")
        date_str = exp_date.strftime("%d/%m/%y") if exp_date else ""
        title_text = escape(str(item.get("title", "")))
        page_range = page_ranges.get(idx, "")
        table_data.append(
            [
                Paragraph(str(idx), cell_center_style),
                Paragraph(date_str, cell_center_style),
                Paragraph(title_text, exp_name_style),
                Paragraph(page_range, cell_center_style) if page_range else "",
                "",  # Marks left blank
                "",  # Remarks left blank
            ]
        )

    col_widths = [40, 66, 247, 52, 48, 70]  # Total = 523 pt (= 595.27 - 72)
    style_cmds = [
        ("BOX", (0, 0), (-1, -1), 1.1, BLUE_INK),
        ("INNERGRID", (0, 0), (-1, -1), 0.75, BLUE_INK),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, 0), 6),
        ("BOTTOMPADDING", (0, 0), (-1, 0), 6),
        ("TOPPADDING", (0, 1), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 1), (-1, -1), 8),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
    ]

    if not items_list:
        table_data.append(
            [Paragraph("No approved experiments yet.", empty_style), "", "", "", "", ""]
        )
        style_cmds.append(("SPAN", (0, 1), (-1, 1)))
        style_cmds.append(("TOPPADDING", (0, 1), (-1, 1), 22))
        style_cmds.append(("BOTTOMPADDING", (0, 1), (-1, 1), 22))

    # repeatRows=1 ensures the column header repeats automatically on overflow pages
    index_table = Table(
        table_data,
        colWidths=col_widths,
        repeatRows=1,
        splitByRow=1,
    )
    index_table.setStyle(TableStyle(style_cmds))

    story: list = [
        NextPageTemplate("certificate_page"),
        PageBreak(),
        NextPageTemplate("index_page"),
        PageBreak(),
        Spacer(1, 2),
        index_table,
    ]

    # Append one section per approved experiment (each starting on a new page)
    for idx, item in enumerate(items_list, start=1):
        story.append(NextPageTemplate("experiment_page"))
        story.append(PageBreak())
        story.append(_PageMarker(tracker, "start", idx))

        exp_no = item.get("number", idx)
        title_text = escape(str(item.get("title", "")))
        exp_date = item.get("experiment_date")
        date_str = exp_date.strftime("%d/%m/%y") if exp_date else ""

        # Top header: Exp No. (left), Title (center), Experiment date (right)
        hdr_table = Table(
            [
                [
                    Paragraph(f"Exp. No. {escape(str(exp_no))}", exp_hdr_left),
                    Paragraph(title_text, exp_hdr_center),
                    Paragraph(date_str, exp_hdr_right),
                ]
            ],
            colWidths=[80, EXP_FRAME_W - 150, 70],
        )
        hdr_table.setStyle(
            TableStyle(
                [
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                    ("TOPPADDING", (0, 0), (-1, -1), 0),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                    ("LINEBELOW", (0, 0), (-1, 0), 0.9, BLACK_INK),
                ]
            )
        )
        story.append(hdr_table)
        story.append(Spacer(1, 6))

        # Section order: Aim, Description, Algorithm (skip if empty), Code, Output, Result
        aim_text = str(item.get("aim", "")).strip()
        story.append(Paragraph("Aim", section_heading_style))
        story.extend(_build_text_paragraphs(aim_text, body_style))

        desc_text = str(item.get("description", "")).strip()
        story.append(Paragraph("Description", section_heading_style))
        story.extend(_build_text_paragraphs(desc_text, body_style))

        algo_text = str(item.get("algorithm", "")).strip()
        if algo_text:
            story.append(Paragraph("Algorithm", section_heading_style))
            story.extend(_build_text_paragraphs(algo_text, body_style))

        story.append(CondPageBreak(72))
        story.append(Paragraph("Code", block_heading_style))
        story.append(_build_code_block(str(item.get("code", "")), code_line_style, "(No code)"))

        stdout_text = str(item.get("output", ""))
        stderr_text = str(item.get("stderr", ""))
        story.append(CondPageBreak(72))
        story.append(Paragraph("Output", block_heading_style))
        if stdout_text and stderr_text:
            story.append(_build_code_block(stdout_text, code_line_style, "(No output)"))
            story.append(CondPageBreak(48))
            story.append(Paragraph("Errors / stderr", stderr_label_style))
            story.append(_build_code_block(stderr_text, code_line_style, "", text_color=ERROR_INK))
        elif stderr_text:
            story.append(_build_code_block(stderr_text, code_line_style, "", text_color=ERROR_INK))
        else:
            story.append(_build_code_block(stdout_text, code_line_style, "(No output)"))

        result_text = str(item.get("result", "")).strip()
        story.append(Paragraph("Result", section_heading_style))
        story.extend(_build_text_paragraphs(result_text, body_style))

        story.append(_PageMarker(tracker, "end", idx))

    doc.build(story)
    return buf.getvalue(), tracker


def build_record_pdf(
    student_name: str,
    reg_no: str,
    approved_items: Iterable[dict],
    lab_name: str = LAB_NAME,
    semester: str = SEMESTER,
) -> bytes:
    """Build the A4 PDF containing Title, Certificate, Index, and approved Experiment pages.

    Uses two passes when experiments are present so the Index Page No. column
    shows exact 1-based ranges starting from the first experiment page.
    """
    # Always order experiments by experiment number
    items_list = sorted(
        list(approved_items),
        key=lambda item: item.get("number", 0),
    )

    if not items_list:
        pdf_bytes, _ = _render_pdf_pass(
            student_name, reg_no, [], {}, None, lab_name=lab_name, semester=semester
        )
        return pdf_bytes

    # Pass 1: measure exact start/end document pages for every experiment
    _, tracker = _render_pdf_pass(
        student_name, reg_no, items_list, {}, None, lab_name=lab_name, semester=semester
    )
    first_exp_doc_page = tracker[1]["start"]
    page_ranges = {
        idx: _format_range(
            tracker[idx]["start"] - first_exp_doc_page + 1,
            tracker[idx]["end"] - first_exp_doc_page + 1,
        )
        for idx in range(1, len(items_list) + 1)
    }

    # Pass 2: render final PDF with exact Page No. ranges and bottom page numbers
    pdf_bytes, _ = _render_pdf_pass(
        student_name,
        reg_no,
        items_list,
        page_ranges,
        first_exp_doc_page,
        lab_name=lab_name,
        semester=semester,
    )
    return pdf_bytes
