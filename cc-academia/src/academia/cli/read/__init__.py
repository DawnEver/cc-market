"""``academia read``: the literature-review pipeline's commands (argument parsing and printing only)."""

from __future__ import annotations

from academia.cli.common import add_command, add_task
from academia.cli.read.workflow import (
    handle_acquire,
    handle_dedupe_rank,
    handle_export,
    handle_import_screening,
    handle_ingest,
    handle_init,
    handle_login,
    handle_packets,
    handle_probe,
    handle_read,
    handle_repair,
    handle_search,
    handle_stats,
    handle_synthesize,
)
from academia.cli.read.zotero import (
    handle_zotero_import,
    handle_zotero_maintain,
    handle_zotero_status,
    handle_zotero_sync,
)
from academia.documents.acquire.options import (
    COMPLETION_MODES,
    DEFAULT_BROWSER_CHANNEL,
    DEFAULT_NETWORK_MODE,
    SUPPORTED_BROWSER_CHANNELS,
    SUPPORTED_NETWORK_MODES,
)
from academia.read.screen import DEFAULT_PACKET_SIZE

# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------


def register(sub) -> None:
    commands = add_task(
        sub,
        "read",
        help="Systematic literature review: init -> search -> import-screening -> "
        "acquire -> ingest, then read / synthesize / export / stats / zotero-*.",
    )

    # === Pipeline: init ===
    p = add_command(commands, "init", handle_init, help="Create a new workspace for a topic.")
    p.add_argument("topic", help="Topic name or slug.")
    p.add_argument(
        "--language",
        default="en",
        help='Output language for human-readable artifacts (BCP 47, e.g. "zh-CN"; default: en).',
    )

    # === Pipeline: search ===
    p = add_command(
        commands,
        "search",
        handle_search,
        help="End-to-end: queries -> probe -> search -> dedupe -> screening packet.",
    )
    p.add_argument("--topic", required=True, help="Topic slug (ongoing/<slug>).")
    p.add_argument(
        "--provider",
        action="append",
        help="Literature source provider (repeatable; default: all from workspace.toml).",
    )
    p.add_argument("--max-pages", type=int, default=5, help="Pages per query (1-100).")
    p.add_argument("--rows-per-page", type=int, default=25, help="Records per page (1-100).")
    p.add_argument(
        "--delay",
        type=float,
        default=None,
        help="Minimum seconds between requests to each provider (default: the provider's own).",
    )
    p.add_argument(
        "--packet-size",
        type=int,
        default=DEFAULT_PACKET_SIZE,
        help=f"Candidates per screening packet (default: {DEFAULT_PACKET_SIZE}).",
    )
    p.add_argument(
        "--probe-only", action="store_true", help="Stop after probe for query adjustment."
    )
    p.add_argument(
        "--skip-probe", action="store_true", help="Skip probe, go straight to full search."
    )

    # === Pipeline: acquire ===
    p = add_command(
        commands,
        "acquire",
        handle_acquire,
        help="End-to-end: queue -> auth -> download -> match -> manifest.",
    )
    p.add_argument("--topic", required=True, help="Topic slug.")
    p.add_argument("--profile", help="Browser profile path for authenticated download.")
    p.add_argument(
        "--browser-channel",
        choices=["chrome", "chromium"],
        default="chrome",
        help="Browser to use (default: chrome for real Chrome with cookies).",
    )
    p.add_argument(
        "--candidate-id", action="append", help="Approve specific candidate (repeatable)."
    )
    p.add_argument("--approved-by", default="user")
    p.add_argument("--queue-only", action="store_true", help="Only build the download queue.")
    p.add_argument(
        "--limit", type=int, default=None, help="Max PDFs to download this run (default: 20)."
    )
    p.add_argument(
        "--no-resolve-oa", action="store_true", help="Skip DOI->open-access mirror lookup."
    )
    p.add_argument(
        "--http-only",
        action="store_true",
        help="HTTP-only mode: skip browser transports entirely. Publisher URLs will fail but are logged for manual retrieval.",
    )
    p.add_argument(
        "--rebuild-queue",
        action="store_true",
        help="Force rebuild the download queue from screening (even if it already exists).",
    )
    p.add_argument(
        "--dry-run", action="store_true", help="Print the source plan per paper; download nothing."
    )

    # === Pipeline: ingest ===
    p = add_command(
        commands, "ingest", handle_ingest, help="On-demand PDF decomposition with cache reuse."
    )
    p.add_argument("--topic", required=True, help="Topic slug.")
    p.add_argument(
        "--paper", action="append", dest="paper_ids", help="Specific candidate ID (repeatable)."
    )
    p.add_argument(
        "--dry-run", action="store_true", help="Show what would be decomposed without doing it."
    )

    # === Agent support: packets ===
    p = add_command(
        commands,
        "packets",
        handle_packets,
        help="Re-split the ranked candidates into screening packets (no search).",
    )
    p.add_argument("--topic", required=True, help="Topic slug.")
    p.add_argument(
        "--size",
        type=int,
        default=DEFAULT_PACKET_SIZE,
        help=f"Candidates per packet (default: {DEFAULT_PACKET_SIZE}).",
    )

    # === Agent support: import-screening ===
    p = add_command(
        commands,
        "import-screening",
        handle_import_screening,
        help="Validate and merge agent-authored screening batches.",
    )
    p.add_argument("--topic", required=True, help="Topic slug.")
    p.add_argument(
        "--batch", action="append", required=True, help="Path to batch result JSONL (repeatable)."
    )

    # === Post-acquisition: read ===
    p = add_command(
        commands, "read", handle_read, help="Deep-read a paper with optional domain lens."
    )
    p.add_argument("--topic", required=True, help="Topic slug.")
    p.add_argument("--paper", required=True, help="Candidate ID to read.")
    p.add_argument("--lens", help="Domain lens name (e.g. power_electronics).")
    p.add_argument("--model", help="Model override for AI reading.")

    # === Post-acquisition: synthesize ===
    p = add_command(
        commands, "synthesize", handle_synthesize, help="Cross-paper synthesis from reading cards."
    )
    p.add_argument("--topic", required=True, help="Topic slug.")
    p.add_argument(
        "--paper", action="append", dest="paper_ids", help="Specific candidate IDs (repeatable)."
    )
    p.add_argument("--model", help="Model override.")

    # === Post-acquisition: export ===
    p = add_command(
        commands, "export", handle_export, help="Export paper cards to various formats."
    )
    p.add_argument("--topic", required=True, help="Topic slug.")
    p.add_argument("--format", default="markdown", choices=["markdown", "csv", "bibtex", "json"])
    p.add_argument(
        "--paper", action="append", dest="paper_ids", help="Specific candidate IDs (repeatable)."
    )

    # === Post-acquisition: stats ===
    p = add_command(commands, "stats", handle_stats, help="Summary statistics for the review.")
    p.add_argument("--topic", required=True, help="Topic slug.")
    p.add_argument("--plots", action="store_true", help="Generate matplotlib plots.")

    # === Zotero: sync ===
    p = add_command(
        commands,
        "zotero-sync",
        handle_zotero_sync,
        help="Batch sync papers to Zotero with registry maintenance.",
    )
    p.add_argument("--topic", required=True, help="Topic slug.")
    p.add_argument(
        "--collection", help="Override Zotero collection name (default: workspace slug)."
    )
    p.add_argument("--force", action="store_true", help="Re-sync even if already in registry.")

    # === Zotero: status ===
    p = add_command(
        commands,
        "zotero-status",
        handle_zotero_status,
        help="Show Zotero registry state for a workspace.",
    )
    p.add_argument("--topic", required=True, help="Topic slug.")

    # === Zotero: import workspace PDFs ===
    p = add_command(
        commands,
        "zotero-import",
        handle_zotero_import,
        help="Import workspace PDFs into the configured Zotero collection (DOI-deduped, registry-updated).",
    )
    p.add_argument("--topic", required=True, help="Topic slug.")
    p.add_argument(
        "--candidate-id",
        action="append",
        help="Import only this candidate's PDF (repeatable). Default: all workspace PDFs.",
    )
    p.add_argument("--dry-run", action="store_true", help="Show the dedupe/import plan only.")
    p.add_argument("--force", action="store_true", help="Re-import even if in the registry.")

    # === Zotero: maintenance ===
    p = add_command(
        commands,
        "zotero-maintain",
        handle_zotero_maintain,
        help="Enrich bare items (document/filename titles) and mirror PDFs into local storage.",
    )
    p.add_argument(
        "--topic", required=True, help="Topic slug (scopes to the workspace collection)."
    )
    p.add_argument(
        "--collection", help="Override Zotero collection name (default: workspace.toml)."
    )
    p.add_argument(
        "--all",
        dest="whole_library",
        action="store_true",
        help="Widen scope from registry items to the whole configured collection.",
    )
    p.add_argument("--dry-run", action="store_true", help="Plan only; no writes.")

    # === Utility: login ===
    p = add_command(
        commands,
        "login",
        handle_login,
        help="Open a publisher site in a browser for authentication.",
    )
    p.add_argument("--profile", default="ieee", help="Browser profile name.")
    p.add_argument("--url", default="https://ieeexplore.ieee.org/")
    p.add_argument(
        "--browser-channel",
        choices=sorted(SUPPORTED_BROWSER_CHANNELS),
        default=DEFAULT_BROWSER_CHANNEL,
    )
    p.add_argument("--completion", choices=sorted(COMPLETION_MODES), default="browser-close")
    p.add_argument(
        "--network-mode", choices=sorted(SUPPORTED_NETWORK_MODES), default=DEFAULT_NETWORK_MODE
    )

    # === Utility: repair ===
    p = add_command(
        commands,
        "repair",
        handle_repair,
        help="Migrate files from earlier versions once, then rebuild pipeline state "
        "(ledger, manifest, queue) from the files on disk.",
    )
    p.add_argument("--topic", required=True, help="Topic slug.")
    p.add_argument(
        "--dry-run", action="store_true", help="Report what would be done without making changes."
    )

    # === Single stages: probe one provider, dedupe-rank existing candidates ===
    p = add_command(
        commands,
        "probe",
        handle_probe,
        help="Probe a query file against one provider (one search stage on its own).",
    )
    p.add_argument("--queries", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--provider", default="openalex")
    p.add_argument("--query-id")

    p = add_command(
        commands,
        "dedupe-rank",
        handle_dedupe_rank,
        help="Deduplicate and rank candidate JSONL files (one search stage on its own).",
    )
    p.add_argument("--input", required=True, action="append")
    p.add_argument("--out", required=True)
