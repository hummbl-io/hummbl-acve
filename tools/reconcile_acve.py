"""Read pinned local Git objects and emit a reconciliation report to stdout.

No network, probes, source writes, scheduler changes, or publication. Requires
Git and Python 3.11+. Exit 0=review checks passed, 1=review holds, 2=input error.
Even exit 0 is NOT migration approval, deployment matching, or a safety claim.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from reconciliation import ReconciliationError, SourceRecord, reconcile, strict_json


def git_bytes(root: Path, *args: str) -> bytes:
    try:
        return subprocess.run(["git", "-C", str(root), *args], check=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=30).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise ReconciliationError("unable to read pinned local Git objects") from exc


def snapshot(root: Path, revision: str, dialect: str):
    if dialect not in ("fleet", "upstream"):
        raise ReconciliationError("unsupported source dialect")
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ReconciliationError("pin a full lowercase 40-character commit SHA")
    if git_bytes(root, "cat-file", "-t", revision).strip() != b"commit":
        raise ReconciliationError("source revision must identify a commit")
    if dialect == "upstream":
        source, schema_path, prefix = "hummbl-dev/acve", "schemas/agent-vulnerability.schema.json", "records/"
    else:
        source = "hummbl-io/agents:docs/schemas/acve"
        schema_path, prefix = "docs/schemas/acve/acve-record.schema.json", "docs/schemas/acve/records/"
    schema_raw = git_bytes(root, "show", revision + ":" + schema_path)
    schema = strict_json(schema_raw)
    if not isinstance(schema, dict):
        raise ReconciliationError("schema must be an object")
    paths = git_bytes(root, "ls-tree", "-r", "--name-only", revision, "--", prefix).decode().splitlines()
    paths = sorted(path for path in paths if re.fullmatch(re.escape(prefix) + r"ACVE-\d{4}-\d{4,}\.json", path))
    if not paths:
        raise ReconciliationError("no source records found")
    records = [SourceRecord(source, revision, path, dialect,
                            git_bytes(root, "show", revision + ":" + path)) for path in paths]
    return records, schema, {"source": source, "revision": revision,
                             "schema_path": schema_path,
                             "schema_bytes_sha256": hashlib.sha256(schema_raw).hexdigest()}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream-root", type=Path, required=True)
    parser.add_argument("--upstream-ref", required=True)
    parser.add_argument("--fleet-root", type=Path, required=True)
    parser.add_argument("--fleet-ref", required=True)
    parser.add_argument("--check-composition", action="store_true",
                        help="check lossless draft imports in memory; never emit native payloads")
    args = parser.parse_args(argv)
    try:
        upstream, upstream_schema, upstream_meta = snapshot(args.upstream_root, args.upstream_ref, "upstream")
        fleet, fleet_schema, fleet_meta = snapshot(args.fleet_root, args.fleet_ref, "fleet")
        result = reconcile(upstream + fleet, {"upstream": upstream_schema, "fleet": fleet_schema})
        result["sources"] = [upstream_meta, fleet_meta]
        if args.check_composition:
            from composition import VERSION, import_records, restore_record
            schemas = {"upstream": upstream_schema, "fleet": fleet_schema}
            originals = upstream + fleet
            envelopes = import_records(originals, schemas)
            checks = []
            for original, envelope in zip(originals, envelopes):
                restored = restore_record(envelope, schemas[original.dialect])
                if restored != original:
                    raise ReconciliationError("lossless import roundtrip failed")
                checks.append({"identity": original.source + "::" + envelope["identity"]["id"],
                               "schema_and_source_binding": "pass", "exact_byte_roundtrip": True})
            result["composition_import"] = {"profile": VERSION, "records": checks,
                                             "native_payloads_emitted": False}
    except (ReconciliationError, KeyError, TypeError, RecursionError) as exc:
        print(json.dumps({"status": "error", "error": str(exc), "ready_for_cutover": False}))
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return 1 if result["id_collisions"] or result["issues"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
