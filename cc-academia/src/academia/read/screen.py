"""Abstract screening: packets for the screeners, validated import of their decisions, keyword filter."""

from __future__ import annotations

import csv
import json
import shutil
from pathlib import Path
from typing import Any

from academia.core.errors import UsageError
from academia.core.jsonl import read_jsonl, write_jsonl
from academia.read.models import Candidate, ScreeningDecision

_META = ("title", "publication_year", "publication_title", "doi", "html_url", "pdf_url")
_LISTS = ("inclusion_reasons", "exclusion_reasons", "uncertainties")
_DECISIONS = {"include", "maybe", "exclude"}
_PRIORITIES = {"none", "low", "medium", "high"}
_SKIP = {"local_pdf_path", "pdf_path", "pdf_sha256", "full_text", "pdf_text"}


#: Candidates per screening packet: one screener's batch.
DEFAULT_PACKET_SIZE = 100


# ---------------------------------------------------------------------------
# Screening packets
# ---------------------------------------------------------------------------


def write_screening_packets(
    candidates_path: Path, out_dir: Path, packet_size: int = DEFAULT_PACKET_SIZE
) -> list[Path]:
    """Write the abstract-only screening packet, whole (``screening_packet.jsonl`` and
    ``.csv``) and split into ``packets/packet_NNN.jsonl`` of *packet_size* candidates, one
    per screener; return the packet paths."""
    if packet_size < 1:
        raise UsageError(
            f"--packet-size is {packet_size}, below 1", remedy="pass --packet-size 1 or more"
        )
    rows = [{k: v for k, v in r.items() if k not in _SKIP} for r in read_jsonl(candidates_path)]
    out_dir.mkdir(parents=True, exist_ok=True)
    write_jsonl(out_dir / "screening_packet.jsonl", rows)
    fields = sorted({k for row in rows for k in row})
    with (out_dir / "screening_packet.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        for row in rows:
            w.writerow(
                {
                    k: json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v
                    for k, v in row.items()
                }
            )
    packet_dir = out_dir / "packets"
    if packet_dir.exists():
        shutil.rmtree(packet_dir)
    packet_dir.mkdir()
    packets = []
    for n, start in enumerate(range(0, len(rows), packet_size), start=1):
        path = packet_dir / f"packet_{n:03d}.jsonl"
        write_jsonl(path, rows[start : start + packet_size])
        packets.append(path)
    return packets


# ---------------------------------------------------------------------------
# Agent screening import
# ---------------------------------------------------------------------------


def _index(path: Path) -> tuple[list[str], dict[str, dict[str, Any]]]:
    rows = read_jsonl(path)
    order, idx = [], {}
    for r in rows:
        cid = str(r.get("candidate_id", "")).strip()
        if not cid:
            raise UsageError(
                f"{path}: a row has no candidate_id",
                remedy="rerun `academia read search` to rebuild it",
            )
        if cid in idx:
            raise UsageError(
                f"{path}: duplicate candidate id: {cid}",
                remedy="rerun `academia read search --topic <slug>` to rebuild it",
            )
        order.append(cid)
        idx[cid] = r
    return order, idx


def _validate(row: dict[str, Any], has_abstract: bool) -> dict[str, Any]:
    cid = str(row.get("candidate_id", "")).strip()
    d = str(row.get("decision", "")).strip().lower()
    if d not in _DECISIONS:
        raise UsageError(
            f"{cid}: decision {d!r} is not include, maybe or exclude",
            remedy="fix the row in the batch and rerun `academia read import-screening`",
        )
    cf = row.get("confidence")
    if not isinstance(cf, (int, float)) or isinstance(cf, bool) or not 0 <= cf <= 1:
        raise UsageError(
            f"{cid}: confidence {cf!r} is not a number in 0-1",
            remedy="fix the row in the batch and rerun `academia read import-screening`",
        )
    p = str(row.get("download_priority", "")).strip().lower()
    if p not in _PRIORITIES:
        raise UsageError(
            f"{cid}: download_priority {p!r} is not none, low, medium or high",
            remedy="fix the row in the batch and rerun `academia read import-screening`",
        )
    lists: dict[str, list[str]] = {}
    for f in _LISTS:
        vals = row.get(f)
        if not isinstance(vals, list) or any(not isinstance(v, str) or not v.strip() for v in vals):
            raise UsageError(
                f"{cid}: {f} is not an array of non-empty strings",
                remedy="fix the row in the batch and rerun `academia read import-screening`",
            )
        lists[f] = [v.strip() for v in vals]
    if not has_abstract:
        if d == "include":
            raise UsageError(
                f"{cid}: has no abstract but is marked include",
                remedy="mark it maybe or exclude with an uncertainty, then rerun `academia read import-screening`",
            )
        if not lists["uncertainties"]:
            raise UsageError(
                f"{cid}: has no abstract and lists no uncertainty",
                remedy="add an uncertainties entry to the row, then rerun `academia read import-screening`",
            )
    decision = ScreeningDecision(
        candidate_id=cid,
        decision=d,
        confidence=float(cf),
        abstract_available=has_abstract,
        download_priority=p,
        **lists,
    )
    return {"artifact_version": 1, **decision.to_dict()}


def import_agent_screening(candidates_path: Path, batch_paths: list[Path], out_dir: Path) -> int:
    """Validate and merge agent-authored screening batches."""
    if not batch_paths:
        raise UsageError(
            "no screening batch given", remedy="pass --batch <file.jsonl> (repeatable)"
        )
    order, candidates = _index(candidates_path)
    decisions: dict[str, dict[str, Any]] = {}
    for bp in batch_paths:
        for row in read_jsonl(bp):
            cid = str(row.get("candidate_id", "")).strip()
            if not cid:
                raise UsageError(
                    f"{bp}: a row has no candidate_id",
                    remedy="fix the batch and rerun import-screening",
                )
            if cid in decisions:
                raise UsageError(
                    f"{bp}: duplicate candidate id: {cid}",
                    remedy="fix the row in the batch and rerun `academia read import-screening`",
                )
            decisions[cid] = row
    unknown = sorted(set(decisions) - set(candidates))
    if unknown:
        raise UsageError(
            f"unknown candidate ids: {', '.join(unknown)}; batches may only decide candidates "
            f"in {candidates_path.name}",
            remedy="fix the batch and rerun import-screening",
        )
    missing = sorted(set(candidates) - set(decisions))
    if missing:
        raise UsageError(
            f"missing screening decisions: {', '.join(missing)}",
            remedy="add them to a batch (another --batch) and rerun import-screening",
        )
    merged: list[dict[str, Any]] = []
    for cid in order:
        c = candidates[cid]
        has_abs = bool(str(c.get("abstract") or "").strip())
        item = _validate(decisions[cid], has_abs)
        for f in _META:
            v = c.get(f)
            item[f] = v if f == "publication_year" and isinstance(v, int) else str(v or "")
        merged.append(item)
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "screening_stage1.jsonl").open("w", encoding="utf-8") as fh:
        for row in merged:
            fh.write(json.dumps(row, ensure_ascii=True) + "\n")
    return len(merged)


# ---------------------------------------------------------------------------
# Keyword filter
# ---------------------------------------------------------------------------


def filter_by_keywords(
    candidates: list[Candidate],
    keywords: list[str],
    *,
    mode: str = "any",
    field: str = "abstract",
) -> list[Candidate]:
    """Filter candidates whose abstract/title contain given keywords.

    Args:
        candidates: Candidate objects to filter.
        keywords: Case-insensitive keywords.
        mode: 'any' (at least one) or 'all' (every keyword).
        field: 'abstract', 'title', or 'both'.
    """
    if not keywords:
        return list(candidates)
    lowered = [kw.lower() for kw in keywords]

    def _matches(c: Candidate) -> bool:
        parts: list[str] = []
        if field in ("abstract", "both"):
            parts.append(c.abstract)
        if field in ("title", "both"):
            parts.append(c.title)
        hs = " ".join(parts).lower()
        return all(kw in hs for kw in lowered) if mode == "all" else any(kw in hs for kw in lowered)

    return [c for c in candidates if _matches(c)]
