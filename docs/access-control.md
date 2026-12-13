# Access control

## The rule

A document belongs to the person who uploaded it. It starts as private, and only the owner changes that.

| Visibility | Who can read it |
|---|---|
| Only me (`PRIVATE`) | the owner |
| Selected people (`SHARED`) | the owner and the people chosen |
| Everyone (`ALL`) | every active account |

| | Read and ask | Rename, replace, share | Delete, process again |
|---|---|---|---|
| Owner | yes | yes | yes |
| Reader (shared or everyone) | yes | no | no |
| Administrator | **only like everybody else** | no | yes, without seeing the content |
| Anybody else | no | no | no |

Administrators manage accounts, settings and the index. They cannot open a private document, search it or
receive it in an answer.

"Can read" is written once, as an SQL condition in
[`app/access/control.py`](../backend/app/access/control.py). It does not take a role as input. Nothing is cached, so a
change applies to the next request.

## Where it is enforced

| Path | How |
|---|---|
| Library and live status | the list query contains the condition |
| Document, passages, original file | `require_readable`; otherwise 404 |
| Vector search | ChromaDB receives only allowed document numbers. With very many documents the list is applied to the result instead |
| Keyword search | the query is limited to allowed documents |
| Before the prompt | every passage found is checked again against the current state |
| Follow-up questions | earlier answers that used a document no longer readable are left out of the history |
| Citations in old answers | checked on every read; without access the quote and the location are withheld |
| Search details of an answer | passages no longer readable are hidden |
| Chosen scope | can only narrow the search, never widen it |
| Change, share, replace | `require_owner` |

The central point is the order: access is decided **before** a passage can reach the model. A model that never saw a
text cannot repeat it, whatever the question or a document tells it.

## What others can notice

- A document you cannot read and one that does not exist give the same 404 answer.
- Uploading a file that somebody else already has gives no hint of that.
- Other people's private documents do not change the ranking you see.
- The audit log records who did what to which document number. It contains no content, no questions and no titles.

## When access ends

The next request no longer finds the document. Answers already given keep their own text, because the
person has read them, but the citation says "Source no longer available to you" and its quote is withheld. An open
window drops the source without a reload. If access ends while an answer is being prepared, the passages are dropped
before the prompt is built.

## Tests

Four accounts (owner, reader, stranger, administrator) and documents that each contain a unique marker text. After
every step a guard searches all responses, streams and captured prompts for markers that the person may not see.

| Check | Test in [`test_access_matrix.py`](../tests/backend/security/test_access_matrix.py) |
|---|---|
| Library shows only readable documents | `test_library_lists_only_readable_documents` |
| Every route answers 404 for a private document, for strangers and administrators | `test_every_route_answers_as_if_the_private_record_did_not_exist` |
| Search for the marker finds nothing | `test_search_never_returns_a_private_document` |
| A question about a private document is declined, and the prompt does not contain it | `test_question_about_a_private_document_abstains` |
| Share, ask, take back, ask again, old citation hidden | `test_sharing_and_unsharing` |
| The scope cannot widen access | `test_scope_cannot_widen_access` |
| Administrator deletes but cannot read | `test_admin_can_delete_but_not_read` |
| Each search path filters by itself | `test_keyword_path_alone`, `test_vector_path_alone`, `test_each_search_filters_by_itself` |
| A vector store that ignores the filter | `test_vector_store_that_ignores_the_filter` |
| Access that ends during a search | `test_access_that_ends_during_the_search` |
| Ranking and duplicate uploads reveal nothing | `test_ranking_tells_nothing_about_private_documents`, `test_uploading_the_same_file_tells_nothing` |
| Live updates follow access | `test_event_stream_follows_access` |
| No content in log or audit | `test_content_reaches_neither_the_log_nor_the_audit` |

`test_the_guard_itself_works` proves that the guard would notice a leak. Every branch of `control.py` is covered.
The evaluation with the real models also counts leaks over all 84 questions: **0** in both published runs.

## Limits

- Whoever can read the disk of the computer can read all files and the database; LocalMind does not encrypt them.
  Use the disk encryption of the operating system.
- Accounts can see each other's names, because sharing needs them.
- A reader can copy text or download the file while they have access. Taking access back does not undo that.
