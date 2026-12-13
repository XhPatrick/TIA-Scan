"""Compare two ssdb executables on original TIA projects, including scoped UI exports.

    python compare_tia.py --old released/ssdb.exe --new candidate/ssdb.exe project.ap14 project.ap21
"""

import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile


def cli(engine, *args):
    result = subprocess.run([engine, *args], capture_output=True, timeout=240)
    if result.returncode:
        raise RuntimeError(f"{args[0]} failed: {result.stderr.decode('utf-8', errors='replace')}")
    return result.stdout


def check_failed_block(engine, project, scope, block, expected_reason):
    """Verify a rejected block in a disposable single-block project selection."""
    strict = project.parent / "read.sqlite"
    number = block["db_number"]
    result = subprocess.run([engine, "read", project, strict, "--db", str(number)],
                            capture_output=True, encoding="utf-8", timeout=60)
    reason = result.stderr.strip().removeprefix("ssdb: ")
    assert result.returncode and not strict.exists(), (project, result.stderr)
    assert f'{block["db_name"]} [DB{number}]' in reason and expected_reason in reason, reason

    review = project.parent / "review-project.sqlite"
    cli(engine, "review-project", project, review, scope)
    catalog = json.loads(cli(engine, "catalog", review))
    failed, = catalog["blocks"]
    assert catalog["is_subset"] and failed["member_count"] == 0, catalog
    assert all(failed[k] == block[k] for k in ("plc", "db_number", "db_name", "optimized")), failed
    assert failed["unsupported_reason"] == reason, failed
    with closing(sqlite3.connect(review)) as db:
        assert db.execute("SELECT count(*) FROM blocks").fetchone() == (0,)
        assert db.execute("SELECT count(*) FROM leaves").fetchone() == (0,)
        assert db.execute("SELECT plc,db_number,reason FROM scan_failures").fetchall() == [
            (block["plc"], number, reason)]


def snapshot(file):
    with closing(sqlite3.connect(file)) as db:
        # A new empty metadata table marks snapshots that have already passed operand filtering.
        schema = list(db.execute("SELECT type,name,tbl_name,sql FROM sqlite_master "
                                 "WHERE NOT (type='table' AND name='db_operand_policy_v1') ORDER BY type,name"))
        result = {"schema": [(kind, name, table, sql.replace("\r\n", "\n") if sql else None)
                             for kind, name, table, sql in schema]}
        for kind, name, _, _ in schema:
            if kind == "table":
                digest = hashlib.sha256()
                count = 0
                for row in db.execute(f'SELECT * FROM "{name}" ORDER BY rowid'):
                    digest.update(json.dumps(row, ensure_ascii=True).encode() + b"\n")
                    count += 1
                result[name] = (count, digest.hexdigest())
        return result


def inspect(engine, project, folder):
    result = {cmd: json.loads(cli(engine, cmd, project)) for cmd in ("identify-project", "project-plcs", "scope")}
    all_db = folder / "all.sqlite"
    cli(engine, "read", project, all_db)
    result["read"] = snapshot(all_db)
    result["catalog"] = json.loads(cli(engine, "catalog", all_db))
    scope = folder / "selection.json"
    blocks = result["scope"]["blocks"]
    # Prefer a supported block so a successful scoped CSV contains real rows.
    selected = next((b for b in blocks if not b.get("unsupported_reason")), None)
    scope.write_text(json.dumps({"blocks": [selected] if selected else None,
                                 "standard_only": False}), encoding="utf-8")
    subset = folder / "selected.sqlite"
    cli(engine, "read-scope", project, subset, scope)
    result["read-scope"] = snapshot(subset)
    work = folder / "review.sqlite"
    cli(engine, "review-project", project, work, scope)
    output = folder / "review.csv"
    cli(engine, "review-file", work, output)
    result["review-file"] = hashlib.sha256(output.read_bytes()).hexdigest()
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--old", required=True, type=Path)
    parser.add_argument("--new", required=True, type=Path)
    parser.add_argument("projects", nargs="+", type=Path)
    args = parser.parse_args()
    for project in args.projects:
        with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second:
            old = inspect(args.old.resolve(), project.resolve(), Path(first))
            new = inspect(args.new.resolve(), project.resolve(), Path(second))
            differences = [key for key in old if old[key] != new[key]]
            if differences:
                raise AssertionError(f"{project.name}: changed {differences}")
            print(f"{project.name}: identical ({new['read']['leaves'][0]} members)")
