"""``academia doctor`` — is this installation usable, and where does it read/write?

The first thing a playbook runs. It answers the questions that otherwise get
guessed: which plugin root is active, whether the user has config overrides in
play, whether the database exists, and which optional extras are installed.
"""

from __future__ import annotations

import argparse
import importlib.util
import sys

from academia import __version__
from academia.core import environment, log, paths
from academia.core.errors import EXIT_OK

OPTIONAL_MODULES = {
    "ai": "litellm",
    "browser": "playwright",
    "pdf": "paper_pdf_ingest",
    "plot": "matplotlib",
    "embed": "numpy",
    "docx": "docx",
    "slides": "pptx",
}


def _installed(module: str) -> bool:
    return importlib.util.find_spec(module) is not None


def collect() -> dict:
    db = paths.database_path()
    export = paths.export_facts_dir()
    return {
        "version": __version__,
        "python": sys.version.split()[0],
        "plugin_root": str(paths.plugin_root()),
        "policy": str(paths.policy_file()),
        "knowledge": str(paths.knowledge_dir()),
        "config_dir_override": environment.text(paths.ENV_CONFIG_DIR) or None,
        "lens_dir": str(paths.lens_dir()),
        "data_root": str(paths.data_root()),
        "database": {"path": str(db), "exists": db.exists()},
        "facts": {
            "path": str(export) if export else None,
            "resting_path": str(paths.facts_dir()),
            "device": paths.device_id(),
            "shared_location": bool(environment.text(paths.ENV_FACTS_DIR)),
            "enabled": paths.facts_sync_enabled(),
        },
        "contact_email": paths.contact_email() or None,
        "extras": {name: _installed(mod) for name, mod in OPTIONAL_MODULES.items()},
        "s2_api_key": bool(environment.text("S2_API_KEY")),
        "openalex_api_key": bool(environment.text("OPENALEX_API_KEY")),
        "scopus_api_key": bool(environment.text("SCOPUS_API_KEY")),
    }


def run(args: argparse.Namespace) -> int:
    report = collect()
    if getattr(args, "json", False):
        log.emit(report)
        return EXIT_OK

    log.info(f"cc-academia {report['version']} (python {report['python']})")
    log.info(f"  plugin root : {report['plugin_root']}")
    log.info(f"  knowledge   : {report['knowledge']}")
    log.info(f"  policy      : {report['policy']}")
    if report["config_dir_override"]:
        log.info(f"  override    : {report['config_dir_override']}")
    log.info(f"  lenses      : {report['lens_dir']}")
    log.info(f"  data root   : {report['data_root']}")
    state = "present" if report["database"]["exists"] else "not created"
    log.info(f"  database    : {report['database']['path']} ({state})")
    facts = report["facts"]
    how = "export on" if facts["enabled"] else "export off"
    where = facts["path"] or f"{facts['resting_path']} (local only)"
    log.info(f"  facts       : {where} ({how}, device '{facts['device']}')")
    if facts["enabled"] and not facts["path"]:
        log.warn(
            "ACADEMIA_FACTS_SYNC is on but no data root was found above the "
            "working directory, so nothing is published. Name the folder with "
            "ACADEMIA_FACTS_DIR."
        )
    extras = ", ".join(k for k, v in report["extras"].items() if v) or "none"
    log.info(f"  extras      : {extras}")
    if not report["facts"]["enabled"]:
        log.detail(
            "portable facts are not exported — invitations, verified ranks and "
            "addresses stay in the local store. These are real people's contact "
            "details, so carrying them elsewhere is deliberate: set "
            "ACADEMIA_FACTS_SYNC=1 and ACADEMIA_FACTS_DIR."
        )
    if not report["contact_email"]:
        log.warn("ACADEMIA_CONTACT is unset — OpenAlex/ORCID polite pools give lower rate limits.")
    if not report["s2_api_key"]:
        log.detail("S2_API_KEY unset — Semantic Scholar author endpoints stay disabled.")
    if not report["openalex_api_key"]:
        log.detail(
            "OPENALEX_API_KEY unset — OpenAlex allows about 100 requests a day, "
            "which one review can exhaust; a free key at openalex.org raises the "
            "daily limit to 10000 credits, about 1000 requests."
        )
    if not report["scopus_api_key"]:
        log.detail(
            "SCOPUS_API_KEY unset — Scopus stays unavailable. It is the only "
            "source here that states author position, so first-author counts "
            "cannot be produced without it. Everything else works."
        )
    return EXIT_OK


def run_db(args: argparse.Namespace) -> int:
    from academia.store import db as store_db

    command = getattr(args, "db_command", None)
    if command == "init":
        path = store_db.initialize()
        log.info(f"database ready: {path}")
        return EXIT_OK
    if command == "stats":
        stats = store_db.table_counts()
        if getattr(args, "json", False):
            log.emit(stats)
        else:
            for table, count in stats.items():
                log.info(f"  {table:<20} {count}")
        return EXIT_OK
    if command == "vacuum":
        store_db.vacuum()
        log.info("vacuumed")
        return EXIT_OK

    log.error("usage: academia db {init,stats,vacuum}")
    return 2
