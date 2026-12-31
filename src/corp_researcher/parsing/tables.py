"""Deterministic HTML table normalizer, decoy scorer, unit detector, and footnote linker.

Pure parsing module: zero live HTTP calls, zero LLM SDK imports, zero DB sessions.
"""

from __future__ import annotations

import re
import warnings
from decimal import Decimal, InvalidOperation

from bs4 import BeautifulSoup, Tag, XMLParsedAsHTMLWarning
from pydantic import BaseModel, ConfigDict, Field

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)

CURRENCY_TOKENS = frozenset({"$", "US$", "CAD", "C$", "EUR", "€", "GBP", "£"})
ZERO_TOKENS = frozenset({"", "-", "—", "–", "$—", "$-", "$–", "N/A", "NA", "NONE", "NIL"})
PARTIAL_YEAR_KEYWORDS = ("interim", "former", "retired", "acting", "co-ceo", "departed")

_MARKER_RE = re.compile(r"^\(?([0-9]+|[a-zA-Z]|\*)\)?$")
_FOOTNOTE_LINE_RE = re.compile(r"^\s*\(?([0-9]+|[a-zA-Z]|\*)\)\s+(.+)$")


class ParsingError(Exception):
    """Raised when no candidate Summary Compensation Table can be extracted."""


class NumericParseError(ParsingError):
    """Raised when a non-empty numeric cell cannot be safely parsed to Decimal."""


class ImageTableDetectedError(ParsingError):
    """Raised when a compensation section embeds an unselectable <img> table."""

    code: str = "image_based_table_detected"


class NormalizedTable(BaseModel):
    """Cleaned 2D representation of an HTML Summary Compensation Table candidate."""

    model_config = ConfigDict(frozen=True)

    headers: list[str]
    rows: list[list[str]]
    currency: str = "USD"
    unit_multiplier: int = 1
    score: int = 0
    context_text: str = ""
    footnote_markers: list[str] = Field(default_factory=list)
    footnotes: dict[str, str] = Field(default_factory=dict)


def parse_money_cell(raw: str) -> Decimal:
    """Parse a raw compensation table cell into a ``Decimal``.

    Known zero placeholders (dashes, ``N/A``, empty string) become ``Decimal("0")``.
    Unparseable non-empty strings raise ``NumericParseError`` instead of silently
    coercing to zero.
    """
    cleaned = re.sub(r"\s+", " ", raw).strip()
    # Strip trailing footnote markers such as "(1)" or "(a)"
    cleaned = re.sub(r"\s*\((?:[0-9]+|[a-zA-Z]|\*)\)\s*$", "", cleaned).strip()

    if cleaned.upper() in ZERO_TOKENS:
        return Decimal("0")

    negative = False
    if cleaned.startswith("(") and cleaned.endswith(")"):
        negative = True
        cleaned = cleaned[1:-1].strip()

    # Remove currency symbols/codes and thousands separators
    cleaned = re.sub(r"(?:US\$|C\$|CAD|EUR|GBP|\$|€|£|,)", "", cleaned, flags=re.IGNORECASE).strip()

    if cleaned.upper() in ZERO_TOKENS:
        return Decimal("0")

    try:
        value = Decimal(cleaned)
    except InvalidOperation as exc:
        raise NumericParseError(f"Cannot parse numeric compensation cell: {raw!r}") from exc

    return -value if negative else value


def detect_unit_and_currency(context_text: str) -> tuple[int, str]:
    """Infer (unit_multiplier, currency_code) from table caption/header text."""
    text = context_text.lower()

    if "in millions" in text or "(millions)" in text:
        multiplier = 1_000_000
    elif "in thousands" in text or "(thousands)" in text or "($000" in text:
        multiplier = 1_000
    else:
        multiplier = 1

    if "canadian" in text or re.search(r"\bcad\b", text) or "c$" in text:
        currency = "CAD"
    elif "euro" in text or re.search(r"\beur\b", text) or "€" in text:
        currency = "EUR"
    elif "pound" in text or re.search(r"\bgbp\b", text) or "£" in text:
        currency = "GBP"
    else:
        currency = "USD"

    return multiplier, currency


def is_partial_year_role(title: str) -> bool:
    """Return True if an executive title signals a partial-year or co-CEO role."""
    lowered = title.lower()
    return any(keyword in lowered for keyword in PARTIAL_YEAR_KEYWORDS)


def _clean_cell_text(cell: Tag) -> tuple[str, list[str]]:
    """Extract readable cell text and any superscript footnote markers."""
    markers: list[str] = []
    # Copy cell text without mutating the original soup tree
    clone = BeautifulSoup(str(cell), "lxml")
    for sup in clone.find_all("sup"):
        sup_text = sup.get_text(" ", strip=True)
        match = _MARKER_RE.match(sup_text)
        if match:
            markers.append(match.group(1))
        sup.decompose()

    text = clone.get_text(" ", strip=True)
    text = re.sub(r"\s+", " ", text).strip()
    return text, markers


def _expand_grid(table_tag: Tag) -> tuple[list[list[str]], list[str]]:
    """Expand ``colspan`` and ``rowspan`` attributes into a rectangular 2D grid."""
    tr_tags = table_tag.find_all("tr")
    grid: list[list[str]] = []
    markers: list[str] = []
    pending_rowspans: dict[tuple[int, int], str] = {}

    for r_idx, tr in enumerate(tr_tags):
        row: list[str] = []
        c_idx = 0
        cells = tr.find_all(["th", "td"], recursive=False)
        has_own_text = False
        for cell in cells:
            while (r_idx, c_idx) in pending_rowspans:
                row.append(pending_rowspans.pop((r_idx, c_idx)))
                c_idx += 1

            text, cell_markers = _clean_cell_text(cell)
            if text:
                has_own_text = True
            markers.extend(cell_markers)

            try:
                colspan = max(1, int(str(cell.get("colspan", "1"))))
            except ValueError:
                colspan = 1
            try:
                rowspan = max(1, int(str(cell.get("rowspan", "1"))))
            except ValueError:
                rowspan = 1

            for dc in range(colspan):
                row.append(text if dc == 0 else "")
                for dr in range(1, rowspan):
                    pending_rowspans[(r_idx + dr, c_idx + dc)] = text if dc == 0 else ""
            c_idx += colspan

        while (r_idx, c_idx) in pending_rowspans:
            row.append(pending_rowspans.pop((r_idx, c_idx)))
            c_idx += 1

        # Skip spacer/sub-header rows that contain no text of their own (only carried rowspans)
        if has_own_text:
            grid.append(row)

    if not grid:
        return [], _dedupe_preserve_order(markers)

    max_cols = max(len(r) for r in grid)
    padded = [r + [""] * (max_cols - len(r)) for r in grid]
    return padded, _dedupe_preserve_order(markers)


def _dedupe_preserve_order(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


def _merge_currency_spacer_columns(grid: list[list[str]]) -> list[list[str]]:
    """Merge standalone currency symbol columns (e.g., ``$``) into the next column."""
    if not grid:
        return grid
    num_rows = len(grid)
    num_cols = len(grid[0])

    col_idx = 0
    # Inspect data rows (skip header row) so header labels like "Salary ($)"
    # do not prevent merging standalone currency spacer columns below them.
    data_start = 1 if num_rows > 1 else 0
    while col_idx < num_cols - 1:
        non_empty = [
            grid[r][col_idx].strip()
            for r in range(data_start, num_rows)
            if grid[r][col_idx].strip()
        ]
        if non_empty and all(val.upper() in CURRENCY_TOKENS for val in non_empty):
            for r in range(data_start, num_rows):
                symbol = grid[r][col_idx].strip()
                nxt = grid[r][col_idx + 1].strip()
                if symbol and nxt:
                    grid[r][col_idx + 1] = f"{symbol}{nxt}"
                elif symbol:
                    grid[r][col_idx + 1] = symbol
                grid[r][col_idx] = ""
            # Carry the header label onto the merged numeric column if target header is blank
            for r in range(data_start):
                if grid[r][col_idx].strip() and not grid[r][col_idx + 1].strip():
                    grid[r][col_idx + 1] = grid[r][col_idx]
                grid[r][col_idx] = ""
        col_idx += 1

    # Drop columns that are completely empty across all rows
    keep_cols = [c for c in range(num_cols) if any(grid[r][c].strip() for r in range(num_rows))]
    return [[row[c] for c in keep_cols] for row in grid]


def normalize_html_table(table_tag: Tag) -> tuple[list[list[str]], list[str]]:
    """Expand spans, merge currency spacer columns, and drop empty rows/columns."""
    grid, markers = _expand_grid(table_tag)
    if not grid:
        return [], markers
    cleaned = _merge_currency_spacer_columns(grid)
    return cleaned, markers


def _preceding_context_text(table_tag: Tag, max_siblings: int = 3) -> str:
    """Collect text from headings/paragraphs immediately preceding the table."""
    parts: list[str] = []
    node = table_tag.find_previous_sibling()
    count = 0
    while node is not None and count < max_siblings:
        if isinstance(node, Tag):
            if node.name == "table":
                break
            txt = re.sub(r"\s+", " ", node.get_text(" ", strip=True)).strip()
            if txt:
                parts.append(txt)
                count += 1
        node = node.find_previous_sibling()
    parts.reverse()
    return " ".join(parts)


def extract_linked_footnotes(table_tag: Tag, markers: list[str]) -> dict[str, str]:
    """Scan sibling elements immediately after ``table_tag`` for footnote definitions."""
    wanted = set(markers)
    footnotes: dict[str, str] = {}
    node = table_tag.find_next_sibling()
    scanned = 0
    while node is not None and scanned < 15:
        if isinstance(node, Tag):
            if node.name == "table":
                break
            text = re.sub(r"\s+", " ", node.get_text(" ", strip=True)).strip()
            match = _FOOTNOTE_LINE_RE.match(text)
            if match:
                key, body = match.group(1), match.group(2).strip()
                if not wanted or key in wanted:
                    footnotes[key] = body
            scanned += 1
        node = node.find_next_sibling()
    return footnotes


def score_sct_candidate(grid: list[list[str]], context_text: str) -> int:
    """Score a candidate table for likelihood of being the Item 402 SCT."""
    if not grid:
        return -100

    header_text = " ".join(grid[0]).lower()
    ctx_lower = context_text.lower()
    score = 0

    if "summary compensation table" in ctx_lower:
        score += 40
    if "realized pay" in ctx_lower or "realized salary" in header_text:
        score -= 35
    if "target pay" in ctx_lower or "vested equity" in header_text:
        score -= 20

    keyword_weights = {
        "name and principal position": 25,
        "year": 10,
        "salary": 15,
        "bonus": 10,
        "stock awards": 15,
        "option awards": 10,
        "non-equity incentive": 20,
        "pension": 10,
        "all other compensation": 20,
        "total": 15,
    }
    for kw, weight in keyword_weights.items():
        if kw in header_text:
            score += weight

    return score


def detect_image_compensation_table(html: str) -> bool:
    """Return True if an ``<img>`` appears near a compensation heading without an HTML table."""
    soup = BeautifulSoup(html, "lxml")
    for img in soup.find_all("img"):
        alt_text = str(img.get("alt", "")).lower()
        ctx_text = _preceding_context_text(img, max_siblings=3).lower()
        combined = f"{alt_text} {ctx_text}"
        if "summary compensation" in combined or "executive compensation" in combined:
            return True
    return False


def select_best_sct_table(html: str, *, min_score: int = 50) -> NormalizedTable:
    """Parse an HTML document and return the highest-scoring SCT candidate."""
    soup = BeautifulSoup(html, "lxml")
    tables = soup.find_all("table")
    if not tables:
        if detect_image_compensation_table(html):
            raise ImageTableDetectedError(
                "image_based_table_detected: Summary Compensation Table is embedded as an image."
            )
        raise ParsingError("No HTML tables found in filing.")

    best: NormalizedTable | None = None
    for table_tag in tables:
        grid, markers = normalize_html_table(table_tag)
        if len(grid) < 2:
            continue
        context_text = _preceding_context_text(table_tag)
        score = score_sct_candidate(grid, context_text)
        if best is None or score > best.score:
            headers = grid[0]
            rows = grid[1:]
            unit_ctx = f"{context_text} {' '.join(headers)}"
            unit_multiplier, currency = detect_unit_and_currency(unit_ctx)
            footnotes = extract_linked_footnotes(table_tag, markers)
            best = NormalizedTable(
                headers=headers,
                rows=rows,
                currency=currency,
                unit_multiplier=unit_multiplier,
                score=score,
                context_text=context_text,
                footnote_markers=markers,
                footnotes=footnotes,
            )

    if best is None or best.score < min_score:
        if detect_image_compensation_table(html):
            raise ImageTableDetectedError(
                "image_based_table_detected: Summary Compensation Table is embedded as an image."
            )
        best_score = best.score if best is not None else -1
        raise ParsingError(
            f"No candidate Summary Compensation Table met minimum score {min_score} "
            f"(best score: {best_score})."
        )
    return best
