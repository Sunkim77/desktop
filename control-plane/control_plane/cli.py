"""Command-line entry point: drive a run to completion with the local worker.

Usage:
    control-plane run RUN_ID [--worker-id ID] [--limit N]
    control-plane create PATH_TO_SPEC.json
"""

from __future__ import annotations

import argparse
import json
import sys

from .factory import build_control_plane
from .service import NotFoundError
from .worker import run_worker


def _cmd_create(args: argparse.Namespace) -> int:
    plane = build_control_plane()
    with open(args.spec_path, "r", encoding="utf-8") as handle:
        spec = json.load(handle)
    run = plane.create_run(spec)
    print(json.dumps({"run_id": run.id, "status": run.status}, indent=2))
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    plane = build_control_plane()
    try:
        report = run_worker(
            plane,
            args.run_id,
            worker_id=args.worker_id,
            lease_limit=args.limit,
        )
    except NotFoundError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(
        json.dumps(
            {
                "run_status": report.run_status,
                "completed": report.completed,
                "failed": report.failed,
                "iterations": report.iterations,
            },
            indent=2,
        )
    )
    return 0 if report.run_status == "succeeded" else 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="control-plane")
    sub = parser.add_subparsers(dest="command", required=True)

    p_create = sub.add_parser("create", help="create a run from a spec file")
    p_create.add_argument("spec_path", help="path to a graph spec JSON file")
    p_create.set_defaults(func=_cmd_create)

    p_run = sub.add_parser("run", help="drive a run to completion locally")
    p_run.add_argument("run_id", help="the run id to execute")
    p_run.add_argument("--worker-id", default="worker-local")
    p_run.add_argument("--limit", type=int, default=16, help="lease batch size")
    p_run.set_defaults(func=_cmd_run)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
