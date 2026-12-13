from evaluation import label_claims
from evaluation.label_claims import draw, judgements, label


def run(supported: int, rejected: int) -> dict:
    def claim(number: int, verdict: bool, method: str = "MODEL") -> dict:
        pair = {"marker": 1, "judgement": {"supported": verdict, "method": method}}
        return {"text": f"claim {number}", "pairs": [pair], "context": None}

    claims = [claim(i, True) for i in range(supported)]
    claims += [claim(100 + i, False) for i in range(rejected)] + [claim(999, True, "VERBATIM")]
    source = {"number": 1, "document": "Policy", "location": "p. 1", "text": "Text."}
    item = {
        "question_key": "a",
        "question": "?",
        "retrieved": {"sources": [source]},
        "scores": {"claims": claims},
    }
    return {"retrieval_config": {"name": "Run"}, "judge_model": "judge", "items": [item]}


def test_draw_is_balanced_repeatable_and_unlabelled():
    assert len(judgements(run(30, 30))) == 60
    chosen = draw(run(30, 30), 40, 13)
    assert chosen == draw(run(30, 30), 40, 13)
    assert sum(entry["judge"] for entry in chosen) == 20
    assert all(entry["person"] is None for entry in chosen)
    assert {(entry["run"], entry["judge_model"]) for entry in chosen} == {("Run", "judge")}
    weights = {entry["judge"]: entry["weight"] for entry in draw(run(60, 30), 40, 13)}
    assert weights == {True: 3.0, False: 1.5}
    assert sum(entry["judge"] for entry in draw(run(60, 4), 40, 13)) == 36
    assert sum(entry["judge"] for entry in draw(run(5, 60), 40, 13)) == 5


def test_labelling_hides_the_verdict_and_can_be_resumed(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(label_claims, "LABELS", tmp_path / "labels.jsonl")
    label_claims.write(draw(run(2, 2), 4, 1))
    answers = iter(["y", "maybe", "n", "q"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    label("Sam", review=False)
    assert [entry["person"] for entry in label_claims.read()] == [True, False, None, None]
    shown = capsys.readouterr().out
    assert "claim" in shown and "judge" not in shown.lower() and "MODEL" not in shown
    answers = iter(["n", "n"])
    label("Sam", review=False)
    assert all(entry["labelled_by"] == "Sam" for entry in label_claims.read())
    answers = iter(["y"] * 4)
    label("Kim", review=True)
    assert all(entry["person"] for entry in label_claims.read())
