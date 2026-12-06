"""Multi-format ingestion parsers for PDF, Markdown, JSON/JSONL, CSV, and application logs.

All parsers strip/redact sensitive secrets (Bearer tokens, API keys, passwords, emails)
before text enters chunking, PostgreSQL, or Qdrant vector storage.
"""

from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass, field
from typing import Any, Literal

from pypdf import PdfReader

SourceType = Literal["markdown", "pdf", "json", "csv", "log", "text"]

_SECRET_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9\-._~+/]+=*"), r"\1[REDACTED_TOKEN]"),
    (
        re.compile(r"(?i)(password|passwd|pwd|secret|api_key|apikey|token)\s*([:=])\s*['\"]?[^\s,'\";]+['\"]?"),
        r"\1\2[REDACTED]",
    ),
    (
        re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
        "[REDACTED_JWT]",
    ),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED_AWS_KEY]"),
    (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
]


def redact_sensitive_text(text: str) -> str:
    """Deterministically redact common credentials, JWTs, API keys, and emails."""
    redacted = text
    for pattern, replacement in _SECRET_PATTERNS:
        redacted = pattern.sub(replacement, redacted)
    return redacted


@dataclass
class ParsedSection:
    """Logical section extracted from a source artifact."""

    heading: str
    content: str
    page: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class ParsedDocument:
    """Normalized parsed document prior to chunking and indexing."""

    title: str
    source_type: SourceType
    raw_text: str
    sections: list[ParsedSection]
    metadata: dict[str, Any] = field(default_factory=dict)


def parse_markdown(text: str, *, title: str | None = None) -> ParsedDocument:
    """Parse Markdown while preserving heading hierarchy as logical sections."""
    clean = redact_sensitive_text(text)
    lines = clean.splitlines()
    sections: list[ParsedSection] = []
    current_heading = title or "Overview"
    buffer: list[str] = []
    detected_title = title

    for line in lines:
        heading_match = re.match(r"^(#{1,6})\s+(.+)$", line.strip())
        if heading_match:
            if buffer:
                body = "\n".join(buffer).strip()
                if body:
                    sections.append(ParsedSection(heading=current_heading, content=body))
                buffer = []
            heading_text = heading_match.group(2).strip()
            if detected_title is None and len(heading_match.group(1)) == 1:
                detected_title = heading_text
            current_heading = heading_text
        else:
            buffer.append(line)

    if buffer:
        body = "\n".join(buffer).strip()
        if body:
            sections.append(ParsedSection(heading=current_heading, content=body))

    if not sections and clean.strip():
        sections.append(ParsedSection(heading=current_heading, content=clean.strip()))

    return ParsedDocument(
        title=detected_title or "Untitled Markdown Document",
        source_type="markdown",
        raw_text=clean,
        sections=sections,
    )


def parse_pdf(data: bytes, *, title: str = "Untitled PDF Document") -> ParsedDocument:
    """Extract text page-by-page from a PDF byte stream using pypdf."""
    try:
        reader = PdfReader(io.BytesIO(data))
    except Exception as exc:
        raise ValueError(f"Failed to parse PDF document: {exc}") from exc

    sections: list[ParsedSection] = []
    all_text_parts: list[str] = []

    for idx, page in enumerate(reader.pages, start=1):
        extracted = redact_sensitive_text((page.extract_text() or "").strip())
        if extracted:
            all_text_parts.append(extracted)
            sections.append(
                ParsedSection(
                    heading=f"{title} — Page {idx}",
                    content=extracted,
                    page=idx,
                )
            )

    if not sections:
        raise ValueError("PDF document contained no extractable text.")

    return ParsedDocument(
        title=title,
        source_type="pdf",
        raw_text="\n\n".join(all_text_parts),
        sections=sections,
        metadata={"page_count": len(reader.pages)},
    )


def parse_json_or_jsonl(text: str, *, title: str = "Structured JSON Document") -> ParsedDocument:
    """Parse a JSON object, JSON array, or JSONL stream into readable sections."""
    clean = redact_sensitive_text(text).strip()
    if not clean:
        raise ValueError("JSON document is empty.")

    records: list[Any] = []
    try:
        parsed = json.loads(clean)
        if isinstance(parsed, list):
            records = parsed
        else:
            records = [parsed]
    except json.JSONDecodeError:
        # Attempt JSONL line-by-line
        for line_no, line in enumerate(clean.splitlines(), start=1):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                records.append(json.loads(stripped))
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSON at line {line_no}: {exc}") from exc

    sections: list[ParsedSection] = []
    text_parts: list[str] = []
    for idx, rec in enumerate(records):
        rendered = json.dumps(rec, indent=2, sort_keys=True) if isinstance(rec, (dict, list)) else str(rec)
        heading = (
            str(rec.get("title") or rec.get("id") or rec.get("service") or f"Record {idx + 1}")
            if isinstance(rec, dict)
            else f"Record {idx + 1}"
        )
        sections.append(ParsedSection(heading=heading, content=rendered))
        text_parts.append(rendered)

    return ParsedDocument(
        title=title,
        source_type="json",
        raw_text="\n\n".join(text_parts),
        sections=sections,
        metadata={"record_count": len(records)},
    )


def parse_csv(text: str, *, title: str = "CSV Table Document") -> ParsedDocument:
    """Parse CSV rows into structured key=value text sections."""
    clean = redact_sensitive_text(text).strip()
    if not clean:
        raise ValueError("CSV document is empty.")

    reader = csv.DictReader(io.StringIO(clean))
    if not reader.fieldnames:
        raise ValueError("CSV document is missing a header row.")

    rows = list(reader)
    if not rows:
        raise ValueError("CSV document contains headers but zero data rows.")

    sections: list[ParsedSection] = []
    rendered_rows: list[str] = []
    batch_size = 10
    for start in range(0, len(rows), batch_size):
        batch = rows[start : start + batch_size]
        lines = [
            "; ".join(f"{k}: {v}" for k, v in row.items() if k is not None and v not in (None, "")) for row in batch
        ]
        block = "\n".join(lines)
        sections.append(
            ParsedSection(
                heading=f"{title} (Rows {start + 1}-{start + len(batch)})",
                content=block,
            )
        )
        rendered_rows.append(block)

    return ParsedDocument(
        title=title,
        source_type="csv",
        raw_text="\n".join(rendered_rows),
        sections=sections,
        metadata={"row_count": len(rows), "columns": list(reader.fieldnames)},
    )


def parse_logs(text: str, *, title: str = "Application Log Capture") -> ParsedDocument:
    """Parse structured JSON logs or plaintext log lines into grouped diagnostic blocks."""
    clean = redact_sensitive_text(text).strip()
    if not clean:
        raise ValueError("Log capture is empty.")

    raw_lines = [ln.strip() for ln in clean.splitlines() if ln.strip()]
    normalized_lines: list[str] = []
    levels_seen: set[str] = set()

    for line in raw_lines:
        if line.startswith("{") and line.endswith("}"):
            try:
                obj = json.loads(line)
                lvl = str(obj.get("level") or obj.get("severity") or "INFO").upper()
                svc = str(obj.get("service") or obj.get("logger") or "unknown")
                ts = str(obj.get("timestamp") or obj.get("ts") or "")
                msg = str(obj.get("message") or obj.get("event") or line)
                levels_seen.add(lvl)
                normalized_lines.append(f"[{ts}] {lvl} {svc}: {msg}".strip())
                continue
            except json.JSONDecodeError:
                pass
        lvl_match = re.search(r"\b(DEBUG|INFO|WARN|WARNING|ERROR|CRITICAL|FATAL)\b", line, re.I)
        if lvl_match:
            levels_seen.add(lvl_match.group(1).upper())
        normalized_lines.append(line)

    sections: list[ParsedSection] = []
    block_size = 20
    for start in range(0, len(normalized_lines), block_size):
        end_line = min(start + block_size, len(normalized_lines))
        block = "\n".join(normalized_lines[start:end_line])
        sections.append(
            ParsedSection(
                heading=f"{title} (Lines {start + 1}-{end_line})",
                content=block,
            )
        )

    return ParsedDocument(
        title=title,
        source_type="log",
        raw_text="\n".join(normalized_lines),
        sections=sections,
        metadata={"line_count": len(normalized_lines), "levels": sorted(levels_seen)},
    )


def parse_document(
    *,
    source_type: SourceType,
    content: str | bytes,
    title: str | None = None,
) -> ParsedDocument:
    """Dispatch document parsing based on declared source_type."""
    if source_type == "pdf":
        raw_bytes = content if isinstance(content, bytes) else content.encode("utf-8")
        return parse_pdf(raw_bytes, title=title or "Untitled PDF Document")

    text = content.decode("utf-8", errors="replace") if isinstance(content, bytes) else content
    if source_type == "markdown":
        return parse_markdown(text, title=title)
    if source_type == "json":
        return parse_json_or_jsonl(text, title=title or "Structured JSON Document")
    if source_type == "csv":
        return parse_csv(text, title=title or "CSV Table Document")
    if source_type == "log":
        return parse_logs(text, title=title or "Application Log Capture")

    clean = redact_sensitive_text(text).strip()
    if not clean:
        raise ValueError("Text document is empty.")
    return ParsedDocument(
        title=title or "Text Document",
        source_type="text",
        raw_text=clean,
        sections=[ParsedSection(heading=title or "Overview", content=clean)],
    )
