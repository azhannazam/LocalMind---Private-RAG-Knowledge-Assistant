"""Token counting behind one function type, so the estimate can be swapped for a real tokenizer."""

import re
from collections.abc import Callable
from pathlib import Path

TokenCounter = Callable[[str], int]
# Cyrillic, Arabic, Chinese and other scripts that need far more tokens per character than Latin text.
_DENSE = re.compile(r"[\u0370-\u1dff\u2e80-\ud7ff\uf900-\uffef]")


def estimate_tokens(text: str) -> int:
    """About 4 characters per token, or 1.4 in dense scripts.

    Ollama does not expose its tokenizer, and downloading one would need the network."""
    dense = len(_DENSE.findall(text))
    return -(-(len(text) - dense) // 4) + -(-dense * 5 // 7)


def tokenizer_counter(path: Path) -> TokenCounter:
    """Exact counts from a local Hugging Face `tokenizer.json`."""
    from tokenizers import Tokenizer

    tokenizer = Tokenizer.from_file(str(path))
    return lambda text: len(tokenizer.encode(text, add_special_tokens=False).ids)
