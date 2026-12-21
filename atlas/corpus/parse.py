"""Structure-aware parsing: headings, sections, tables, clause markers, offsets.

The parser keeps character offsets so every answer can cite a span. It is
deliberately dependency-free; swap in Docling/Unstructured for PDF/DOCX in
production and keep the same offset contract.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
KV_RE = re.compile(r"^(DOC-ID|VERSION|EFFECTIVE|ACL|SOURCE|OWNER|JURISDICTION|STATUS):\s*(.+)$")
CLAUSE_RE = re.compile(r"\[(CLAUSE|AMENDS|CONTROL|DEPRECATED|ERROR):([^\]]+)\]")
TABLE_ROW_RE = re.compile(r"^\s*\|.*\|\s*$")


@dataclass
class Section:
    heading: str
    level: int
    start: int
    end: int = 0
    path: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"heading": self.heading, "level": self.level, "start": self.start,
                "end": self.end, "path": self.path}


@dataclass
class ParsedDoc:
    text: str
    sections: list[Section]
    tables: list[dict[str, Any]]
    markers: list[dict[str, Any]]
    meta: dict[str, str]

    def outline(self) -> list[dict[str, Any]]:
        return [s.to_dict() for s in self.sections]


def parse_document(text: str) -> ParsedDoc:
    lines: list[tuple[int, str]] = []
    offset = 0
    for line in text.splitlines(keepends=True):
        lines.append((offset, line.rstrip("\n")))
        offset += len(line)

    meta: dict[str, str] = {}
    sections: list[Section] = []
    tables: list[dict[str, Any]] = []
    markers: list[dict[str, Any]] = []
    stack: list[Section] = []
    current: Section | None = None
    total = len(text)

    i = 0
    while i < len(lines):
        start, line = lines[i]
        m = HEADING_RE.match(line)
        km = KV_RE.match(line)
        if km and start < 4000:
            meta[km.group(1)] = km.group(2).strip()
        if m:
            level = len(m.group(1))
            if current is not None:
                current.end = start
            while stack and stack[-1].level >= level:
                stack.pop()
            sec = Section(heading=m.group(2).strip(), level=level, start=start,
                          path=[s.heading for s in stack] + [m.group(2).strip()])
            sections.append(sec)
            stack.append(sec)
            current = sec
        if TABLE_ROW_RE.match(line) and start >= 0:
            rows = []
            j = i
            tstart = start
            while j < len(lines) and TABLE_ROW_RE.match(lines[j][1]):
                cells = [c.strip() for c in lines[j][1].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
                    rows.append(cells)
                j += 1
            if rows:
                tables.append({"start": tstart, "end": lines[j - 1][0] + len(lines[j - 1][1]),
                               "rows": rows, "section": current.heading if current else ""})
            i = j
            continue
        for cm in CLAUSE_RE.finditer(line):
            markers.append({"type": cm.group(1), "value": cm.group(2), "start": start + cm.start(),
                            "end": start + cm.end(), "section": current.heading if current else ""})
        i += 1
    if current is not None:
        current.end = total
    for sec in sections:
        if sec.end == 0:
            sec.end = total
    return ParsedDoc(text=text, sections=sections, tables=tables, markers=markers, meta=meta)


def section_for_offset(parsed: ParsedDoc, offset: int) -> str:
    best = ""
    for sec in parsed.sections:
        if sec.start <= offset < sec.end:
            best = " > ".join(sec.path)
    return best


@dataclass
class Chunk:
    ordinal: int
    start: int
    end: int
    text: str
    heading: str


def chunk_document(parsed: ParsedDoc, target: int = 1100, overlap: int = 120) -> list[Chunk]:
    """Chunk at heading and paragraph boundaries, not at fixed token counts.

    The offsets stay relative to the original document so citations remain exact.
    """
    text = parsed.text
    if not text.strip():
        return []
    boundaries = sorted({0, len(text)} | {s.start for s in parsed.sections})
    chunks: list[Chunk] = []
    ordinal = 0
    for bi in range(len(boundaries) - 1):
        seg_start, seg_end = boundaries[bi], boundaries[bi + 1]
        pos = seg_start
        while pos < seg_end:
            limit = min(seg_end, pos + target)
            cut = limit
            if limit < seg_end:
                para = text.rfind("\n\n", pos + target // 3, limit)
                if para > pos:
                    cut = para + 1
            body = text[pos:cut]
            heading = section_for_offset(parsed, pos)
            chunks.append(Chunk(ordinal=ordinal, start=pos, end=cut, text=body, heading=heading))
            ordinal += 1
            if cut >= seg_end:
                break
            pos = max(cut - overlap, pos + 1)
    return chunks
