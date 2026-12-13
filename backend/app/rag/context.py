"""Chooses and numbers the chunks that go into the prompt (TSD 9.5.2)."""

import re
from dataclasses import replace
from itertools import groupby

from app.ingestion.locations import location_label
from app.ingestion.tokens import estimate_tokens
from app.rag.injection import withhold_instructions
from app.rag.types import Candidate, Member, Source

MAX_PER_DOCUMENT = 3
_ROWS = re.compile(r"\(rows \d+–\d+\)$")


def assemble_context(ranked: list[Candidate], top_k: int, token_budget: int) -> list[Source]:
    """Take chunks in rank order until `top_k` or the budget is reached; merge neighbours.

    Sets `source_number` on every chunk used."""
    documents = {c.document_id for c in ranked}
    cap = MAX_PER_DOCUMENT if len(documents) >= top_k else top_k
    chosen: list[Candidate] = []
    used = 0
    for candidate in ranked:
        if len(chosen) == top_k:
            break
        if sum(c.document_id == candidate.document_id for c in chosen) >= cap:
            continue
        if chosen and used + candidate.token_count > token_budget:
            break  # whole sources only: never cut one to make it fit
        chosen.append(candidate)
        used += candidate.token_count

    rank = {c.chunk_id: position for position, c in enumerate(chosen)}
    runs = sorted(_runs(chosen), key=lambda run: min(rank[c.chunk_id] for c in run))
    sources = []
    for number, run in enumerate(runs, start=1):
        best = min(run, key=lambda c: rank[c.chunk_id])
        for member in run:
            member.source_number = number
        merged = _merge(run)
        sources.append(
            Source(
                number=number,
                chunk_id=best.chunk_id,
                document_id=best.document_id,
                document_title=best.document_title,
                location_label=merged.location_label,
                content_type=best.content_type,
                text=withhold_instructions(merged.text),
                members=tuple(
                    Member(c.chunk_id, withhold_instructions(c.text.split("\n", 1)[-1])) for c in run
                ),
            )
        )
    return sources


def _runs(chosen: list[Candidate]) -> list[list[Candidate]]:
    """Groups of consecutive chunks that continue each other."""
    ordered = sorted(chosen, key=lambda c: (c.document_id, c.chunk_index))
    runs: list[list[Candidate]] = []
    for _, group in groupby(ordered, key=lambda c: c.document_id):
        for candidate in group:
            if runs and _continues(runs[-1][-1], candidate):
                runs[-1].append(candidate)
            else:
                runs.append([candidate])
    return runs


def _continues(a: Candidate, b: Candidate) -> bool:
    if a.document_id != b.document_id or b.chunk_index != a.chunk_index + 1:
        return False
    if a.content_type != b.content_type or a.section_path != b.section_path or a.sheet_name != b.sheet_name:
        return False
    if a.content_type == "TEXT":
        return True
    # Tables and sheets repeat their header line; a different one means a different table.
    return a.content_type != "SHEET_SUMMARY" and _line(a.text, 1) == _line(b.text, 1)


def _line(text: str, index: int) -> str:
    lines = text.split("\n")
    return lines[index] if index < len(lines) else ""


def _merge(run: list[Candidate]) -> Candidate:
    first, last = run[0], run[-1]
    text = first.text
    for part in run[1:]:
        if first.content_type == "TEXT":
            text += "\n" + _without_overlap(text, part.text.split("\n", 1)[-1])
        else:
            text += "\n" + "\n".join(part.text.split("\n")[2:])
    if len(run) > 1 and first.content_type == "SHEET_ROWS":
        head, rest = text.split("\n", 1)
        text = _ROWS.sub(f"(rows {first.row_start}–{last.row_end})", head) + "\n" + rest
    merged = replace(first, text=text, page_end=last.page_end, row_end=last.row_end)
    merged.token_count = estimate_tokens(text)
    merged.location_label = location_label(merged)
    return merged


def _without_overlap(before: str, after: str) -> str:
    """Drop the words of `after` that repeat the end of `before`."""
    matches = list(re.finditer(r"\S+", after))
    head = [m.group() for m in matches]
    tail = before.split()
    for size in range(min(len(head), len(tail), 150), 0, -1):
        if tail[-size:] == head[:size]:
            return after[matches[size].start() :] if size < len(matches) else ""
    return after
