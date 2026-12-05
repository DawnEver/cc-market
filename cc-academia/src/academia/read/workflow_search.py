"""Search phase: brief + queries -> probe -> search -> dedupe -> existing references -> screening packets."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from academia.core.errors import EXIT_SOURCE, SourceError, UsageError
from academia.core.jsonl import read_jsonl, write_jsonl
from academia.core.paths import ensure_dir
from academia.read.screen import DEFAULT_PACKET_SIZE
from academia.read.state import mark_step
from academia.sources.base import PaperSource


def account_remedy(provider: PaperSource, reason: str, topic: str) -> str:
    """What to do about a provider that refused the account (rate limit, key, quota)."""
    steps = []
    if hint := provider.key_hint():
        steps.append(hint)
    if "429" in reason:
        steps.append(
            "or wait a minute and rerun with a longer gap between requests: "
            f"academia read search --topic {topic} --delay 5"
        )
    else:
        steps.append(f"check the {provider.key_env or 'account'} credential and its quota")
    steps.append(f"or leave it out: academia read search --topic {topic} --provider <other>")
    return "; ".join(steps)


def _providers(topic_dir: Path, names: list[str] | None, delay: float | None) -> list[PaperSource]:
    from academia.read.workspace import load_workspace
    from academia.sources import get_source

    sources = [get_source(name) for name in (names or load_workspace(topic_dir).providers)]
    if delay is not None:
        if delay < 0:
            raise UsageError(f"--delay is negative ({delay})", remedy="pass --delay 0 or more")
        for source in sources:
            source.request_delay = max(source.request_delay, delay)
    return sources


def run_search_phase(
    topic_dir: Path,
    *,
    provider: list[str] | None = None,
    max_pages: int = 5,
    rows_per_page: int = 25,
    delay_seconds: float | None = None,
    probe_only: bool = False,
    skip_probe: bool = False,
    packet_size: int = DEFAULT_PACKET_SIZE,
) -> dict[str, Any]:
    """Probe and search every provider (*provider*, else workspace.toml ``providers``), merge
    and rank the candidates, set aside the project's existing references, and write the
    screening packets.

    *delay_seconds* is a floor on each provider's gap between requests. Returns the paths
    written, ``candidates_count``, ``known_count``, the packet list and every provider
    ``failure`` (with its ``remedy`` when the provider refused the account).
    """
    from academia.read.brief import load_brief
    from academia.read.dedupe import run_dedupe_rank
    from academia.read.existing_refs import known_keys, known_reference
    from academia.read.query import QUERIES_FILE, evaluate_queries, load_queries
    from academia.read.screen import write_screening_packets
    from academia.read.search import failure_reasons, run_probe, search_provider

    brief = load_brief(topic_dir)
    queries_path = topic_dir / QUERIES_FILE
    load_queries(queries_path)
    sources = _providers(topic_dir, provider, delay_seconds)
    search_dir = ensure_dir(topic_dir / "search")
    mark_step(topic_dir, "search", "in_progress")

    result: dict[str, Any] = {
        "queries_path": str(queries_path),
        "probe_results": None,
        "candidates_count": 0,
        "known_count": 0,
        "screening_packets": [],
        "records_path": None,
        "providers_used": [p.name for p in sources],
        "failures": [],
    }

    def record_failure(source: PaperSource, stage: str, reason: str, *, account: bool) -> None:
        failure = {"provider": source.name, "stage": stage, "error": reason}
        if account:
            failure["remedy"] = account_remedy(source, reason, topic_dir.name)
        result["failures"].append(failure)
        print(f"    {stage} failed [{source.name}]: {reason}")

    #: Providers whose account-level failure means the full search can only
    #: repeat it. Filled by the probe, read by the search below.
    aborted: set[str] = set()

    if not skip_probe:
        print("=== Probe ===")
        probe_dir = ensure_dir(search_dir / "probe")
        for source in sources:
            print(f"  Provider: {source.name}")
            try:
                code = run_probe(queries_path=queries_path, out_dir=search_dir, provider=source)
            except SourceError as exc:
                record_failure(source, "probe", str(exc), account=False)
                continue
            if code == 0:
                continue
            reasons = failure_reasons(probe_dir / source.name / "probe_results.jsonl")
            reason = reasons[0] if reasons else f"probe exited {code}"
            record_failure(source, "probe", reason, account=code == EXIT_SOURCE)
            if code == EXIT_SOURCE:
                aborted.add(source.name)
        result["probe_results"] = str(probe_dir)

        if probe_only:
            mark_step(topic_dir, "search", "probed", probe_results=result["probe_results"])
            return result

        # Advisory: the agent reads it to adjust query breadth; the search does not gate on it.
        for source in sources:
            probe_results = probe_dir / source.name / "probe_results.jsonl"
            if probe_results.exists():
                evaluate_queries(
                    queries_path, probe_results, search_dir / "evaluation" / source.name
                )

    print("=== Full Search ===")
    all_candidates: list[dict[str, Any]] = []
    for source in sources:
        if source.name in aborted:
            print(f"  Provider: {source.name} — skipped: the probe found the account refused")
            continue
        print(f"  Provider: {source.name}")
        try:
            code, records = search_provider(
                queries_path=queries_path,
                out_dir=search_dir,
                provider=source,
                max_pages=max_pages,
                rows_per_page=rows_per_page,
            )
        except SourceError as exc:
            record_failure(source, "search", str(exc), account=False)
            continue
        if code != 0:
            # Name the reason the run actually recorded. A generic message here
            # is what turned a spent API quota into "the literature is thin".
            reasons = failure_reasons(search_dir / "search" / f"search_audit_{source.name}.log")
            reason = reasons[0] if reasons else "one or more queries failed (see audit log)"
            record_failure(source, "search", reason, account=code == EXIT_SOURCE)
        all_candidates.extend(records)

    all_cand_path = search_dir / "all_candidates.jsonl"
    write_jsonl(all_cand_path, all_candidates)

    print("=== Deduplicate & Rank ===")
    ranked_path = search_dir / "candidates_ranked.jsonl"
    if all_candidates:
        run_dedupe_rank([all_cand_path], search_dir)
    else:
        write_jsonl(ranked_path, [])  # never leave an earlier run's candidates in place
    ranked = read_jsonl(ranked_path)

    keys = known_keys(topic_dir, brief.existing_references)
    known = []
    if keys:
        for row in ranked:
            if label := known_reference(row, keys):
                row["known_reference"] = label
                known.append(row)
        if brief.existing_references.action == "drop":
            ranked = [row for row in ranked if "known_reference" not in row]
        write_jsonl(search_dir / "known_references.jsonl", known)
        write_jsonl(ranked_path, ranked)
        print(f"  existing references: {len(known)} ({brief.existing_references.action})")
    result["known_count"] = len(known)
    result["records_path"] = str(ranked_path)
    result["candidates_count"] = len(ranked)

    print("=== Screening Packets ===")
    packets = write_screening_packets(ranked_path, ensure_dir(topic_dir / "screening"), packet_size)
    result["screening_packets"] = [str(p) for p in packets]

    # A run that produced nothing *because the account was refused* is not a run
    # that found nothing: "done" would make the workspace look searched.
    status = "failed" if not ranked and aborted else "done"
    mark_step(
        topic_dir,
        "search",
        status,
        candidates_count=result["candidates_count"],
        known_count=result["known_count"],
        screening_packets=result["screening_packets"],
        providers_used=result["providers_used"],
        failures=result["failures"],
    )
    return result


def repacket(topic_dir: Path, packet_size: int = DEFAULT_PACKET_SIZE) -> list[Path]:
    """Re-split the ranked candidates into screening packets of *packet_size*, without searching."""
    from academia.read.screen import write_screening_packets

    ranked_path = topic_dir / "search" / "candidates_ranked.jsonl"
    if not ranked_path.exists():
        raise UsageError(
            f"{ranked_path} not found",
            remedy=f"run `academia read search --topic {topic_dir.name}`",
        )
    return write_screening_packets(ranked_path, ensure_dir(topic_dir / "screening"), packet_size)
