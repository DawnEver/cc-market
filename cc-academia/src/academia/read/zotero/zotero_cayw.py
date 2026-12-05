"""Better BibTeX CAYW citation-only import, the third sync backend (no PDF attachment)."""

from __future__ import annotations

import urllib.error
import urllib.request
from typing import Any

from academia.core.http import open_web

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
        with open_web(
            f"{BBT_CAYW_URL}?progid=cc-academia",
            data=bibtex.encode("utf-8"),
            headers={"Content-Type": "text/plain"},
            method="POST",
            timeout=10,
        ):
            return True
    except (urllib.error.HTTPError, OSError):
        return False


def cayw_available() -> bool:
    try:
        urllib.request.urlopen(urllib.request.Request(BBT_CAYW_URL, method="HEAD"), timeout=2)
        return True
    except urllib.error.HTTPError:
        return True
    except OSError:
        return False
