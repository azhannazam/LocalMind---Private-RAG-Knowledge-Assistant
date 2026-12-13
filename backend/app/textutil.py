"""Text helpers shared across layers."""

import re
import unicodedata


def strip_invisible(text: str) -> str:
    """Remove control and format characters (NUL, RTL overrides, zero-width spaces) and trim."""
    normal = unicodedata.normalize("NFC", text)
    return "".join(c for c in normal if unicodedata.category(c)[0] != "C").strip()


def fold(text: str | None) -> str:
    """Case- and composition-insensitive form for title search."""
    return unicodedata.normalize("NFKC", text or "").casefold()


# --- sentences, shared by the chunker and the grounding checks ---

_ABBREVIATIONS = {
    "e.g", "i.e", "etc", "vs", "mr", "mrs", "ms", "dr", "prof", "no", "nos", "fig", "approx", "dept",
    "inc", "ltd", "co", "corp", "st", "p", "pp", "sec", "art", "ref", "est", "max", "min", "u.s", "u.k",
}  # fmt: skip
_BOUNDARY = re.compile(r"([.!?])([\"'”’)\]]*)\s+(?=[\"'“‘(\[]?[A-Z0-9])")


def split_sentences(text: str) -> list[str]:
    sentences: list[str] = []
    for line in text.splitlines():
        start = 0
        for match in _BOUNDARY.finditer(line):
            if match.group(1) == ".":
                words = line[start : match.start()].split()
                last = words[-1].lower().lstrip("(\"'“‘") if words else ""
                single_initial = len(last) == 1 and last.isalpha()
                list_number = len(words) == 1 and last.isdigit()
                if last in _ABBREVIATIONS or single_initial or list_number:
                    continue
            sentences.append(line[start : match.end()].strip())
            start = match.end()
        if tail := line[start:].strip():
            sentences.append(tail)
    return sentences
