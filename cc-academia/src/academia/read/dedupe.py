"""Cross-provider dedupe and ranking of candidate records, and the DOI/title normalizers it keys on."""

from __future__ import annotations

import csv
import json
import re
import unicodedata
from pathlib import Path
from typing import Any


def normalize_doi(value: Any) -> str:
    """Normalize a DOI string for comparison."""
    text = str(value or "").strip().lower()
    return re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", text).rstrip(" .")


def normalize_title(value: Any) -> str:
    """Normalize a title for fuzzy matching."""
    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    return " ".join(re.findall(r"[\w]+", text, flags=re.UNICODE))


def _keys(row: dict[str, Any]) -> list[str]:
    keys = []
    doi = normalize_doi(row.get("doi"))
    article = str(row.get("article_number") or row.get("articleNumber") or "").strip()
    title = normalize_title(row.get("title") or row.get("articleTitle"))
    if doi:
        keys.append("doi:" + doi)
    if article:
        keys.append("article:" + article)
    if title:
        keys.append("title:" + title)
    return keys


def _quality(row: dict[str, Any]) -> tuple[int, int, int, int]:
    return (
        bool(row.get("abstract")),
        int(row.get("citation_count") or 0),
        int(row.get("publication_year") or 0),
        len(str(row.get("title") or "")),
    )


def _stable_row_key(row: dict[str, Any]) -> str:
    return json.dumps(row, sort_keys=True, ensure_ascii=True, default=str)


def _has_value(value: Any) -> bool:
    return value is not None and value != "" and value != [] and value != {}


def _merge_group(group: list[dict[str, Any]]) -> dict[str, Any]:
    ordered = sorted(group, key=lambda r: (_quality(r), _stable_row_key(r)), reverse=True)
    merged = dict(ordered[0])
    for row in ordered[1:]:
        for key, value in row.items():
            if not _has_value(merged.get(key)) and _has_value(value):
                merged[key] = value
    return merged


def run_dedupe_rank(input_paths: list[Path], out_dir: Path) -> int:
    """Deduplicate and rank candidate records from one or more JSONL inputs."""
    rows: list[dict[str, Any]] = []
    for path in input_paths:
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))

    groups: list[list[dict[str, Any]]] = []
    key_group: dict[str, int] = {}
    for row in rows:
        matches = sorted({key_group[k] for k in _keys(row) if k in key_group})
        if not matches:
            index = len(groups)
            groups.append([row])
        else:
            index = matches[0]
            groups[index].append(row)
            for other in reversed(matches[1:]):
                groups[index].extend(groups[other])
                groups[other] = []
        for member in groups[index]:
            for key in _keys(member):
                key_group[key] = index

    merged: list[dict[str, Any]] = []
    for group in (g for g in groups if g):
        item = _merge_group(group)
        item["doi"] = normalize_doi(item.get("doi"))
        item["matched_query_ids"] = sorted(
            {str(r.get("query_id")) for r in group if r.get("query_id")}
        )
        item["merged_candidate_ids"] = sorted(
            {str(r.get("candidate_id")) for r in group if r.get("candidate_id")}
        )
        citations = max(int(r.get("citation_count") or 0) for r in group)
        year = max(int(r.get("publication_year") or 0) for r in group)
        item["ranking_score"] = (
            citations + len(item["matched_query_ids"]) * 10 + (year - 1900 if year else 0) / 100
        )
        item["ranking_explanation"] = (
            f"query_matches={len(item['matched_query_ids'])}; "
            f"citation_count={citations}; publication_year={year or 'unknown'}"
        )
        merged.append(item)

    merged.sort(key=lambda r: (-r["ranking_score"], normalize_title(r.get("title"))))
    for rank, row in enumerate(merged, 1):
        row["dedupe_rank"] = rank

    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "candidates_ranked.jsonl").open("w", encoding="utf-8") as handle:
        for row in merged:
            handle.write(json.dumps(row, ensure_ascii=True) + "\n")

    report = {
        "input_count": len(rows),
        "unique_count": len(merged),
        "duplicate_count": len(rows) - len(merged),
    }
    (out_dir / "dedupe_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    fields = sorted({key for row in merged for key in row})
    with (out_dir / "candidates_ranked.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in merged:
            writer.writerow(
                {k: json.dumps(v) if isinstance(v, list) else v for k, v in row.items()}
            )

    return 0
