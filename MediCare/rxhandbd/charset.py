import json
from pathlib import Path
from typing import Dict, List


def normalize_label(text: str) -> str:
    """Normalize prescription label whitespace while preserving case and punctuation."""
    s = str(text).strip()
    while "  " in s:
        s = s.replace("  ", " ")
    return s


class Charset:
    """Character vocabulary with CTC blank token fixed at index 0."""

    BLANK_IDX = 0

    def __init__(self, chars: List[str]):
        self.chars: List[str] = list(chars)
        self.char_to_idx: Dict[str, int] = {c: i + 1 for i, c in enumerate(self.chars)}
        self.idx_to_char: Dict[int, str] = {i + 1: c for i, c in enumerate(self.chars)}

    @property
    def num_classes(self) -> int:
        return len(self.chars) + 1

    @classmethod
    def from_texts(cls, texts: List[str]) -> "Charset":
        unique_chars = sorted(set("".join(normalize_label(t) for t in texts)))
        return cls(unique_chars)

    def encode(self, text: str) -> List[int]:
        norm = normalize_label(text)
        return [self.char_to_idx[c] for c in norm if c in self.char_to_idx]

    def decode_indices(self, indices: List[int]) -> str:
        return "".join(self.idx_to_char[i] for i in indices if i in self.idx_to_char)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"chars": self.chars}, f, ensure_ascii=False, indent=2)

    @classmethod
    def load(cls, path: Path) -> "Charset":
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return cls(data["chars"])
