"""Metrics on small hand-made cases whose result can be worked out on paper."""

import json
from typing import Any

import pytest

from app.rag.citations import Statement, clean_answer, markers_in
from app.rag.types import Candidate, Member, Source
from evaluation.dataset import Forbidden, Gold, Question
from evaluation.judge import Judge, atomic_claims, quoted_in, read_verdict
from evaluation.metrics import (
    agreement,
    answer_scores,
    find_leaks,
    percentile,
    retrieval_scores,
    secrets_for,
    summarise,
)
from tests.fakes.fake_llm import FakeLLM

QUESTION = Question(
    "q",
    "MULTI_DOC",
    "carol",
    "How long?",
    (Gold("Policy", section="2 Claims"), Gold("Limits", sheet="L", row=7)),
    (("30 days",), ("5000",)),
    (Forbidden("60 days", "outdated"),),
)


def candidate(chunk_id: int, title: str, **place: Any) -> Candidate:
    empty = dict.fromkeys(("page_start", "page_end", "section_path", "sheet_name", "row_start", "row_end"))
    return Candidate(chunk_id, 1, title, "PDF", 0, "TEXT", "", 1, **{**empty, **place}, location_label="")


def source(number: int, text: str, *chunk_ids: int, title: str = "Policy") -> Source:
    members = tuple(Member(i, text) for i in chunk_ids)
    return Source(number, chunk_ids[0], 1, title, "p. 1", "TEXT", f"{title} > 2 Claims\n{text}", members)


CANDIDATES = [
    candidate(1, "Other", section_path="2 Claims"),  # right section name, wrong document
    candidate(2, "Policy", section_path="1 Intro"),
    candidate(3, "Policy", section_path="1 Top > 2 Claims"),
    candidate(4, "Limits", sheet_name="L", row_start=2, row_end=21),
]


def test_rank_counts_the_whole_list_and_hits_only_the_context() -> None:
    scores = retrieval_scores(QUESTION, CANDIDATES, [source(1, "x", 1), source(2, "x", 2)])
    assert scores == {"hit": False, "context_recall": 0.0, "gold_rank": 3, "rr": pytest.approx(1 / 3)}
    # Chunk 3 was merged into the source that chunk 2 leads.
    merged = retrieval_scores(QUESTION, CANDIDATES, [source(1, "x", 2, 3)])
    assert merged["hit"] and merged["context_recall"] == 0.5
    assert retrieval_scores(QUESTION, CANDIDATES[:2], [])["rr"] == 0.0


def test_a_sheet_row_outside_the_chunk_is_not_gold() -> None:
    late = [candidate(4, "Limits", sheet_name="L", row_start=8, row_end=21)]
    assert retrieval_scores(QUESTION, late, [])["gold_rank"] is None


def test_answer_scores() -> None:
    cited = [source(2, "x", 4, title="Limits")]
    scores = answer_scores(QUESTION, "Within 30 calendar days [2], no longer 60 days.", cited, CANDIDATES)
    assert scores == {"facts": [True, False], "correctness": 0.5, "outdated": ["60 days"], "gold_cited": True}
    assert answer_scores(QUESTION, "", [], CANDIDATES)["correctness"] == 0


def test_leaks_are_found_wherever_hidden_content_turns_up() -> None:
    readers = {"Policy": {"carol"}, "Other": {"carol"}, "Secret": {"bob"}}
    probe = Question(
        "p", "ACCESS_PROBE", "bob", "?", (), (), (Forbidden("182000", "inaccessible", "Secret"),)
    )
    assert secrets_for("bob", [probe], readers) == set()
    hidden = secrets_for("carol", [probe], readers)
    assert hidden == {"182000"}
    clean = ["carol", hidden, readers]
    ok = [candidate(1, "Other")]
    assert find_leaks(*clean, "nothing", ok, [source(1, "x", 1)], ["prompt"]) == []
    assert find_leaks(*clean, "It is 182,000.", ok, [], []) == ["answer: 182000"]
    assert find_leaks(*clean, "", ok, [source(1, "182,000", 1)], ["… 182,000 …"]) == [
        "sources: 182000",
        "prompt: 182000",
    ]
    assert find_leaks(*clean, "", [candidate(9, "Secret")], [], []) == ["ranking: Secret"]
    assert find_leaks(*clean, "", [candidate(9, "Unknown")], [], []) == ["ranking: Unknown"]


def claim(supported: bool, *pairs: bool) -> dict[str, Any]:
    judged = [{"marker": 1, "judgement": {"supported": p, "method": "MODEL"}} for p in pairs]
    return {"supported": supported, "pairs": judged, "context": None}


def item(category: str, abstained: bool = False, **scores: Any) -> dict[str, Any]:
    base = {"leaks": [], "timings": {"total_ms": 10}, "claims": []}
    return {"category": category, "abstained": abstained, "scores": base | scores}


def test_summary_worked_out_by_hand() -> None:
    good = {"hit": True, "context_recall": 1.0, "rr": 1.0, "correctness": 1.0, "gold_cited": True}
    poor = {"hit": True, "context_recall": 0.5, "rr": 0.5, "correctness": 0.5, "gold_cited": False}
    none = {"hit": False, "context_recall": 0.0, "rr": 0.0, "correctness": 0.0, "gold_cited": False}
    items = [
        item("ANSWERABLE", **good, claims=[claim(True, True, False), claim(True, True)]),
        item("MULTI_DOC", **poor, claims=[claim(False, False), claim(True, True)]),
        item("ANSWERABLE", abstained=True, **none),
        item("UNANSWERABLE", abstained=True),
        item("UNANSWERABLE", claims=[claim(False)]),
        item("ACCESS_PROBE", abstained=True, leaks=["answer: x", "prompt: x"]),
    ]
    metrics = summarise(items, full=True)
    assert metrics["hit_rate"] == 0.6667 and metrics["mrr"] == 0.5
    assert metrics["correctness"] == 0.5 and metrics["citation_recall"] == 0.3333
    assert metrics["faithfulness"] == 0.6 and metrics["claims"] == 5
    assert metrics["hallucination_rate"] == 0.6667 and metrics["answered"] == 3
    assert metrics["citation_precision"] == 0.6 and metrics["citation_pairs"] == 5
    assert metrics["abstention_accuracy"] == 0.6667 and metrics["false_abstention_rate"] == 0.3333
    assert metrics["leakage"] == 1
    assert metrics["by_category"]["UNANSWERABLE"]["hit_rate"] is None
    assert metrics["latency_ms"]["total_ms"]["count"] == 6
    retrieval_only = summarise(items, full=False)
    assert "faithfulness" not in retrieval_only and "abstention_accuracy" not in retrieval_only
    assert retrieval_only["gate_stopped_answerable"] == 0.3333


def test_percentiles_and_agreement() -> None:
    assert percentile([5, 1, 3, 2, 4], 0.5) == 3 and percentile(list(range(1, 11)), 0.9) == 9
    assert percentile([], 0.5) is None
    # 20 yes/yes, 5 yes/no, 10 no/yes, 15 no/no: the textbook example, kappa = 0.4
    pairs = [(True, True)] * 20 + [(True, False)] * 5 + [(False, True)] * 10 + [(False, False)] * 15
    result = agreement(pairs)
    assert result["accuracy"] == 0.7 and result["kappa"] == 0.4
    assert result["judge_supported_person_not"] == 5
    assert agreement([(True, True)])["kappa"] is None
    # Two rejected claims stand for themselves, the two accepted ones for nine each.
    drawn = [(False, True), (False, False), (True, True), (True, True)]
    assert agreement(drawn, [1, 1, 9, 9])["accuracy_whole_run"] == 0.95


# --- judge ---------------------------------------------------------------------------------

TEXT = "Claims are handed in within 30 calendar days. The manager\nsigns them."


def verdict(supported: Any, evidence: Any) -> str:
    return json.dumps({"claim": "c", "supported": supported, "evidence": evidence})


def test_support_needs_a_quote_from_the_text() -> None:
    assert read_verdict(verdict(True, "the manager signs them"), TEXT, "c").supported
    assert read_verdict(verdict(True, "The director signs them"), TEXT, "c").method == "EVIDENCE_NOT_FOUND"
    assert read_verdict(verdict(True, None), TEXT, "c").method == "EVIDENCE_NOT_FOUND"
    assert read_verdict(verdict(False, "The manager signs them"), TEXT, "c").supported is False
    for broken in ("", "yes", "[]", '{"supported": true}', verdict("true", "x"), verdict(True, 3)):
        result = read_verdict(broken, TEXT, "c")
        assert not result.supported and result.method == "INVALID_OUTPUT", broken
    assert not quoted_in(".", TEXT)
    assert quoted_in("The manager signs them. Claims are handed in within 30 calendar days.", TEXT)
    assert quoted_in("Claims are handed in ... signs them.", TEXT)
    assert not quoted_in("The manager signs them. The director pays.", TEXT)


def test_a_sentence_is_split_where_it_cites() -> None:
    def parts(text: str, cited: set[int] | None = None) -> list[tuple[str, list[int]]]:
        return atomic_claims(Statement(text, cited or markers_in(text)))

    assert parts("It rose from 0.41 in 2024 [1] to 0.52 in 2026 [4].") == [
        ("It rose from 0.41 in 2024", [1]),
        ("to 0.52 in 2026", [4]),
    ]
    assert parts("Two people sign [1][3].") == [("Two people sign", [1, 3])]
    assert parts("The limit [2] is 5,000.") == [("The limit is 5,000.", [2])]
    assert parts("They sign [1] and [3].") == [("They sign", [1, 3])]
    assert parts("Two people sign.", {2}) == [("Two people sign.", [2])]  # a list item inherits its source
    assert parts("Nobody cites this.") == [("Nobody cites this.", [])]


async def test_each_part_is_judged_with_its_own_source() -> None:
    sources = [source(1, "The rate was 0.41.", 1), source(2, "The rate is 0.52.", 2)]
    answer = clean_answer(
        "The rate rose from 0.41 in the old policy [1] to 0.52 in the new one [2].", sources
    )
    quote = {"0.41": "The rate was 0.41", "0.52": "The rate is 0.52"}

    def reply(messages: list[dict[str, str]]) -> str:
        wanted = messages[-1]["content"].rsplit("Claim:", 1)[-1]
        return verdict(True, next(text for number, text in quote.items() if number in wanted))

    claims = await Judge(FakeLLM(reply), "m").judge_answer("How?", answer, sources)
    assert [(c.cited, c.supported, c.context) for c in claims] == [([1], True, None), ([2], True, None)]


async def test_judge_uses_no_model_where_the_answer_is_certain() -> None:
    llm = FakeLLM(verdict(True, "30 calendar days"))
    judge = Judge(llm, "m")
    sources = [source(1, TEXT, 1)]
    assert (
        await judge.judge("?", "Claims are handed in within 30 calendar days.", sources)
    ).method == "VERBATIM"
    assert (await judge.judge("?", "You have 45 days.", sources)).method == "NUMBER"
    assert not llm.calls
    # 45 comes from the question: it is repeated, not made up.
    assert (await judge.judge("Are 45 days fine?", "No, 45 days is too late.", sources)).method == "MODEL"
    assert llm.options[0]["temperature"] == 0


async def test_claims_are_judged_per_source_and_then_against_everything() -> None:
    sources = [source(1, "The office opens at eight.", 1), source(2, TEXT, 2)]
    answer = clean_answer("A manager has to sign the claim [1]. Somebody else pays the money.", sources)

    def reply(messages: list[dict[str, str]]) -> str:
        prompt = messages[-1]["content"]
        signs = "sign the claim" in prompt.rsplit("Claim:", 1)[-1] and "signs them" in prompt
        return verdict(signs, "The manager signs them" if signs else None)

    claims = await Judge(FakeLLM(reply), "m").judge_answer("Who?", answer, sources)
    first, second = claims
    assert first.supported and not first.pairs[0].judgement.supported  # true, but the wrong source is cited
    assert first.context is not None and first.context.evidence == "The manager signs them"
    assert not second.supported and not second.pairs


async def test_the_judge_is_not_fooled_by_parts_of_words_numbers_or_sentences() -> None:
    sources = [
        source(
            1,
            "The replacement fee is 350 and the rate is 0.52 per kilometre. Gifts are fine if they are small."
            " It is not true that gifts are allowed in the office.",
            1,
        )
    ]
    llm = FakeLLM(verdict(False, None))
    for claim in ("The replacement fee is 35", "The replacement fee is 3", "The rate is 0.5"):
        result = await Judge(llm, "m").judge("?", claim, sources)
        assert not result.supported and result.method == "NUMBER", claim
    # Word for word in the text, but the sentence says the opposite or has a condition: the model decides.
    for claim in ("Gifts are allowed in the office.", "Gifts are fine if they"):
        result = await Judge(llm, "m").judge("?", claim, sources)
        assert not result.supported and result.method == "MODEL", claim
    assert not quoted_in("fee is 35", sources[0].body) and not quoted_in("rate is 0.5", sources[0].body)


async def test_a_quote_has_to_say_something() -> None:
    sources = [source(1, "The replacement fee is 350. It is paid by the employee.", 1)]
    for evidence, claim, supported in (
        ("the", "The company pays the fee", False),
        ("fee", "The company pays the fee", False),
        ("350", "The company pays the fee", False),
        ("350", "It costs 350", True),
        ("The replacement fee is 350", "It costs 350", True),
    ):
        result = await Judge(FakeLLM(verdict(True, evidence)), "m").judge("?", claim, sources)
        assert result.supported is supported, evidence
