"""Command line: `python -m documind process FILE`, `eval run ...`, and for stage 1.6
`worker`, `api` and `admin migrate`.

Exit codes say whether processing worked, never what was decided (the decision is in the JSON):
0 processed, 2 input rejected, 3 OCR needed but no engine, 1 anything unexpected (a bug).
Design: docs/PHASE1_COMPLETION_DESIGN.md.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

from documind.extraction.extract import ExtractionSettings
from documind.pipeline.process import EngineUnavailable, InputRejected, LazyEngine, process_file
from documind.sandbox import InProcess, Sandbox

EXIT_OK, EXIT_BUG, EXIT_REJECTED, EXIT_NO_ENGINE = 0, 1, 2, 3


# Evaluation uses a fixed "today", so a report does not change with the calendar: the date rule
# R-DATE-001 (no future dates) depends on it. bench-v0's dates end in December 2026.
EVAL_TODAY = "2026-12-31"


def settings_from(args: argparse.Namespace) -> ExtractionSettings:
    return ExtractionSettings(
        date_order=args.date_order,
        decimal_hint=args.decimal,
        tagger_path=args.tagger,
        tagger_mode=args.tagger_mode if args.tagger else "off",
        line_items_required=not args.items_optional,
        today=dt.date.fromisoformat(args.today) if args.today else None,
        llm_mode=args.llm,
        proposers=tuple(args.proposer),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="documind")
    commands = parser.add_subparsers(dest="command", required=True)

    process = commands.add_parser("process", help="extract one file to JSON")
    process.add_argument("file", type=Path)
    process.add_argument("--out", type=Path, help="write the JSON here instead of stdout")
    _add_settings(process)

    evaluate = commands.add_parser("eval", help="evaluation harness")
    eval_commands = evaluate.add_subparsers(dest="eval_command", required=True)
    run = eval_commands.add_parser("run", help="run a manifest and write a report")
    run.add_argument("--manifest", type=Path, required=True)
    run.add_argument("--out", type=Path, required=True, help="report path without extension")
    run.add_argument("--final", action="store_true", help="required for the test split")
    run.add_argument("--workers", type=int, default=3)
    run.add_argument(
        "--supplier-memory",
        action="store_true",
        help="ADR-0064: replay a supplier memory in manifest order (one file at a time)",
    )
    _add_settings(run, today=EVAL_TODAY)

    worker = commands.add_parser("worker", help="run a job worker (stage 1.6)")
    worker.add_argument("--concurrency", type=int, default=1)
    api = commands.add_parser("api", help="run the HTTP API (stage 1.6)")
    api.add_argument("--host", default="127.0.0.1")
    api.add_argument("--port", type=int, default=8077)
    begin = commands.add_parser("start", help="start DocuMind on this computer (ADR-0077)")
    choice = begin.add_mutually_exclusive_group()
    choice.add_argument(
        "--lite",
        dest="mode",
        action="store_const",
        const="lite",
        help="without the local LLM (a new installation's default)",
    )
    choice.add_argument(
        "--full", dest="mode", action="store_const", const="full", help="with the local LLM"
    )
    begin.add_argument("--build", action="store_true", help="build the current code first")
    commands.add_parser("doctor", help="what is wrong with it, and how to fix it")
    load = commands.add_parser("import", help="upload every PDF, JPEG and PNG in a folder")
    load.add_argument("folder", type=Path)
    load.add_argument("--url", help="default: this computer's installation")
    admin = commands.add_parser("admin", help="administration")
    admin_commands = admin.add_subparsers(dest="admin_command", required=True)
    admin_commands.add_parser("migrate", help="Alembic upgrade + the queue schema")
    export = admin_commands.add_parser(
        "export-corrections", help="approved reviews as JSONL (training data, Phase 5)"
    )
    export.add_argument("--out", type=Path, required=True)
    check = admin_commands.add_parser("fsck", help="database and blob store agree? (Stage 4.3)")
    check.add_argument("--repair", action="store_true", help="remove orphans, fail stuck jobs")
    purge = admin_commands.add_parser("purge", help="delete documents older than N days")
    purge.add_argument("--older-than", type=int, required=True, metavar="DAYS")
    again = admin_commands.add_parser(
        "reprocess", help="queue new extractions with the current settings (after a change)"
    )
    again.add_argument("document_ids", nargs="*", help="default: every document")
    retry = admin_commands.add_parser(
        "requeue", help="run extractions again that failed or lost their job"
    )
    retry.add_argument("extraction_ids", nargs="*", help="default: every one")
    admin_commands.add_parser("status", help="worker, queue and database, in one look")
    admin_commands.add_parser("learning-report", help="accuracy and review effort so far")
    bench = admin_commands.add_parser(
        "export-benchmark", help="approved documents as test data for `eval run`"
    )
    bench.add_argument("--out", type=Path, required=True)
    users = admin_commands.add_parser("user", help="accounts (Stage 6.4)")
    user_commands = users.add_subparsers(dest="user_command", required=True)
    add = user_commands.add_parser("add", help="add a user; the password is asked for")
    add.add_argument("username")
    add.add_argument("--role", choices=("reviewer", "admin"), default="reviewer")
    add.add_argument("--password-stdin", action="store_true", help="read it from stdin instead")
    passwd = user_commands.add_parser("passwd", help="set a new password (ends their sessions)")
    passwd.add_argument("username")
    passwd.add_argument("--password-stdin", action="store_true")
    for name, text in (("disable", "disable (ends their sessions)"), ("enable", "enable again")):
        user_commands.add_parser(name, help=text).add_argument("username")
    user_commands.add_parser("list", help="every user, role and state")
    remove = admin_commands.add_parser("delete", help="delete one document completely")
    remove.add_argument("document_id")
    remove.add_argument("--by", required=True)
    remove.add_argument("--reason")

    args = parser.parse_args(argv)
    if args.command == "process":
        return _process(args)
    if args.command in ("start", "doctor"):
        from documind import launch

        if args.command == "doctor":
            return launch.main("doctor")
        return launch.main("start", args.mode, args.build)
    if args.command == "import":
        return _import(args)
    if args.command == "worker":
        from documind.jobs.tasks import run_worker
        from documind.logs import configure

        configure()
        run_worker(args.concurrency)
        return EXIT_OK
    if args.command == "api":
        import uvicorn

        from documind.logs import configure

        configure()
        # log_config=None: uvicorn keeps the JSON, redacted logging configured above.
        uvicorn.run(
            "documind.api.app:create_app",
            factory=True,
            host=args.host,
            port=args.port,
            log_config=None,
        )
        return EXIT_OK
    if args.command == "admin":
        from documind.config import AppConfig

        config = AppConfig.from_env()
        if args.admin_command in ("fsck", "purge", "delete"):
            import uuid

            from documind.storage import lifecycle
            from documind.storage.blobs import BlobStore

            blobs = BlobStore(config.blob_dir)
            if args.admin_command == "fsck":
                report = lifecycle.fsck(config.database_url, blobs, repair=args.repair)
                print(json.dumps(report.to_dict(), indent=1))
                return EXIT_OK if report.clean else EXIT_REJECTED
            if args.admin_command == "purge":
                deleted = lifecycle.purge_older_than(config.database_url, blobs, args.older_than)
                print(json.dumps({"deleted": [d.__dict__ for d in deleted]}))
                return EXIT_OK
            deleted = lifecycle.delete_document(
                config.database_url, blobs, uuid.UUID(args.document_id), args.by, args.reason
            )
            print(json.dumps({"deleted": deleted.__dict__ if deleted else None}))
            return EXIT_OK if deleted else EXIT_REJECTED
        if args.admin_command == "reprocess":
            import uuid

            from documind.jobs.tasks import reprocess

            ids = [uuid.UUID(i) for i in args.document_ids] or None
            print(json.dumps(reprocess(config, ids)))
            return EXIT_OK
        if args.admin_command == "requeue":
            import uuid

            from documind.jobs.tasks import requeue

            ids = [uuid.UUID(i) for i in args.extraction_ids] or None
            print(json.dumps(requeue(config, ids)))
            return EXIT_OK
        if args.admin_command == "status":
            from documind.storage.lifecycle import status

            print(json.dumps(status(config.database_url)))
            return EXIT_OK
        if args.admin_command in ("learning-report", "export-benchmark"):
            from documind import learning
            from documind.storage.blobs import BlobStore

            print(
                json.dumps(
                    learning.report(config.database_url)
                    if args.admin_command == "learning-report"
                    else learning.export_benchmark(
                        config.database_url, BlobStore(config.blob_dir), args.out
                    ),
                    indent=1,
                )
            )
            return EXIT_OK
        if args.admin_command == "user":
            return _user_command(args, config.database_url)
        if args.admin_command == "export-corrections":
            from documind.review import export_corrections

            count = export_corrections(config.database_url, args.out)
            print(json.dumps({"exported": count, "out": str(args.out)}))
            return EXIT_OK
        from documind.storage.migrate import migrate

        print(json.dumps(migrate(config.database_url)))
        return EXIT_OK
    return _eval_run(args)


def _import(args: argparse.Namespace) -> int:
    from documind import importer, launch

    if not args.folder.is_dir():
        print(f"no such folder: {args.folder}", file=sys.stderr)
        return EXIT_REJECTED
    try:
        if args.url:  # another server: its key comes from the environment, never this one's
            import os

            url, key, ca = args.url, os.environ.get("DOCUMIND_API_KEY"), None
        else:
            root = launch.find_root()
            url, key = launch.URL, importer.key_from(root / launch.ENV_FILE)
            ca = root / "var" / "caddy-root.crt"
            ca = ca if ca.is_file() else None
        report = importer.import_folder(args.folder, importer.uploader(url, key, ca))
    except (importer.ImportFailed, launch.CannotStart) as e:
        print(e, file=sys.stderr)
        return EXIT_REJECTED
    print(json.dumps(report, indent=1, ensure_ascii=False))
    return EXIT_REJECTED if report["refused"] else EXIT_OK


def _user_command(args: argparse.Namespace, url: str) -> int:
    from documind import accounts

    def password() -> str:
        if args.password_stdin:
            return sys.stdin.readline().rstrip("\r\n")
        import getpass

        first = getpass.getpass("Password: ")
        if first != getpass.getpass("Again: "):
            raise accounts.AccountError("the two passwords differ")
        return first

    try:
        if args.user_command == "list":
            print(json.dumps(accounts.list_users(url), indent=1))
        elif args.user_command == "add":
            accounts.add_user(url, args.username, password(), args.role)
        elif args.user_command == "passwd":
            accounts.set_password(url, args.username, password())
        else:
            accounts.set_disabled(url, args.username, args.user_command == "disable")
    except accounts.AccountError as e:
        print(f"refused: {e}", file=sys.stderr)
        return EXIT_REJECTED
    if args.user_command != "list":
        print(json.dumps({"user": args.username.strip().lower(), "done": args.user_command}))
    return EXIT_OK


def _add_settings(parser: argparse.ArgumentParser, today: str | None = None) -> None:
    parser.add_argument("--date-order", choices=("DMY", "MDY"), default=None)
    parser.add_argument("--tagger", default=None, help="Phase 5: a trained tagger directory")
    parser.add_argument("--tagger-mode", choices=("off", "fill", "check"), default="off")
    parser.add_argument(
        "--decimal",
        choices=(".", ",", "none"),
        default=None,
        help='the amounts\' decimal mark; "none" for a currency with no cents (rupiah, yen)',
    )
    parser.add_argument(
        "--today", default=today, help="ISO date for the date rules (default: the real date)"
    )
    parser.add_argument(
        "--items-optional", action="store_true", help="unverified line items do not block"
    )
    parser.add_argument("--no-reread", action="store_true", help="photos: skip item re-reading")
    parser.add_argument(
        "--llm",
        choices=("off", "fill", "check"),
        default="off",
        help="the small local LLM (needs DOCUMIND_LLM_URL): fill fields the rules missed",
    )
    parser.add_argument(
        "--proposer",
        action="append",
        default=[],
        metavar="NAME:MODE",
        help='a model that proposes values, in order: "tagger:fill", "llm:check" (repeatable)',
    )
    parser.add_argument(
        "--no-sandbox",
        action="store_true",
        help="parse the file in this process, without the sandbox's limits (faster for one file)",
    )


def _process(args: argparse.Namespace) -> int:
    engine = LazyEngine()
    sandbox = InProcess() if args.no_sandbox else Sandbox()
    try:
        result = process_file(
            args.file,
            settings=settings_from(args),
            engine=engine,
            reread=not args.no_reread,
            sandbox=sandbox,
        )
    except InputRejected as e:
        _emit({"error": {"code": e.code, "message": str(e)}}, args.out)
        return EXIT_REJECTED
    except EngineUnavailable as e:
        _emit({"error": {"code": "ocr_engine_unavailable", "message": str(e)}}, args.out)
        return EXIT_NO_ENGINE
    finally:
        engine.close()
        sandbox.close()
    _emit(result.to_dict(args.file.name), args.out)
    return EXIT_OK


def _eval_run(args: argparse.Namespace) -> int:
    from documind.evaluation.harness import SplitRefused, run_manifest

    try:
        report = run_manifest(
            args.manifest,
            settings_from(args),
            out=args.out,
            final=args.final,
            workers=args.workers,
            reread=not args.no_reread,
            isolate=not args.no_sandbox,
            memory=_memory(args),
        )
    except SplitRefused as e:
        print(f"refused: {e}", file=sys.stderr)
        return EXIT_REJECTED
    except EngineUnavailable as e:
        print(str(e), file=sys.stderr)
        return EXIT_NO_ENGINE
    print(report.summary_markdown())
    return EXIT_OK


def _memory(args: argparse.Namespace):
    if not args.supplier_memory:
        return None
    from documind.suppliers import InMemorySuppliers

    return InMemorySuppliers()


def _emit(payload: dict, out: Path | None) -> None:
    text = json.dumps(payload, indent=2, ensure_ascii=False)
    if out is None:
        sys.stdout.write(text + "\n")
    else:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
