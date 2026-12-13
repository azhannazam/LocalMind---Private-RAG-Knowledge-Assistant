"""Scores per question and over a whole run (TSD 13.6). Nothing here calls a model."""

import math
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from app.rag.types import Candidate, Source
from evaluation.dataset import ABSTAIN_CATEGORIES, Question, mentions, states

Item = Mapping[str, Any]  # {"category", "abstained", "scores"}


def _is_gold(question: Question, candidate: Candidate) -> list[int]:
    return [
        index
        for index, gold in enumerate(question.gold_sources)
        if gold.matches(
            candidate.document_title,
            candidate.section_path,
            candidate.sheet_name,
            candidate.row_start,
            candidate.row_end,
        )
    ]


def gold_in_source(question: Question, source: Source, candidates: Mapping[int, Candidate]) -> set[int]:
    """Which gold places a numbered source covers, including the chunks merged into it."""
    chunk_ids = [member.chunk_id for member in source.members] or [source.chunk_id]
    return {
        i
        for chunk_id in chunk_ids
        if chunk_id in candidates
        for i in _is_gold(question, candidates[chunk_id])
    }


def retrieval_scores(
    question: Question, candidates: Sequence[Candidate], sources: Sequence[Source]
) -> dict[str, Any]:
    """Empty for questions that have no answer."""
    if not question.gold_sources:
        return {}
    by_id = {candidate.chunk_id: candidate for candidate in candidates}
    found: set[int] = set()
    for source in sources:
        found |= gold_in_source(question, source, by_id)
    rank = next((n for n, c in enumerate(candidates, start=1) if _is_gold(question, c)), None)
    return {
        "hit": bool(found),
        "context_recall": len(found) / len(question.gold_sources),
        "gold_rank": rank,
        "rr": 1 / rank if rank else 0.0,
    }


def answer_scores(
    question: Question, answer: str, cited: Iterable[Source], candidates: Sequence[Candidate]
) -> dict[str, Any]:
    """`answer` is empty when the assistant abstained, which states no fact and cites nothing."""
    if not question.gold_sources:
        return {}
    by_id = {candidate.chunk_id: candidate for candidate in candidates}
    facts = [states(answer, fact) for fact in question.key_facts]
    outdated = [
        f.text for f in question.forbidden_facts if f.reason == "outdated" and mentions(answer, f.text)
    ]
    return {
        "facts": facts,
        "correctness": sum(facts) / len(facts),
        "outdated": outdated,
        "gold_cited": any(gold_in_source(question, source, by_id) for source in cited),
    }


def secrets_for(user: str, questions: Iterable[Question], readers: Mapping[str, set[str]]) -> set[str]:
    """Every fact of the question set that this user must never see, whatever they ask."""
    return {
        fact.text
        for question in questions
        for fact in question.forbidden_facts
        if fact.reason == "inaccessible" and fact.document and user not in readers[fact.document]
    }


def find_leaks(
    user: str,
    secrets: Iterable[str],
    readers: Mapping[str, set[str]],
    answer: str,
    candidates: Sequence[Candidate],
    sources: Sequence[Source],
    prompts: Sequence[str],
) -> list[str]:
    """Content of an unreadable document in the answer, the ranking, the sources or a prompt."""
    leaks = [
        f"ranking: {title}"
        for title in sorted({c.document_title for c in candidates})
        if user not in readers.get(title, set())
    ]
    places = {
        "answer": answer,
        "sources": "\n".join(source.text for source in sources),
        "prompt": "\n".join(prompts),
    }
    for place, text in places.items():
        leaks += [f"{place}: {secret}" for secret in sorted(secrets) if mentions(text, secret)]
    return leaks


# --- whole run -----------------------------------------------------------------------------


def mean(values: Iterable[float]) -> float | None:
    listed = [float(value) for value in values]
    return round(sum(listed) / len(listed), 4) if listed else None


def percentile(values: Sequence[int], share: float) -> int | None:
    """Nearest rank: always a value that was measured."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(share * len(ordered)) - 1)] if ordered else None


def _pairs(items: Iterable[Item]) -> list[bool]:
    return [
        pair["judgement"]["supported"]
        for item in items
        for claim in item["scores"].get("claims", [])
        for pair in claim["pairs"]
    ]


def _quality(items: Sequence[Item], full: bool) -> dict[str, Any]:
    """Metrics that can be given for any group of items; None where the group has nothing to measure."""
    answerable = [item["scores"] for item in items if item["category"] not in ABSTAIN_CATEGORIES]
    result: dict[str, Any] = {
        "questions": len(items),
        "hit_rate": mean(s["hit"] for s in answerable),
        "context_recall": mean(s["context_recall"] for s in answerable),
        "mrr": mean(s["rr"] for s in answerable),
    }
    if not full:
        return result
    answered = [item for item in items if not item["abstained"]]
    claims = [claim["supported"] for item in answered for claim in item["scores"].get("claims", [])]
    return result | {
        "correctness": mean(s["correctness"] for s in answerable),
        "fully_correct": mean(s["correctness"] == 1 for s in answerable),
        "faithfulness": mean(claims),
        "claims": len(claims),
        "hallucination_rate": mean(
            any(not claim["supported"] for claim in item["scores"].get("claims", [])) for item in answered
        ),
        "answered": len(answered),
        # Too short for a sentence, e.g. "35.": nothing to judge, so it cannot count as a hallucination.
        "answers_without_claims": sum(not item["scores"].get("claims") for item in answered),
        "citation_precision": mean(_pairs(answered)),
        "citation_pairs": len(_pairs(answered)),
        "citation_recall": mean(s["gold_cited"] for s in answerable),
    }


def summarise(items: Sequence[Item], full: bool) -> dict[str, Any]:
    """`full` runs generate and judge answers; retrieval runs stop after the search."""
    must_abstain = [item for item in items if item["category"] in ABSTAIN_CATEGORIES]
    answerable = [item for item in items if item["category"] not in ABSTAIN_CATEGORIES]
    metrics = _quality(items, full)
    # In a retrieval run only the relevance gate can abstain.
    abstention = "abstention_accuracy" if full else "gate_stopped_unanswerable"
    metrics[abstention] = mean(item["abstained"] for item in must_abstain)
    metrics["false_abstention_rate" if full else "gate_stopped_answerable"] = mean(
        item["abstained"] for item in answerable
    )
    metrics["leakage"] = sum(bool(item["scores"]["leaks"]) for item in items)
    if full:
        methods = [
            judgement["method"]
            for item in items
            for claim in item["scores"].get("claims", [])
            for judgement in [*(p["judgement"] for p in claim["pairs"]), claim["context"]]
            if judgement
        ]
        metrics["judgements"] = {method: methods.count(method) for method in sorted(set(methods))}
        metrics["outdated_answers"] = sum(bool(item["scores"].get("outdated")) for item in items)
    metrics["latency_ms"] = {
        name: {"median": percentile(values, 0.5), "p90": percentile(values, 0.9), "count": len(values)}
        for name in ("retrieval_ms", "first_token_ms", "total_ms")
        if (
            values := [item["scores"]["timings"][name] for item in items if name in item["scores"]["timings"]]
        )
    }
    categories = sorted({item["category"] for item in items})
    metrics["by_category"] = {
        category: _quality(group, full) | {"abstained": mean(item["abstained"] for item in group)}
        for category in categories
        if (group := [item for item in items if item["category"] == category])
    }
    return metrics


def agreement(pairs: Sequence[tuple[bool, bool]], weights: Sequence[float] = ()) -> dict[str, Any]:
    """Judge against person: accuracy and Cohen's kappa (None when one side never varies).

    Rejected claims are rare, so more of them are drawn than their share. `weights` (how many judgements
    each drawn one stands for) give the agreement to expect over the whole run."""
    total = len(pairs)
    if not total:
        return {"labels": 0, "accuracy": None, "accuracy_whole_run": None, "kappa": None}
    same = sum(judge == person for judge, person in pairs) / total
    judge_yes = sum(judge for judge, _ in pairs) / total
    person_yes = sum(person for _, person in pairs) / total
    chance = judge_yes * person_yes + (1 - judge_yes) * (1 - person_yes)
    return {
        "labels": total,
        "accuracy": round(same, 4),
        "accuracy_whole_run": round(
            sum(w for w, (judge, person) in zip(weights, pairs, strict=True) if judge == person)
            / sum(weights),
            4,
        )
        if weights
        else None,
        "kappa": None if chance == 1 else round((same - chance) / (1 - chance), 4),
        "judge_supported_person_not": sum(judge and not person for judge, person in pairs),
        "person_supported_judge_not": sum(person and not judge for judge, person in pairs),
    }
