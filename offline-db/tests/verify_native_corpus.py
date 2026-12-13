"""Cross-check the native project inventory, desktop scan and previously verified DBs.

The manifest is a CSV with a header and paths relative to --root in column one.
Keep output directories separate. Pass an earlier output as --previous to check
that previously verified blocks and their members have not changed.
"""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import csv
import json
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory

from check_snapshot_operands import check


def compare_blocks(db, prior, *, exact=False):
    db.execute("ATTACH DATABASE ? AS old", (prior.resolve().as_uri() + "?mode=ro",))
    missing = db.execute("""
        SELECT plc,db_number,db_name,optimized FROM old.blocks
        EXCEPT SELECT plc,db_number,db_name,optimized FROM main.blocks LIMIT 1
    """).fetchone()
    if missing:
        raise ValueError(f"Previously verified block missing or changed: {missing}")
    # Newly recognized DBs can change block IDs. Compare by PLC and number instead.
    old = "SELECT * FROM old.members"
    new = "SELECT * FROM main.members" if exact else """SELECT m.* FROM main.members m JOIN old.blocks b
              ON b.plc=m.plc AND b.db_number=m.db_number"""
    if exact and db.execute("SELECT (SELECT count(*) FROM main.blocks) != (SELECT count(*) FROM old.blocks)").fetchone()[0]:
        raise ValueError("Strict read and review disagree on DB count")
    if db.execute(f"SELECT (SELECT count(*) FROM ({new})) != (SELECT count(*) FROM old.members)").fetchone()[0]:
        raise ValueError("Member count changed")
    for left, right in ((old, new), (new, old)):
        diff = db.execute(f"{left} EXCEPT {right} LIMIT 1").fetchone()
        if diff:
            raise ValueError(f"Member changed: {diff}")


def scan(args, item):
    index, relative = item
    project = args.root / relative
    target = args.output / f"{index}.sqlite"
    prior = args.previous / target.name if args.previous else None
    result = {"index": index, "project": relative}

    def run(*params):
        return subprocess.run([args.engine, *params], capture_output=True, encoding="utf-8", timeout=240)

    def read_json(*params):
        proc = run(*params)
        if proc.returncode:
            raise RuntimeError(proc.stderr.strip())
        return json.loads(proc.stdout)

    def header(b):
        return b["plc"], b["db_number"], b["db_name"], b["optimized"]

    try:
        if not project.is_file():
            raise FileNotFoundError(project)
        scope = run("scope", project)
        proc = run("review-project", project, target, args.output / "scope.json")
        if scope.returncode:
            if scope.returncode != 1 or proc.returncode != 1 or scope.stdout or target.exists() or prior and prior.exists():
                raise ValueError(f"Inventory and scan disagree or regressed: {scope.stderr} {proc.stderr}")
            return dict(result, status="inventory-error", error=scope.stderr.strip())
        if proc.returncode:
            raise RuntimeError(proc.stderr.strip())
        expected = json.loads(scope.stdout)["blocks"]
        catalog = read_json("catalog", target)
        actual = catalog["blocks"]
        if sorted(map(header, expected)) != sorted(map(header, actual)):
            raise ValueError("Scan did not account for the complete project inventory")
        errors = [b for b in actual if b.get("unsupported_reason")]
        good = [b for b in actual if not b.get("unsupported_reason")]
        if errors and (not catalog["is_subset"] or any(b["member_count"] for b in errors)):
            raise ValueError("Incomplete result marked complete or exposing unverified members")
        counts = check(target)
        with closing(sqlite3.connect(target.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            blocks = db.execute("SELECT plc,db_number,db_name,optimized FROM blocks").fetchall()
            if sorted(blocks) != sorted(map(header, good)):
                raise ValueError("Stored blocks differ from verified catalog entries")
            if db.execute("SELECT count(*) FROM review_rows").fetchone()[0] != counts.total():
                raise ValueError("Review table differs from the member list")
            if prior and prior.exists():
                compare_blocks(db, prior)
                result["compared"] = True
        status = "partial" if good and errors else "failed" if errors else "full" if good else "no-db"
        with TemporaryDirectory(dir=args.output) as folder:
            strict = Path(folder) / "read.sqlite"
            read = run("read", project, strict)
            if status == "full":
                if read.returncode or not strict.is_file():
                    raise ValueError(f"Strict read of verified project failed: {read.stderr}")
                with closing(sqlite3.connect(target.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                    compare_blocks(db, strict, exact=True)
            elif read.returncode != 1 or strict.exists():
                raise ValueError("Strict read published an incomplete snapshot")
            elif errors and not any(b["unsupported_reason"] in read.stderr for b in errors):
                raise ValueError(f"Strict read failed outside the reported DBs: {read.stderr}")
        return dict(result, status=status, verified=len(good), issues=errors, counts=dict(counts))
    except (OSError, ValueError, KeyError, RuntimeError, sqlite3.Error, subprocess.TimeoutExpired) as exc:
        return dict(result, status="regression", error=str(exc))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    with args.manifest.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.reader(stream)
        next(rows)
        files = [r[0] for r in rows if r]
    if not files or len(set(files)) != len(files):
        parser.error("Expected a nonempty manifest of distinct projects")
    if args.previous:
        previous = [json.loads(line) for line in (args.previous / "results.jsonl").read_text(encoding="utf-8").splitlines()]
        if [r["project"] for r in previous] != files:
            parser.error("The previous run must use the same project order")
        for r in previous:
            if r.get("verified") and not (args.previous / f"{r['index']}.sqlite").is_file():
                parser.error(f"Missing prior snapshot for {r['project']}")
    args.output.mkdir(parents=True)
    (args.output / "scope.json").write_text('{"blocks":null,"standard_only":false}', encoding="utf-8")
    summary = Counter()
    with (args.output / "results.jsonl").open("w", encoding="utf-8") as stream, ThreadPoolExecutor(args.workers) as pool:
        for i, result in enumerate(pool.map(lambda item: scan(args, item), enumerate(files)), 1):
            summary[result["status"]] += 1
            print(json.dumps(result, ensure_ascii=False), file=stream, flush=True)
            if result["status"] == "regression":
                print(result, flush=True)
            if i % 100 == 0 or i == len(files):
                print(i, dict(summary), flush=True)
    return int(summary["regression"] > 0)


if __name__ == "__main__":
    raise SystemExit(main())
