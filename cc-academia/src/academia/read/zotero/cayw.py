"""Better BibTeX CAYW citation-only import, the third sync backend (no PDF attachment)."""

from __future__ import annotations

from typing import Any

from academia.core.errors import SourceError
from academia.core.http import request

BBT_CAYW_URL = "http://127.0.0.1:23119/better-bibtex/cayw"


def paper_to_bibtex(paper: dict[str, Any], cite_key: str) -> str:
    authors = paper.get("authors", [])
    author_str = " and ".join(authors) if authors else "Unknown"
    lines = [
        f"@article{{{cite_key},",
        f"  title = {{{paper.get('title', '')}}},",
        f"  author = {{{author_str}}},",
    ]
    if paper.get("year"):
        lines.append(f"  year = {{{paper['year']}}},")
    if paper.get("venue"):
        lines.append(f"  journal = {{{paper['venue']}}},")
    if paper.get("doi"):
        lines.append(f"  doi = {{{paper['doi']}}},")
    if paper.get("url"):
        lines.append(f"  url = {{{paper['url']}}},")
    if a := paper.get("abstract", ""):
        lines.append(f"  abstract = {{{a[:500]}}},")
    lines.append("}")
    return "\n".join(lines)


def cayw_import(bibtex: str) -> bool:
    try:
        request(
            f"{BBT_CAYW_URL}?progid=cc-academia",
            "zotero-cayw",
            method="POST",
            body=bibtex.encode("utf-8"),
            headers={"Content-Type": "text/plain"},
            timeout=10,
        )
    except SourceError:
        return False
    return True


def cayw_available() -> bool:
    """True when Better BibTeX answers at all; any HTTP status means it is running."""
    try:
        request(BBT_CAYW_URL, "zotero-cayw", method="HEAD", timeout=2, raise_for_status=False)
    except SourceError:
        return False
    return True
