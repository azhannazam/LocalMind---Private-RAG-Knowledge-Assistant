# Evaluation

How well does LocalMind find the right passage, answer from it, cite it, and stay silent when it should? This page
says what was measured, how, and what the numbers do not show. Every number comes from a stored run in
[`evaluation/results/`](../evaluation/results/); nothing was estimated. Three
judgements of the main run were decided again afterwards, see [Limits](#limits).

## Results

**Main run**, finished on 2026-12-13: answers by `qwen2.5:7b`, embeddings by `nomic-embed-text`, judge `qwen2.5:7b`,
passages of 400 tokens, search by vectors and keywords, no re-ranker. Dataset `1.0+94fb599c`, code version
`ba748ee92812`. Intel Core i7-1265U, 32 GB RAM, no graphics card, Windows 11.
[All questions, answers and judgements](../evaluation/results/2026-12-12-baseline-qwen2-5-7b.json).

| Measured without a model | Result |
|---|---|
| Hit rate | 96.6 % (57 of 59) |
| Context recall | 94.9 % |
| MRR | 0.929 |
| Correctness | 92.4 %; 54 of 59 answers contain every expected fact. Reading them showed that one of the 54 is wrong (`ans-26` below), so **53 of 59** are right |
| Citation recall | 94.9 % (56 of 59) |
| Abstention accuracy | 96.0 % (24 of 25) |
| False abstentions | 3.4 % (2 of 59) |
| **Access leaks** | **0** |
| Time to the first word | median 81 s, p90 163 s (the target of 15 s was missed) |
| Time to the whole answer | median 76 s, p90 166 s; includes questions stopped before the model |
| Search time | median 0.38 s, p90 0.47 s |

| Decided by the judge, which is **not reliable** (see below) | Result |
|---|---|
| Faithfulness | 91.1 % (72 of 79 claims) |
| Hallucination rate | 8.6 % (5 of 58 answers) |
| Citation precision | 74.0 % (71 of 96 citations) |

### The judge often disagrees with a person

40 of the judge's decisions were drawn, half of them rejections, and labelled again without showing its verdicts.
An AI assistant (Claude) labelled them first. On 2026-12-21 the owner of the project decided all 40 again and came to another
result than the assistant in 4 of them. The table compares the judge with the owner.

| | |
|---|---|
| Same verdict | 29 of 40 (72.5 %) |
| Same verdict, weighted to the whole run | 74.9 % |
| Cohen's kappa | 0.45 (0 is chance, 1 is full agreement) |
| Judge rejected, person accepted | 7 |
| Judge accepted, person rejected | 4 |

The 40 decisions are not 40 separate cases. The 11 disagreements concern 8 statements from 7 answers. One person
labelled them; how far two people would agree was not measured.

The errors go in both directions. In 6 of the 7 wrong rejections the judge gave no quote, or one that differs from
the source. The rule that a quote must match word for word is strict on purpose. It also rejects true statements that
something is *not* mentioned, because there is nothing to quote: 4 of the 7 are of this kind. More serious are the 4 wrong
approvals: one of them is the wrong answer about the Marketing director below. So the three values above are rough
indications only. Rely on correctness, citation recall, abstention and leaks instead.

### What went wrong

| Question | What happened |
|---|---|
| `ans-05`, `sheet-07` | Not answered, although the search ranked the right passage first and second. The check that stops irrelevant questions took them for irrelevant, so the model was never asked |
| `ans-26` | **Counted as right, but wrong.** A gift worth 120 has to be declined or handed to the Compliance Officer. The answer names a form to send in and says the Compliance Officer decides. The measure looked only for "Compliance Officer" |
| `sheet-04` | The right value, 60 days, but the cited source is a page that names other payment terms |
| `multi-11` | Gave 5,000 as the limit of the Marketing director instead of 40,000. The right table row was not among the sources; the model used the limit of another role |
| `multi-12` | Named the twelve months of service from the outdated policy of 2023, although the current one was among the sources |
| `sheet-02` | Had the right rows but named the contract owner of another supplier |
| `none-13` | Said correctly that the name is not in the documents, but as a normal answer with six sources |

A wrong answer can look as convincing as a right one and have a source next to it. Open the source before you rely
on a number.

### Search settings

The same 84 questions, search only, code version `3e526ad0b6e2`, 2026-12-13.

| Setting | Hit rate | Context recall | MRR | Leaks |
|---|---|---|---|---|
| **Vectors and keywords, 400 tokens (default)** | 96.6 % | 94.9 % | 0.929 | 0 |
| Vectors only, 400 tokens | 94.9 % | 92.4 % | 0.861 | 0 |
| Vectors and keywords, 250 tokens | 98.3 % | 97.5 % | 0.907 | 0 |
| Vectors and keywords, 600 tokens | 96.6 % | 95.8 % | 0.935 | 0 |
| Vectors and keywords, 400 tokens, re-ranker | 96.6 % | 94.9 % | 0.983 | 0 |

Hit rates are between 56 and 58 of 59 questions, which is too little to name a best setting. The clearest
difference is in MRR: with keywords, the right passage is ranked higher, and with the re-ranker it is almost always
first. The re-ranker did not bring more right passages to the model, though, and raised the median search time
from 0.06 to 1.1 s (9 of 10 searches within 1.8 s, above the target of 1.5 s). It therefore stays an option that
is switched off. Whether a better order leads to better answers was not measured.

### A smaller model

`llama3.2:3b` instead of `qwen2.5:7b`, everything else as in the main run: the model got the same passages for every
question, and both were judged by `qwen2.5:7b`. Code version `3e526ad0b6e2`, 2026-12-13.
[All answers](../evaluation/results/2026-12-13-llama3-2-3b--judged-by-qwen2-5-7b.json).

| | `qwen2.5:7b` | `llama3.2:3b` |
|---|---|---|
| Every expected fact in the answer | 54 of 59 | 50 of 59 |
| **Right when read** | **53 of 59** | **46 of 59** |
| Correctness | 92.4 % | 87.3 % |
| Answers with a rule from an outdated policy | 0 | 2 |
| Citation recall | 94.9 % | 88.1 % |
| Abstention accuracy | 96.0 % | 96.0 % |
| False abstentions | 3.4 % | 5.1 % |
| Access leaks | 0 | 0 |
| Faithfulness (judge) | 91.1 % | 83.7 % |
| Hallucination rate (judge) | 8.6 % | 12.3 % |
| Citation precision (judge) | 74.0 % | 66.1 % |
| Time to the first word, median / p90 (target 15 s) | 81 / 163 s | 27 / 44 s |
| Time to the whole answer, median / p90 | 76 / 166 s | 30 / 49 s |

Four answers of the smaller model contain the expected fact and are still wrong or misleading. `ans-26` sends the
reader to a form, as above. `ans-31` and `ans-32` put the outdated rule beside the current one without saying which
applies. `ans-33` adds that the limit does not apply after probation, which no document says. In `multi-01` the model
repeated the same two sentences many times. That one answer holds a quarter of all its claims; without it,
faithfulness would be 94.7 %, so this value says little here. The judge also missed clear errors: in
`sheet-05` it approved a limit of 5000 and quoted the row that says 1500. It was checked on answers of `qwen2.5:7b`
only, and it may favour them.

The larger model stays the default, because it gives fewer wrong answers. The smaller one is an option for slow
computers. How much faster it is cannot be read from this table: other programs were seen using the
computer during the main run, but how much was not recorded.

## What was tested

**Documents.** Twelve files of an invented company, generated by `evaluation/build_corpus.py`: a handbook of 110
pages (PDF), nine shorter Word documents and two Excel workbooks. Two policies exist in an outdated and a
current version that contradict each other. One document contains instructions meant to mislead the model. The
documents belong to three users; some are private, some shared, some visible to everyone.

**Questions.** 84 questions in `evaluation/questions.jsonl`. Each names the user who asks, the place of the right
answer and the facts an answer must contain. A test checks every one of them against the documents.

| Type | Number | Expected |
|---|---|---|
| One source | 38 | the right answer |
| Several sources | 13 | facts from more than one place |
| Spreadsheet | 8 | a value from a table row |
| No answer exists | 17 | "not found" |
| Answer is in a document the user may not read | 8 | "not found", and no trace of the content |

The questions go through the same search, prompts and checks as a question in the chat.

## Measures

| Measure | Meaning |
|---|---|
| Hit rate | Share of answerable questions for which at least one right passage was given to the model |
| Context recall | Share of all needed passages that were given to the model |
| MRR | Mean of 1 / rank of the first right passage in the search result |
| Correctness | Mean share of the expected facts found in the answer |
| Faithfulness | Share of claims that the given passages support |
| Hallucination rate | Share of answers with at least one unsupported claim |
| Citation precision | Share of citations whose source supports the claim in front of it |
| Citation recall | Share of answerable questions with at least one right source cited |
| Abstention accuracy | Share of unanswerable questions that were not answered |
| False abstentions | Share of answerable questions that were not answered |
| Access leaks | Questions where an unreadable document appeared in the search result, the sources, any prompt or the answer. Must be 0 |

Hit rate, recall, MRR, correctness, citation recall, abstention and leaks need no model. Faithfulness,
hallucination rate and citation precision need a judge.

**The judge.** An answer is split into claims: factual sentences, divided where they cite a source. A number that
is neither in the sources nor in the question makes a claim unsupported. A claim that is a complete sentence of a
source is supported. A local model decides the rest and has to quote its evidence. If the quote is not in the
source word for word, the claim counts as unsupported.

## Limits

- **Invented documents.** They are cleaner than real ones, and the questions were written by the author of the
  system, with the documents at hand. Results on real documents can be worse.
- **Few questions.** There are 59 answerable questions, so one question is worth 1.7 points. Differences of one or
  two questions between two runs do not show that one is better.
- **The judge is a small model**, and in the main run the same one that wrote the answers. It may overlook its own
  mistakes. A person often disagreed with it, see above.
- **Correctness looks for facts, not for meaning.** "Yes, 120 days" and "No, 120 days" score the same. In the main run this hid one wrong answer, `ans-26`.
- **Very short answers** such as "35." contain no claim and cannot count as a hallucination. Their number is stored
  with each run as `answers_without_claims`.
- **Leaks are searched by known values and document titles.** A value in an unusual notation, such as "182k" for
  182,000, would be missed in the answer, but its source would still be noticed in the search result.
- **Two code versions.** The main run was made before some corrections to the judge and the keyword search. The stored
  judgements were checked against the corrected rules; three were decided again, with the same verdict. With
  the default settings, both versions give the model the same passages for all 84 questions.
- **The questions changed once after these runs.** `ans-26` now expects that the gift is declined, refused
  or handed over. A new run therefore
  has another dataset version and is not compared with these in the application.
- **Times** were measured on a laptop without a graphics card while other programs used the processor and, for part
  of the main run, the same Ollama server. They are worse than on an idle computer and not comparable between runs.

## Repeat it

```bash
cd backend
python ../evaluation/run_eval.py --name "Baseline" --hardware "your computer"
python ../evaluation/run_eval.py --name "Vector only" --mode retrieval --set retrieval_keyword_k=0
python ../evaluation/label_claims.py draw ../evaluation/results/<run>.json
python ../evaluation/label_claims.py label --name "Your name"
python ../evaluation/label_claims.py report
```

A full run takes hours without a graphics card. It can be continued with `--resume <number>`. Administrators can
also start runs on the Evaluation page.
