"""Offline arXiv metadata lookup (no network required)."""

from __future__ import annotations

ARXIV_METADATA: dict[str, dict[str, str]] = {
    "1908.07873": {
        "authors": "McMahan et al.",
        "title": "Communication-Efficient Learning of Deep Networks from Decentralized Data",
        "year": "2017",
    },
    "2006.15222": {
        "authors": "Jumper et al.",
        "title": "Highly accurate protein structure prediction with AlphaFold",
        "year": "2021",
    },
    "2106.06047": {
        "authors": "Rives et al.",
        "title": "Biological structure and function emerge from protein language models",
        "year": "2021",
    },
    "2211.01572": {
        "authors": "Lin et al.",
        "title": "Evolutionary-scale prediction of atomic-level protein structure with ESM",
        "year": "2022",
    },
}


def format_arxiv_reference(arxiv_id: str, index: int) -> str:
    meta = ARXIV_METADATA.get(arxiv_id)
    if meta:
        return (
            f"[{index}] {meta['authors']} \"{meta['title']}.\" "
            f"arXiv:{arxiv_id} ({meta['year']})."
        )
    return f"[{index}] arXiv:{arxiv_id} — metadata unavailable."
