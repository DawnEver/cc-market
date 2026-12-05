"""The query plan (queries.toml): load it, judge its probe counts, build expressions."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

from academia.core.errors import UsageError
from academia.read.models import Concept, QueryItem, QueryPlan
from academia.read.schema import load_model

QUERIES_FILE = "queries.toml"
DEFAULT_MIN_TOTAL = 10
DEFAULT_MAX_TOTAL = 1000


def load_queries(queries_path: Path, query_id: str | None = None) -> list[QueryItem]:
    """The plan's enabled queries (only *query_id* when given); a UsageError when none is left."""
    if not queries_path.is_file():
        raise UsageError(
            f"{queries_path} not found",
            remedy="write it first (literature-review skill, step 02 search)",
        )
    queries = [q for q in load_model(QueryPlan, queries_path).queries if q.enabled]
    if query_id:
        queries = [q for q in queries if q.query_id == query_id]
        if not queries:
            raise UsageError(
                f"enabled query id not found: {query_id}",
                remedy=f"pass an enabled query_id from {queries_path.name} or set enabled = true on it",
            )
    if not queries:
        raise UsageError(
            f"{queries_path} does not contain any enabled queries",
            remedy="add a query or set enabled = true on one, then rerun",
        )
    missing = [q.query_id for q in queries if not q.expression.strip()]
    if missing:
        raise UsageError(
            f"{queries_path}: query {', '.join(missing)} has no expression",
            remedy="write the expression for that query, or set enabled = false on it",
        )
    return queries


# ---------------------------------------------------------------------------
# Query evaluation (advisory: the agent reads it to adjust breadth)
# ---------------------------------------------------------------------------


def evaluate_queries(
    queries_path: Path,
    probe_results_path: Path,
    out_dir: Path,
    min_total: int = DEFAULT_MIN_TOTAL,
    max_total: int = DEFAULT_MAX_TOTAL,
) -> list[dict[str, Any]]:
    """Classify each probed query as good, too_broad, too_narrow or blocked; write
    ``query_evaluation.md`` to *out_dir* and return the rows."""
    probe_by_id: dict[str, dict[str, Any]] = {}
    for line in probe_results_path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            probe_by_id[str(row.get("query_id", "")).strip()] = row

    evaluations: list[dict[str, Any]] = []
    for query in load_queries(queries_path):
        probe = probe_by_id.get(query.query_id, {})
        total = int(probe.get("total_count") or 0)
        failure = probe.get("failure_reason") if probe else "missing_probe_result"
        if failure:
            classification = "blocked"
        elif total > max_total:
            classification = "too_broad"
        elif total < min_total:
            classification = "too_narrow"
        else:
            classification = "good"
        evaluations.append(
            {
                "query_id": query.query_id,
                "purpose": query.purpose,
                "classification": classification,
                "total_count": total,
                "failure_reason": failure or "",
            }
        )

    lines = [
        "# Query Evaluation",
        "",
        f"Thresholds: too narrow below {min_total}; too broad above {max_total}.",
        "",
        "| Query | Purpose | Classification | Total Count | Failure |",
        "| --- | --- | --- | ---: | --- |",
    ]
    lines += [
        f"| {e['query_id']} | {e['purpose']} | {e['classification']} | "
        f"{e['total_count']} | {e['failure_reason']} |"
        for e in evaluations
    ]
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "query_evaluation.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # Report each reason separately: "blocked" means the source refused us,
    # which a reader must not confuse with a query that needs narrowing.
    counts = Counter(e["classification"] for e in evaluations)
    print(
        f"evaluated={len(evaluations)}; good={counts['good']}; too_broad={counts['too_broad']}"
        f"; too_narrow={counts['too_narrow']}; blocked={counts['blocked']}"
    )
    return evaluations


# ---------------------------------------------------------------------------
# Boolean expression construction from the brief's concepts
# ---------------------------------------------------------------------------


def build_keyword_groups(concepts: list[Concept]) -> dict[str, list[Concept]]:
    """Group concepts by their role: ``must``, ``should``, ``context``, ``evidence``, ``exclude``.

    Only selected concepts are included.  The returned dict maps each role
    name to a (possibly empty) list of concepts.
    """
    groups: dict[str, list[Concept]] = {}
    for concept in concepts:
        if not concept.selected:
            continue
        role = concept.role or "should"
        groups.setdefault(role, []).append(concept)
    return groups


def _concept_terms(concept: Concept) -> list[str]:
    """Collect *term* and *synonyms* into a deduplicated list."""
    terms = [concept.term]
    for syn in concept.synonyms or []:
        if syn and syn not in terms:
            terms.append(syn)
    return terms


def _quoted(term: str) -> str:
    """Quote a term for exact-phrase matching when it contains whitespace."""
    return f'"{term}"' if " " in term else term


def _or_group(concepts: list[Concept]) -> str:
    """Build an OR-clause from a list of concepts and their synonyms."""
    terms: list[str] = []
    for c in concepts:
        terms.extend(_quoted(t) for t in _concept_terms(c))
    if not terms:
        return ""
    if len(terms) == 1:
        return terms[0]
    return "(" + " OR ".join(terms) + ")"


def build_boolean_query(groups: dict[str, list[Concept]], provider: str = "ieee_xplore") -> str:
    """Build a Boolean search expression from role-grouped concepts.

    ``must`` and ``should`` concepts are AND-ed
    ``context`` / ``evidence``
    are appended with AND
    ``exclude`` concepts are negated with NOT.
    """
    parts: list[str] = []

    for role in ("must", "should"):
        clause = _or_group(groups.get(role, []))
        if clause:
            parts.append(clause)

    ctx_concepts = groups.get("context", []) + groups.get("evidence", [])
    ctx_clause = _or_group(ctx_concepts)
    if ctx_clause:
        parts.append(ctx_clause)

    expression = " AND ".join(parts) if parts else ""

    exclude = _or_group(groups.get("exclude", []))
    if exclude:
        expression = f"({expression}) NOT ({exclude})" if expression else f"NOT ({exclude})"

    return expression
