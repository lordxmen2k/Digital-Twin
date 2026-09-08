"""CLI for backup / restore / status (v5.3.0).

The butler ships a thin CLI for the same operations as
the HTTP API. Use this from cron for scheduled backups.

Usage:
    python3 -m cli.backup
        Run a backup. The output dir defaults to
        $BUTLER_BACKUP_DIR or ~/.butler/backups.
    python3 -m cli.backup status
        Print the current backup status.
    python3 -m cli.backup list
        List all archives.
    python3 -m cli.backup restore <archive_id>
        Dry-run restore from an archive. Refuses to actually
        run unless you pass --yes-i-mean-it.
    python3 -m cli.backup restore <archive_id> --yes-i-mean-it
        Actually run the restore.
    python3 -m cli.backup prune
        Apply the retention policy.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path


def _output_dir_from_args(args: argparse.Namespace) -> Path:
    if args.output_dir:
        return Path(args.output_dir)
    raw = os.environ.get("BUTLER_BACKUP_DIR", "")
    if raw:
        return Path(raw)
    return Path.home() / ".butler" / "backups"


def _print_json(data) -> None:
    print(json.dumps(data, indent=2, default=str))


def cmd_backup(args: argparse.Namespace) -> int:
    from app.services.backup import backup as run_backup, BackupError
    db_url = os.environ.get("DATABASE_URL", "")
    if not db_url:
        print("ERROR: DATABASE_URL is not set.", file=sys.stderr)
        return 1
    out_dir = _output_dir_from_args(args)
    butler_version = os.environ.get("BUTLER_VERSION", "5.3.0")
    try:
        meta = run_backup(
            output_dir=out_dir,
            database_url=db_url,
            butler_version=butler_version,
            note=args.note or "",
        )
    except BackupError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    _print_json({
        "archive_id": meta.archive_id,
        "size_bytes": meta.size_bytes,
        "plaintext_size_bytes": meta.plaintext_size_bytes,
        "tables": list(meta.tables),
        "pg_dump_version": meta.pg_dump_version,
        "created_at": meta.created_at,
    })
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    from app.services.backup import backup_status
    out_dir = _output_dir_from_args(args)
    s = backup_status(out_dir)
    _print_json({
        "last_backup": (
            {
                "archive_id": s.last_backup.archive_id,
                "created_at": s.last_backup.created_at,
                "size_bytes": s.last_backup.size_bytes,
                "tables": list(s.last_backup.tables),
                "pg_dump_version": s.last_backup.pg_dump_version,
                "note": s.last_backup.note,
            }
            if s.last_backup else None
        ),
        "archive_count": s.archive_count,
        "total_size_bytes": s.total_size_bytes,
        "retention": s.retention,
    })
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    from app.services.backup import _read_manifest
    out_dir = _output_dir_from_args(args)
    manifest = _read_manifest(out_dir)
    _print_json({"archives": manifest.get("archives", [])})
    return 0


def cmd_restore(args: argparse.Namespace) -> int:
    from app.services.backup import (
        restore as run_restore,
        BackupNotFoundError,
        BackupDecryptionError,
        BackupIntegrityError,
        RestoreRefusedError,
        RestoreError,
    )
    out_dir = _output_dir_from_args(args)
    archive_path = out_dir / f"backup-{args.archive_id}.json"
    target_url = args.target_url or os.environ.get("DATABASE_URL", "")
    if not target_url:
        print("ERROR: No target database URL. Pass --target-url "
              "or set DATABASE_URL.", file=sys.stderr)
        return 1
    try:
        summary = run_restore(
            archive_path=archive_path,
            target_database_url=target_url,
            confirm=args.yes_i_mean_it,
            dry_run=not args.yes_i_mean_it,
        )
    except BackupNotFoundError:
        print(f"ERROR: Archive {args.archive_id!r} not found in {out_dir}",
              file=sys.stderr)
        return 1
    except BackupDecryptionError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    except BackupIntegrityError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    except RestoreRefusedError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    except RestoreError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    _print_json(summary)
    if summary.get("action") == "dry_run":
        print("\nThis was a dry run. Pass --yes-i-mean-it to actually "
              "restore.", file=sys.stderr)
    return 0


def cmd_prune(args: argparse.Namespace) -> int:
    from app.services.backup import prune_old_backups
    out_dir = _output_dir_from_args(args)
    deleted = prune_old_backups(out_dir)
    _print_json({"deleted": deleted, "deleted_count": len(deleted)})
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="butler-backup",
        description=(
            "Backup / restore / status for the butler's Postgres data. "
            "v5.3.0+"
        ),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # backup
    p_backup = subparsers.add_parser("backup", help="Run a backup")
    p_backup.add_argument(
        "--output-dir", type=str, default=None,
        help="Directory to write the archive to. "
             "Defaults to $BUTLER_BACKUP_DIR or ~/.butler/backups."
    )
    p_backup.add_argument(
        "--note", type=str, default="",
        help="Optional note (e.g. 'before schema change')."
    )
    p_backup.set_defaults(func=cmd_backup)

    # status
    p_status = subparsers.add_parser("status", help="Backup status")
    p_status.add_argument("--output-dir", type=str, default=None)
    p_status.set_defaults(func=cmd_status)

    # list
    p_list = subparsers.add_parser("list", help="List all archives")
    p_list.add_argument("--output-dir", type=str, default=None)
    p_list.set_defaults(func=cmd_list)

    # restore
    p_restore = subparsers.add_parser(
        "restore", help="Restore from an archive (dry-run by default)"
    )
    p_restore.add_argument("archive_id", type=str, help="The archive ID")
    p_restore.add_argument(
        "--output-dir", type=str, default=None,
    )
    p_restore.add_argument(
        "--target-url", type=str, default=None,
        help="The target Postgres URL. Defaults to $DATABASE_URL."
    )
    p_restore.add_argument(
        "--yes-i-mean-it", action="store_true",
        help="Actually run the restore (default is dry-run)."
    )
    p_restore.set_defaults(func=cmd_restore)

    # prune
    p_prune = subparsers.add_parser("prune", help="Apply the retention policy")
    p_prune.add_argument("--output-dir", type=str, default=None)
    p_prune.set_defaults(func=cmd_prune)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
