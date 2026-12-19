"""Generate Professional PDF Manuals from README.md and SETUP_GUIDE.md with Embedded Screenshots."""

from __future__ import annotations

import re
from pathlib import Path

from fpdf import FPDF
from PIL import Image


ROOT_DIR = Path(__file__).resolve().parent.parent
DOCS_DIR = ROOT_DIR / "docs"

IMG_RE = re.compile(r"^!\[([^\]]*)\]\(([^)]+)\)\s*$")
LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")


def clean_md_text(text: str) -> str:
    """Strip markdown inline formatting and map Unicode glyphs to crisp Latin-1 equivalents."""
    s = LINK_RE.sub(r"\1", text)
    s = s.replace("<br>", " | ").replace("<br/>", " | ")
    s = re.sub(r"`([^`]+)`", r"\1", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"\1", s)
    s = re.sub(r"\*([^*]+)\*", r"\1", s)
    replacements = {
        "—": "-",
        "–": "-",
        "→": "->",
        "←": "<-",
        "×": "x",
        "≥": ">=",
        "≤": "<=",
        "&ge;": ">=",
        "&lt;": "<",
        "&gt;": ">",
        "&amp;": "&",
        "°": " deg",
        "•": "-",
        "“": '"',
        "”": '"',
        "’": "'",
        "‘": "'",
        "…": "...",
    }
    for k, v in replacements.items():
        s = s.replace(k, v)
    return s.encode("latin-1", errors="replace").decode("latin-1").strip()


class ManualPDF(FPDF):
    def __init__(self, doc_title: str) -> None:
        super().__init__(orientation="P", unit="mm", format="A4")
        self.doc_title = clean_md_text(doc_title)
        self.set_auto_page_break(auto=True, margin=15)
        self.set_margins(14, 16, 14)

    def header(self) -> None:
        if self.page_no() == 1:
            return
        self.set_font("Helvetica", "I", 8)
        self.set_text_color(100, 116, 139)
        self.cell(0, 6, self.doc_title, align="L")
        self.cell(0, 6, f"Page {self.page_no()}", align="R", ln=True)
        self.set_draw_color(226, 232, 240)
        self.line(14, 13, 196, 13)
        self.ln(2)

    def footer(self) -> None:
        self.set_y(-11)
        self.set_font("Helvetica", "", 8)
        self.set_text_color(148, 163, 184)
        self.cell(0, 5, "EdgeGate ANPR & Boom Barrier System - 100% Offline Edge Security", align="C")


def _add_cover(pdf: ManualPDF, title: str, subtitle: str) -> None:
    pdf.add_page()
    pdf.set_fill_color(10, 15, 28)
    pdf.rect(0, 0, 210, 62, style="F")
    pdf.set_xy(14, 16)
    pdf.set_font("Helvetica", "B", 20)
    pdf.set_text_color(16, 185, 129)
    pdf.multi_cell(182, 9, clean_md_text(title))
    pdf.set_x(14)
    pdf.set_font("Helvetica", "", 11)
    pdf.set_text_color(226, 232, 240)
    pdf.multi_cell(182, 6, clean_md_text(subtitle))
    pdf.set_xy(14, 68)


def _render_image(pdf: ManualPDF, img_path: Path, caption: str) -> None:
    if not img_path.is_file():
        return
    with Image.open(img_path) as im:
        w_px, h_px = im.size
    max_w_mm = 180.0
    max_h_mm = 118.0
    aspect = h_px / float(max(1, w_px))
    disp_w = max_w_mm
    disp_h = disp_w * aspect
    if disp_h > max_h_mm:
        disp_h = max_h_mm
        disp_w = disp_h / aspect

    if pdf.get_y() + disp_h + 14 > 280:
        pdf.add_page()

    x = (210.0 - disp_w) / 2.0
    y = pdf.get_y() + 2
    pdf.set_draw_color(203, 213, 225)
    pdf.rect(x - 0.6, y - 0.6, disp_w + 1.2, disp_h + 1.2)
    pdf.image(str(img_path), x=x, y=y, w=disp_w, h=disp_h)
    pdf.set_y(y + disp_h + 2)
    if caption:
        pdf.set_font("Helvetica", "I", 8.5)
        pdf.set_text_color(71, 85, 105)
        pdf.set_x(14)
        pdf.cell(182, 5, clean_md_text(f"Figure: {caption}"), align="C", ln=True)
    pdf.ln(2)


def _render_table(pdf: ManualPDF, table_lines: list[str]) -> None:
    rows: list[list[str]] = []
    for idx, line in enumerate(table_lines):
        cells = [clean_md_text(c) for c in line.strip().strip("|").split("|")]
        if idx == 1 and all(set(c.replace(":", "").replace("-", "").strip()) == set() for c in cells):
            continue
        rows.append(cells)
    if not rows:
        return

    num_cols = max(len(r) for r in rows)
    total_w = 182.0
    col_w = total_w / float(max(1, num_cols))
    # Give wider columns to description/how-to columns in 4-column tables
    if num_cols == 4:
        col_widths = [34.0, 52.0, 44.0, 52.0]
    elif num_cols == 3:
        col_widths = [42.0, 48.0, 92.0]
    else:
        col_widths = [col_w] * num_cols

    pdf.ln(2)
    for r_idx, row in enumerate(rows):
        padded = row + [""] * (num_cols - len(row))
        is_header = r_idx == 0
        pdf.set_font("Helvetica", "B" if is_header else "", 8)
        line_h = 4.6

        # Estimate row height by calculating wrapped line count per cell
        max_lines = 1
        for c_idx, cell_txt in enumerate(padded):
            w_avail = max(8.0, col_widths[c_idx] - 3.0)
            lines = pdf.multi_cell(w_avail, line_h, cell_txt, split_only=True)
            max_lines = max(max_lines, len(lines) or 1)
        row_h = max_lines * line_h + 3.0

        if pdf.get_y() + row_h > 278:
            pdf.add_page()

        y_start = pdf.get_y()
        x_cur = 14.0
        for c_idx, cell_txt in enumerate(padded):
            w = col_widths[c_idx]
            if is_header:
                pdf.set_fill_color(15, 23, 42)
                pdf.set_text_color(255, 255, 255)
            elif r_idx % 2 == 1:
                pdf.set_fill_color(248, 250, 252)
                pdf.set_text_color(30, 41, 59)
            else:
                pdf.set_fill_color(255, 255, 255)
                pdf.set_text_color(30, 41, 59)

            pdf.set_draw_color(203, 213, 225)
            pdf.rect(x_cur, y_start, w, row_h, style="DF")
            pdf.set_xy(x_cur + 1.5, y_start + 1.5)
            pdf.multi_cell(w - 3.0, line_h, cell_txt)
            x_cur += w
        pdf.set_xy(14, y_start + row_h)
    pdf.set_x(14)
    pdf.ln(3)


def markdown_to_pdf(md_path: Path, out_pdf: Path, cover_title: str, cover_sub: str) -> None:
    lines = md_path.read_text(encoding="utf-8").splitlines()
    pdf = ManualPDF(cover_title)
    _add_cover(pdf, cover_title, cover_sub)

    i = 0
    in_code = False
    code_buf: list[str] = []

    while i < len(lines):
        raw = lines[i]
        stripped = raw.strip()

        if stripped.startswith("```"):
            if not in_code:
                in_code = True
                code_buf = []
            else:
                in_code = False
                if code_buf:
                    pdf.set_fill_color(241, 245, 249)
                    pdf.set_draw_color(203, 213, 225)
                    pdf.set_font("Courier", "", 8)
                    pdf.set_text_color(15, 23, 42)
                    code_text = clean_md_text("\n".join(code_buf))
                    pdf.set_x(14)
                    pdf.multi_cell(182, 4.5, code_text, border=1, fill=True)
                    pdf.ln(2)
            i += 1
            continue

        if in_code:
            code_buf.append(raw)
            i += 1
            continue

        if not stripped or stripped == "---":
            if stripped == "---":
                pdf.set_draw_color(226, 232, 240)
                pdf.line(14, pdf.get_y() + 1, 196, pdf.get_y() + 1)
                pdf.ln(3)
            else:
                pdf.ln(2)
            i += 1
            continue

        img_m = IMG_RE.match(stripped)
        if img_m:
            alt_text, rel_path = img_m.group(1), img_m.group(2)
            _render_image(pdf, (ROOT_DIR / rel_path).resolve(), alt_text)
            i += 1
            continue

        if stripped.startswith("|"):
            t_lines = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                t_lines.append(lines[i])
                i += 1
            _render_table(pdf, t_lines)
            continue

        if stripped.startswith("# "):
            # Skip duplicate H1 on cover page
            if pdf.page_no() == 1 and pdf.get_y() < 80:
                i += 1
                continue
            pdf.ln(3)
            pdf.set_font("Helvetica", "B", 15)
            pdf.set_text_color(15, 23, 42)
            pdf.set_x(14)
            pdf.multi_cell(182, 7, clean_md_text(stripped[2:]))
            pdf.ln(1)
            i += 1
            continue

        if stripped.startswith("## "):
            if pdf.get_y() > 252:
                pdf.add_page()
            pdf.ln(3)
            pdf.set_fill_color(236, 253, 245)
            pdf.set_text_color(6, 95, 70)
            pdf.set_font("Helvetica", "B", 12.5)
            pdf.set_x(14)
            pdf.multi_cell(182, 7, clean_md_text(stripped[3:]), fill=True)
            pdf.ln(1.5)
            i += 1
            continue

        if stripped.startswith("### "):
            if pdf.get_y() > 260:
                pdf.add_page()
            pdf.ln(2)
            pdf.set_font("Helvetica", "B", 10.5)
            pdf.set_text_color(30, 64, 175)
            pdf.set_x(14)
            pdf.multi_cell(182, 6, clean_md_text(stripped[4:]))
            pdf.ln(0.5)
            i += 1
            continue

        if stripped.startswith(">"):
            quote_lines = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                q = lines[i].strip()[1:].strip()
                if not q.startswith("[!"):
                    quote_lines.append(q)
                else:
                    quote_lines.append(q.replace("[!", "").replace("]", ":"))
                i += 1
            if quote_lines:
                pdf.set_fill_color(254, 249, 195)
                pdf.set_draw_color(234, 179, 8)
                pdf.set_font("Helvetica", "", 9)
                pdf.set_text_color(113, 63, 18)
                pdf.set_x(14)
                pdf.multi_cell(182, 5, clean_md_text(" ".join(quote_lines)), border=1, fill=True)
                pdf.ln(2)
            continue

        # Bullet / numbered / paragraph text
        pdf.set_x(14)
        pdf.set_font("Helvetica", "", 9.5)
        pdf.set_text_color(30, 41, 59)
        if stripped.startswith("- "):
            pdf.set_x(18)
            pdf.multi_cell(178, 5, clean_md_text("- " + stripped[2:]))
        else:
            pdf.multi_cell(182, 5, clean_md_text(stripped))
        i += 1

    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(out_pdf))
    print(f"Generated {out_pdf} ({out_pdf.stat().st_size} bytes, {pdf.page_no()} pages)")


def main() -> int:
    markdown_to_pdf(
        ROOT_DIR / "README.md",
        DOCS_DIR / "EdgeGate_ANPR_README.pdf",
        "EdgeGate ANPR — System Overview & Client Deployment Manual",
        "24x7 Autonomous Gate, Boom Barrier, IP Protection & Resident Alert Platform",
    )
    markdown_to_pdf(
        ROOT_DIR / "SETUP_GUIDE.md",
        DOCS_DIR / "EdgeGate_ANPR_Setup_Guide.pdf",
        "EdgeGate ANPR — Complete Client Setup, Parameters & FAQ Manual",
        "Step-by-Step Guide with Live Screenshots, Highlighted Parameters & End-to-End Flowchart",
    )
    company_md = ROOT_DIR / "privateforCompanyOnly" / "EdgeGate_Company_Internal_Guide.md"
    if company_md.is_file():
        markdown_to_pdf(
            company_md,
            ROOT_DIR / "privateforCompanyOnly" / "EdgeGate_Company_Internal_Guide.pdf",
            "EdgeGate ANPR - CONFIDENTIAL Company Internal Guide",
            "Vendor Build, Pendrive Security, IP Protection & AMC License Key Manual",
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
