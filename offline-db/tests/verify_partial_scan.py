"""Verify desktop recovery and strict reads against mixed and empty TIA projects."""

import argparse
from contextlib import closing
import json
from pathlib import Path
from shutil import copyfile
import sqlite3
import subprocess
from tempfile import TemporaryDirectory

from verify_v20_compiler_db_visibility import offsets, u32


# Selected DB numbers and verified leaf counts from the individual reads.
CASES = {
    "Verbinder_Station_1.ap20": ({1}, {2}, 8),
    "数组例程.ap14": ({1, 2}, {3, 4}, 169),
    "Quizshow.ap20": (set(), {1}, 0),
    "zyad plc.ap17": ({1}, set(), 0),
    "物料分拣2.ap20": ({1, 3, 4, 5, 6, 7, 8, 9}, {2}, 29),
}


def damage_copy(project, folder):
    system = folder / "System"
    system.mkdir()
    source = project.parent / "System"
    local = copyfile(project, folder / project.name)
    index = offsets(copyfile(source / "PEData.idx", system / "PEData.idx").read_bytes())
    store = (source / "PEData.plf").read_bytes()
    if project.name == "Quizshow.ap20":
        start = index[0x22100B, 0x1495]
        pos = start + u32(store, start + 48) + 53
        assert u32(store, pos) == 0
        damaged = store[:pos] + b'\x02' + store[pos + 1:]
    else:
        # An invalid InOut use affects both consumers. A misaligned Int only
        # fails after the DB2 walk has yielded five valid Bool fields.
        key, old, new = {
            "物料分拣2.ap20": (0x3492, b'StdO="16"', b'StdO="15"'),
            "数组例程.ap14": (0x905, b'Section="InOut"', b'Section="Input"'),
            "Verbinder_Station_1.ap20": (0x1929, b'Path="52" ID="MsgTypeContainerEmpty"',
                                           b'Path="51" ID="MsgTypeContainerEmpty"'),
        }[project.name]
        start = index[0x22160C, key]
        pos = store.index(old, start, start + u32(store, start))
        damaged = store[:pos] + new + store[pos + len(old):]
    assert len(damaged) == len(store)
    (system / "PEData.plf").write_bytes(damaged)
    return local


def verify(engine, project, folder):
    good, failed, total = CASES[project.name]
    if failed:
        original = folder / "original.sqlite"
        subprocess.run([engine, "read", project, original], check=True, capture_output=True)
        with closing(sqlite3.connect(original)) as db:
            expected = {"物料分拣2.ap20": 38, "数组例程.ap14": 185, "Verbinder_Station_1.ap20": 12, "Quizshow.ap20": 0}
            assert db.execute("SELECT count(*) FROM members").fetchone()[0] == expected[project.name]
            assert {r[0] for r in db.execute("SELECT db_number FROM blocks")} == good | failed
            if project.name == "数组例程.ap14":
                for number in (3, 4):
                    assert db.execute("SELECT path,data_type,absolute_address FROM members "
                                      "WHERE db_number=? AND path LIKE 'a%'", (number,)).fetchall() == [
                                          ("a", 'Array[*] of "test"', None)]
            if project.name == "Verbinder_Station_1.ap20":
                assert {r[0] for r in db.execute("SELECT path FROM members WHERE db_number=2")} == {
                    "Anlage.NotAus_ein", "Anlage.NotAus_aktiv", "Anlage.Anlage_ein", "Anlage.Anlage_aktiv"}
        project = damage_copy(project, folder)
    spec = folder / "scope.json"
    work = folder / "review.sqlite"

    def run(*args):
        return subprocess.run([engine, *args], check=True, capture_output=True, encoding="utf-8").stdout

    def reject(output, *args):
        result = subprocess.run([engine, *args], capture_output=True)
        assert result.returncode == 1 and not output.exists(), result.stderr

    def catalog(path):
        return json.loads(run("catalog", path))

    def check(path, expected_failures):
        result = catalog(path)
        blocks = result["blocks"]
        assert {b["db_number"] for b in blocks if not b.get("unsupported_reason")} == good
        assert {b["db_number"] for b in blocks if b.get("unsupported_reason")} == expected_failures
        assert all(not b["member_count"] for b in blocks if b.get("unsupported_reason"))
        assert len(blocks) == len(good) + len(expected_failures)
        assert sum(b["member_count"] for b in blocks) == total
        with closing(sqlite3.connect(path)) as db:
            assert {r[0] for r in db.execute("SELECT db_number FROM blocks")} == good
            assert db.execute("SELECT count(*) FROM leaves").fetchone()[0] == total
            assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        return result

    spec.write_text(json.dumps(dict(standard_only=False, blocks=None)), encoding="utf-8")
    run("review-project", project, work, spec)
    result = check(work, failed)
    assert result["is_subset"] == bool(failed)
    if project.name == "物料分拣2.ap20":
        assert any("starts inside a byte" in b.get("unsupported_reason", "") for b in result["blocks"])
    saved = folder / "saved.sqlite"
    run("export", work, saved)
    assert check(saved, failed) == result
    reopened = folder / "reopened.sqlite"
    run("review-init", saved, reopened)
    assert check(reopened, failed) == result
    if failed:
        strict = folder / "strict.sqlite"
        reject(strict, "read", project, strict)
        reject(strict, "read-scope", project, strict, spec)
    if good and failed:
        chosen = [b for b in result["blocks"] if b["db_number"] in good]
        filtered = folder / "filtered.sqlite"
        spec.write_text(json.dumps(dict(plc=chosen[0]["plc"])), encoding="utf-8")
        run("review-export", work, filtered, spec)
        check(filtered, set())
        spec.write_text(json.dumps(dict(standard_only=False, blocks=chosen)), encoding="utf-8")
        selected = folder / "selected.sqlite"
        run("review-project", project, selected, spec)
        check(selected, set())
        assert run("list", work) == run("list", selected)
        # Invalid scope is a project-level error. Never publish a misleading subset.
        chosen[0]["db_name"] += "_renamed"
        spec.write_text(json.dumps(dict(standard_only=False, blocks=chosen)), encoding="utf-8")
        reject(strict, "review-project", project, strict, spec)
    print(f"{project.name}: {len(good)} verified DBs, {len(failed)} errors, {total} rows")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    parser.add_argument("--project", required=True, type=Path, action="append")
    args = parser.parse_args()
    for source in args.project:
        with TemporaryDirectory() as temp:
            verify(args.engine.resolve(), source.resolve(), Path(temp))
