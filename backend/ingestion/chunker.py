"""Structure-aware chunking and domain metadata extraction for runbooks and logs."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Any

from backend.ingestion.parsers import ParsedDocument

KNOWN_SERVICES = (
    "api-gateway",
    "auth-service",
    "payment-service",
    "inventory-service",
    "notification-service",
    "postgres-primary",
    "valkey-cache",
    "rabbitmq-broker",
)

_ERROR_CODE_RE = re.compile(
    r"\b(?:HTTP[_\s]?(?:4\d\d|5\d\d)|ERR_[A-Z0-9_]+|SQLSTATE\s*[A-Z0-9]{5}|OOMKilled|502|503|504|429)\b"
)


@dataclass
class ChunkSpec:
    """Single text chunk with provenance and domain metadata."""

    chunk_index: int
    content: str
    section: str
    page: int | None
    token_estimate: int
    metadata: dict[str, Any] = field(default_factory=dict)


def estimate_tokens(text: str) -> int:
    """Fast deterministic token approximation (~4 chars/token for English + technical text)."""
    return max(1, (len(text) + 3) // 4)


def compute_content_hash(text: str) -> str:
    """Normalized SHA-256 hash for exact document deduplication."""
    normalized = "\n".join(line.rstrip() for line in text.strip().splitlines())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def extract_domain_metadata(doc: ParsedDocument, *, explicit_service: str | None = None) -> dict[str, Any]:
    """Infer service scope, document type, severity hints, and error codes."""
    lowered = f"{doc.title}\n{doc.raw_text}".lower()
    mentioned_services = [svc for svc in KNOWN_SERVICES if svc in lowered]
    service_scope = explicit_service or (mentioned_services[0] if mentioned_services else "platform")

    if "runbook" in lowered or "remediation" in lowered or "rollback" in lowered:
        doc_type = "runbook"
    elif doc.source_type == "log":
        doc_type = "incident_log"
    elif "postmortem" in lowered or "incident report" in lowered:
        doc_type = "postmortem"
    else:
        doc_type = "architecture_doc"

    error_codes = sorted({m.group(0).strip() for m in _ERROR_CODE_RE.finditer(doc.raw_text)})[:20]

    severity_hint = "medium"
    if any(k in lowered for k in ("sev1", "p0", "critical", "outage", "exhaustion", "cascading")):
        severity_hint = "critical"
    elif any(k in lowered for k in ("sev2", "p1", "high", "degraded", "timeout")):
        severity_hint = "high"

    return {
        "service_scope": service_scope,
        "mentioned_services": mentioned_services,
        "doc_type": doc_type,
        "severity_hint": severity_hint,
        "error_codes": error_codes,
        "source_type": doc.source_type,
        **doc.metadata,
    }


def chunk_document(
    doc: ParsedDocument,
    *,
    chunk_size_chars: int = 900,
    chunk_overlap_chars: int = 150,
    explicit_service: str | None = None,
) -> tuple[list[ChunkSpec], dict[str, Any]]:
    """Split a ParsedDocument into structure-preserving overlapping chunks."""
    if chunk_overlap_chars >= chunk_size_chars:
        raise ValueError("chunk_overlap_chars must be smaller than chunk_size_chars.")

    doc_meta = extract_domain_metadata(doc, explicit_service=explicit_service)
    chunks: list[ChunkSpec] = []
    idx = 0

    for section in doc.sections:
        header_prefix = f"[{doc.title} | {section.heading}]\n"
        body = section.content.strip()
        if not body:
            continue

        max_body = max(200, chunk_size_chars - len(header_prefix))
        if len(body) <= max_body:
            full_text = f"{header_prefix}{body}"
            chunks.append(
                ChunkSpec(
                    chunk_index=idx,
                    content=full_text,
                    section=section.heading,
                    page=section.page,
                    token_estimate=estimate_tokens(full_text),
                    metadata={
                        **doc_meta,
                        "section": section.heading,
                        "page": section.page,
                    },
                )
            )
            idx += 1
            continue

        # Paragraph-aware sliding window within large sections
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]
        current = ""
        for para in paragraphs:
            if len(para) > max_body:
                # Flush current buffer first, then hard-window the oversized paragraph
                if current:
                    full_text = f"{header_prefix}{current.strip()}"
                    chunks.append(
                        ChunkSpec(
                            chunk_index=idx,
                            content=full_text,
                            section=section.heading,
                            page=section.page,
                            token_estimate=estimate_tokens(full_text),
                            metadata={**doc_meta, "section": section.heading, "page": section.page},
                        )
                    )
                    idx += 1
                    current = ""

                step = max(100, max_body - chunk_overlap_chars)
                for pos in range(0, len(para), step):
                    slice_text = para[pos : pos + max_body].strip()
                    if not slice_text:
                        continue
                    full_text = f"{header_prefix}{slice_text}"
                    chunks.append(
                        ChunkSpec(
                            chunk_index=idx,
                            content=full_text,
                            section=section.heading,
                            page=section.page,
                            token_estimate=estimate_tokens(full_text),
                            metadata={**doc_meta, "section": section.heading, "page": section.page},
                        )
                    )
                    idx += 1
                continue

            candidate = f"{current}\n\n{para}".strip() if current else para
            if len(candidate) <= max_body:
                current = candidate
            else:
                full_text = f"{header_prefix}{current.strip()}"
                chunks.append(
                    ChunkSpec(
                        chunk_index=idx,
                        content=full_text,
                        section=section.heading,
                        page=section.page,
                        token_estimate=estimate_tokens(full_text),
                        metadata={**doc_meta, "section": section.heading, "page": section.page},
                    )
                )
                idx += 1
                overlap_tail = current[-chunk_overlap_chars:].strip()
                current = f"{overlap_tail}\n\n{para}".strip() if overlap_tail else para

        if current.strip():
            full_text = f"{header_prefix}{current.strip()}"
            chunks.append(
                ChunkSpec(
                    chunk_index=idx,
                    content=full_text,
                    section=section.heading,
                    page=section.page,
                    token_estimate=estimate_tokens(full_text),
                    metadata={**doc_meta, "section": section.heading, "page": section.page},
                )
            )
            idx += 1

    return chunks, doc_meta
