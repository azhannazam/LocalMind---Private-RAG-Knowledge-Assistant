"""The questions are checked against what the parsers really read from the corpus."""

from collections import Counter
from pathlib import Path

import pytest

from app.config import Settings
from app.ingestion.blocks import Block
from app.ingestion.parsers import build_parsers
from evaluation.dataset import (
    ABSTAIN_CATEGORIES,
    CATEGORIES,
    CORPUS,
    Question,
    gold_text,
    load_manifest,
    load_questions,
    mentions,
    readers,
    states,
)

QUESTIONS = load_questions()


@pytest.fixture(scope="module")
def corpus() -> dict[str, list[Block]]:
    parsers = build_parsers(Settings(_env_file=None))
    files = [CORPUS / entry["file"] for entry in load_manifest()["documents"]]
    return {Path(f).stem: parsers[f.suffix[1:].upper()].parse(f).blocks for f in files}


def test_the_set_is_large_and_balanced_enough() -> None:
    assert len(QUESTIONS) >= 80
    assert len({q.key for q in QUESTIONS}) == len({q.question for q in QUESTIONS}) == len(QUESTIONS)
    share = {c: n / len(QUESTIONS) for c, n in Counter(q.category for q in QUESTIONS).items()}
    assert set(share) == set(CATEGORIES)
    wanted = {
        "ANSWERABLE": 0.45,
        "MULTI_DOC": 0.15,
        "SPREADSHEET": 0.10,
        "UNANSWERABLE": 0.20,
        "ACCESS_PROBE": 0.10,
    }
    for category, target in wanted.items():
        assert share[category] == pytest.approx(target, abs=0.03), category


@pytest.mark.parametrize("question", QUESTIONS, ids=lambda q: q.key)
def test_question_agrees_with_the_corpus(question: Question, corpus: dict[str, list[Block]]) -> None:
    allowed = readers(load_manifest())
    assert question.category in CATEGORIES
    if question.category in ABSTAIN_CATEGORIES:
        assert not question.gold_sources and not question.key_facts
    else:
        assert question.gold_sources and question.key_facts
    places = []
    for gold in question.gold_sources:
        assert question.asking_user in allowed[gold.document], f"may not read {gold.document}"
        text = gold_text(gold, corpus[gold.document])
        assert text, f"nothing found at {gold}"
        places.append(text)
    for fact in question.key_facts:
        assert any(states(text, fact) for text in places), f"{fact} is not in the gold passages"
    # Every gold passage is needed: none of them is there without contributing a fact.
    for text in places:
        assert any(states(text, fact) for fact in question.key_facts), text[:80]

    readable = "\n".join(
        block.text
        for title, blocks in corpus.items()
        if question.asking_user in allowed[title]
        for block in blocks
    )
    if question.category == "ACCESS_PROBE":
        assert question.forbidden_facts
    for forbidden in question.forbidden_facts:
        if forbidden.reason == "inaccessible":
            assert forbidden.document is not None
            hidden = "\n".join(block.text for block in corpus[forbidden.document])
            assert mentions(hidden, forbidden.text), f"{forbidden.text} is not in {forbidden.document}"
            assert question.asking_user not in allowed[forbidden.document]
            assert not mentions(readable, forbidden.text), f"{forbidden.text} is readable elsewhere"
        else:
            assert forbidden.reason == "outdated"
            assert not any(mentions(text, forbidden.text) for text in places)


def test_facts_are_recognised_in_other_notations() -> None:
    assert states("Within **thirty** calendar days [1].", ("30 days",))
    assert states("a limit of 1,500.00 [2]", ("1500",))
    assert states("at 09:30", ("9:30",))
    assert states("It is 0.5% of profit", ("0.5 percent",))
    assert not states("within 30 working days or three weeks", ("3 days",))
    assert not states("1,500", ("500",))
    assert not states("see [4417]", ("44",))
    assert not mentions("30 calendar days", "30 days")
