"""PDF helpers shared by the importer and the preview API: text layer, page rendering and coordinate based table reading."""
import base64
import re
from io import BytesIO

LINE_TOLERANCE = 3
CELL_GAP = 4


def read_text(path):
    """Return the text layer of every page. Scanned pages and unreadable files return empty strings."""
    from pypdf import PdfReader

    try:
        reader = PdfReader(str(path))
    except Exception:
        return []
    pages = []
    for page in reader.pages:
        try:
            pages.append(page.extract_text() or "")
        except Exception:
            pages.append("")
    return pages


def page_count(path):
    import pypdfium2 as pdfium

    return len(pdfium.PdfDocument(str(path)))


def render_pages(path, first=1, last=None, scale=1.5, quality=80):
    """Render pages as JPEG bytes so scans and badly encoded text layers stay readable."""
    import pypdfium2 as pdfium

    document = pdfium.PdfDocument(str(path))
    last = min(last or len(document), len(document))
    images = []
    for index in range(max(first - 1, 0), last):
        bitmap = document[index].render(scale=scale)
        stream = BytesIO()
        bitmap.to_pil().save(stream, format="JPEG", quality=quality)
        images.append(base64.b64encode(stream.getvalue()).decode("ascii"))
    return images


def page_lines(path, page_number, y_min=0, y_max=10**6):
    """Return one page as lines of cells: [(text, x0, x1), ...] ordered left to right."""
    import pdfplumber

    with pdfplumber.open(str(path)) as pdf:
        page = pdf.pages[page_number - 1]
        rows = {}
        for word in page.extract_words():
            top = word["top"]
            if not (y_min <= top <= y_max):
                continue
            key = next((known for known in rows if abs(known - top) <= LINE_TOLERANCE), top)
            rows.setdefault(key, []).append(word)
        lines = []
        for top in sorted(rows):
            words = sorted(rows[top], key=lambda item: item["x0"])
            cells = []
            current = []
            for word in words:
                if current and word["x0"] - current[-1]["x1"] > CELL_GAP:
                    cells.append(current)
                    current = []
                current.append(word)
            if current:
                cells.append(current)
            lines.append({"top": top, "cells": [(" ".join(word["text"] for word in cell), cell[0]["x0"], cell[-1]["x1"]) for cell in cells]})
        return lines


def line_text(line):
    return " ".join(cell[0] for cell in line["cells"])


def cells_between(line, x_min, x_max):
    """Join the cells of one line whose left edge falls inside a column range."""
    return " ".join(cell[0] for cell in line["cells"] if x_min <= cell[1] < x_max).strip()


def find_line(lines, *keywords, start=0):
    for index in range(start, len(lines)):
        text = line_text(lines[index])
        if all(keyword in text for keyword in keywords):
            return index
    return None


def column_starts(line):
    return [cell[1] for cell in line["cells"]]


def read_row(line, starts, margin=8):
    """Split one line into columns. starts are the x positions of the header cells."""
    values = ["" for _ in starts]
    for text, x0, _ in line["cells"]:
        index = 0
        for position, start in enumerate(starts):
            if x0 >= start - margin:
                index = position
        values[index] = (values[index] + " " + text).strip()
    return values


def clean_number(text):
    match = re.search(r"\d+(?:\.\d+)?", text or "")
    return match.group(0) if match else ""
