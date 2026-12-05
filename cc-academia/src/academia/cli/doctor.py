"""``academia doctor`` and ``academia db`` — is this installation usable, and where does it read/write?

The first thing a playbook runs. It answers the questions that otherwise get
guessed: which plugin root is active, whether the user has config overrides in
play, whether the database exists, and which optional extras are installed.
"""

from __future__ import annotations

import argparse
import sys

from academia import __version__
from academia.cli.common import add_command, add_common, add_task, report
from academia.core import environment, extras, log, paths
from academia.core.errors import EXIT_OK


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
        "extras": {name: extras.installed(name) for name in extras.MODULES},
        "s2_api_key": bool(environment.text("S2_API_KEY")),
        "openalex_api_key": bool(environment.text("OPENALEX_API_KEY")),
        "scopus_api_key": bool(environment.text("SCOPUS_API_KEY")),
    }


def run(args: argparse.Namespace) -> int:
    found = collect()
    if args.json:
        log.emit(found)
        return EXIT_OK

    log.info(f"cc-academia {found['version']} (python {found['python']})")
    log.info(f"  plugin root : {found['plugin_root']}")
    log.info(f"  knowledge   : {found['knowledge']}")
    log.info(f"  policy      : {found['policy']}")
    if found["config_dir_override"]:
        log.info(f"  override    : {found['config_dir_override']}")
    log.info(f"  lenses      : {found['lens_dir']}")
    log.info(f"  data root   : {found['data_root']}")
    state = "present" if found["database"]["exists"] else "not created"
    log.info(f"  database    : {found['database']['path']} ({state})")
    facts = found["facts"]
    how = "export on" if facts["enabled"] else "export off"
    where = facts["path"] or f"{facts['resting_path']} (local only)"
    log.info(f"  facts       : {where} ({how}, device '{facts['device']}')")
    if warning := paths.unpublished_facts_warning():
        log.warn(warning)
    extras = ", ".join(k for k, v in found["extras"].items() if v) or "none"
    log.info(f"  extras      : {extras}")
    if not found["facts"]["enabled"]:
        log.detail(
            "portable facts are not exported — invitations, verified ranks and "
            "addresses stay in the local store. These are real people's contact "
            "details, so carrying them elsewhere is deliberate: set "
            "ACADEMIA_FACTS_SYNC=1 and ACADEMIA_FACTS_DIR."
        )
    if not found["contact_email"]:
        log.warn("ACADEMIA_CONTACT is unset — OpenAlex/ORCID polite pools give lower rate limits.")
    if not found["s2_api_key"]:
        log.detail("S2_API_KEY unset — Semantic Scholar author endpoints stay disabled.")
    if not found["openalex_api_key"]:
        log.detail(
            "OPENALEX_API_KEY unset — OpenAlex allows about 100 requests a day, "
            "which one review can exhaust; a free key at openalex.org raises the "
            "daily limit to 10000 credits, about 1000 requests."
        )
    if not found["scopus_api_key"]:
        log.detail(
            "SCOPUS_API_KEY unset — Scopus stays unavailable. It is the only "
            "source here that states author position, so first-author counts "
            "cannot be produced without it. Everything else works."
        )
    return EXIT_OK


def run_db_init(args: argparse.Namespace) -> int:
    from academia.store import db as store_db

    path = store_db.initialize()
    report(args, {"database": str(path)}, f"database ready: {path}")
    return EXIT_OK


def run_db_stats(args: argparse.Namespace) -> int:
    from academia.store import db as store_db

    stats = store_db.table_counts()
    report(args, stats, "\n".join(f"  {table:<20} {count}" for table, count in stats.items()))
    return EXIT_OK


def run_db_vacuum(args: argparse.Namespace) -> int:
    from academia.store import db as store_db

    store_db.vacuum()
    report(args, {"vacuumed": True}, "vacuumed")
    return EXIT_OK


def register(sub) -> None:
    doctor = sub.add_parser(
        "doctor", help="Check the environment: paths, config, database, sources."
    )
    doctor.set_defaults(handler=run)
    add_common(doctor)

    commands = add_task(sub, "db", help="Manage the accumulating scholarly database.")
    add_command(commands, "init", run_db_init, help="Create the database and apply the schema.")
    add_command(commands, "stats", run_db_stats, help="Row counts per table.")
    add_command(commands, "vacuum", run_db_vacuum, help="Compact the database file.")
