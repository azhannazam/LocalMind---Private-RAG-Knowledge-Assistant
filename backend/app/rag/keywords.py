"""From a question to safe FTS5 queries (TSD 9.5.1)."""

import re

STOP_WORDS = frozenset(
    [
        "a",
        "about",
        "above",
        "after",
        "all",
        "also",
        "am",
        "an",
        "and",
        "any",
        "are",
        "as",
        "at",
        "be",
        "because",
        "been",
        "before",
        "being",
        "below",
        "between",
        "both",
        "but",
        "by",
        "can",
        "could",
        "did",
        "do",
        "does",
        "doing",
        "down",
        "during",
        "each",
        "explain",
        "few",
        "for",
        "from",
        "further",
        "give",
        "had",
        "has",
        "have",
        "having",
        "he",
        "her",
        "here",
        "hers",
        "him",
        "his",
        "how",
        "i",
        "if",
        "in",
        "into",
        "is",
        "it",
        "its",
        "just",
        "know",
        "list",
        "me",
        "more",
        "most",
        "my",
        "no",
        "nor",
        "not",
        "of",
        "off",
        "on",
        "once",
        "only",
        "or",
        "other",
        "our",
        "out",
        "over",
        "own",
        "please",
        "same",
        "say",
        "says",
        "she",
        "should",
        "show",
        "so",
        "some",
        "such",
        "tell",
        "than",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "this",
        "those",
        "through",
        "to",
        "too",
        "under",
        "until",
        "up",
        "us",
        "very",
        "was",
        "we",
        "were",
        "what",
        "when",
        "where",
        "which",
        "while",
        "who",
        "whom",
        "whose",
        "why",
        "will",
        "with",
        "would",
        "you",
        "your",
    ]
)
_WORD = re.compile(r"\w+(?:[-/._]\w+)*")
MAX_TERMS = 32


def content_terms(text: str) -> list[str]:
    """Words worth searching for, in order, without duplicates."""
    terms = [word for word in _WORD.findall(text.lower()) if word not in STOP_WORDS]
    terms = [term for term in terms if len(term) > 1 or term.isdigit() or not term.isascii()]
    return list(dict.fromkeys(terms))[:MAX_TERMS]


def _quote(term: str) -> str:
    # A quoted string has no operators; a code such as POL-FIN-017 becomes the phrase "pol fin 017".
    return '"' + term.replace('"', '""') + '"'


def quoted_terms(text: str) -> list[str]:
    return [_quote(term) for term in content_terms(text)]


def is_code(term: str) -> bool:
    """Identifiers such as `pol-fin-017` or `inv2291`: matching one is evidence by itself."""
    return len(term) >= 4 and any(c.isdigit() for c in term) and any(c.isalpha() for c in term)


def strong_match_query(text: str) -> str | None:
    """Matches chunks that contain a code from the question, or all of at least three terms."""
    terms = content_terms(text)
    parts = [_quote(term) for term in terms if is_code(term)]
    if len(terms) >= 3:
        parts.append("(" + " AND ".join(map(_quote, terms)) + ")")
    return " OR ".join(parts) or None
