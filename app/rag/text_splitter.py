"""
Recursive character text splitter (LangChain-compatible behavior, no API).
"""

from __future__ import annotations

import re
from typing import Callable


def _split_text_with_separator(text: str, separator: str) -> list[str]:
    if separator:
        splits = text.split(separator)
        return [s + separator for s in splits[:-1]] + ([splits[-1]] if splits[-1] else [])
    return list(text)


class RecursiveCharacterTextSplitter:
    """Split text into overlapping chunks preferring paragraph/sentence boundaries."""

    def __init__(
        self,
        chunk_size: int = 800,
        chunk_overlap: int = 150,
        separators: list[str] | None = None,
        length_function: Callable[[str], int] = len,
    ):
        if chunk_overlap >= chunk_size:
            raise ValueError("chunk_overlap must be smaller than chunk_size")
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self.separators = separators or ["\n\n", "\n", ". ", " ", ""]
        self.length_function = length_function

    def split_text(self, text: str) -> list[str]:
        text = re.sub(r"\s+", " ", text).strip()
        if not text:
            return []
        return self._split_recursive(text, self.separators)

    def _split_recursive(self, text: str, separators: list[str]) -> list[str]:
        final_chunks: list[str] = []
        separator = separators[-1]
        new_separators: list[str] = []

        for i, sep in enumerate(separators):
            if sep == "":
                separator = sep
                break
            if sep in text:
                separator = sep
                new_separators = separators[i + 1 :]
                break
        else:
            new_separators = separators

        splits = _split_text_with_separator(text, separator) if separator else list(text)

        good_splits: list[str] = []
        for s in splits:
            if self.length_function(s) < self.chunk_size:
                good_splits.append(s)
            else:
                if not new_separators:
                    good_splits.extend(self._split_recursive(s, [""]))
                else:
                    good_splits.extend(self._split_recursive(s, new_separators))

        return self._merge_splits(good_splits, separator)

    def _merge_splits(self, splits: list[str], separator: str) -> list[str]:
        sep_len = self.length_function(separator)
        docs: list[str] = []
        current: list[str] = []
        total = 0

        for split in splits:
            split_len = self.length_function(split)
            if total + split_len + (sep_len if current else 0) > self.chunk_size:
                if current:
                    doc = separator.join(current).strip()
                    if doc:
                        docs.append(doc)
                    while total > self.chunk_overlap and current:
                        total -= self.length_function(current[0]) + (
                            sep_len if len(current) > 1 else 0
                        )
                        current = current[1:]
            current.append(split)
            total += split_len + (sep_len if len(current) > 1 else 0)

        if current:
            doc = separator.join(current).strip()
            if doc:
                docs.append(doc)

        # Sliding window overlap pass for any chunk still too long
        merged: list[str] = []
        for doc in docs:
            if self.length_function(doc) <= self.chunk_size:
                merged.append(doc)
            else:
                merged.extend(self._fixed_window_chunks(doc))

        if not merged:
            fallback = "".join(splits).strip()
            if fallback:
                merged.extend(self._fixed_window_chunks(fallback))
        return merged

    def _fixed_window_chunks(self, text: str) -> list[str]:
        chunks: list[str] = []
        start = 0
        while start < len(text):
            end = min(start + self.chunk_size, len(text))
            piece = text[start:end].strip()
            if piece:
                chunks.append(piece)
            if end >= len(text):
                break
            start = end - self.chunk_overlap
        return chunks
