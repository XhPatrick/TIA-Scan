"""Verify source attribution, strict rejection and confirmed desktop reads on original archives."""

import argparse
import csv
import json
from pathlib import Path, PurePosixPath
from shutil import copyfileobj
import sqlite3
import struct
from contextlib import closing
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile
from xml.etree import ElementTree

from check_native_catalog import native_inventory

# Counts from the named original archives. The underlying System stores are never rewritten.
ARCHIVES = {
    "Water Control.zap17": ("Filling Tank_V17", {3: 16, 5: 1, 6: 16}),
    "Bedienpult_0.zap20": ("FB_Bedienpult", {1: 8, 2: 10}),
    "Beleuchtungsanlage_0.zap20": ("Beleuchtungsanlage_v1", {1: 8}),
    "Beleuchtungsanlage_1.zap20": ("Beleuchtungsanlage_v2", {1: 8}),
}


def extract(archive, work):
    # Use only the entry and its sibling database, never files from a different project.
    with ZipFile(archive) as source:
        members = [(PurePosixPath(m.filename.replace("\\", "/")), m) for m in source.infolist()]
        entry, = [p for p, _ in members if p.suffix.lower() == "." + archive.suffix[2:].lower()]
        (work / "System").mkdir()
        for name in (entry.name, "System/PEData.idx", "System/PEData.plf"):
            item, = [m for p, m in members if p == entry.parent / name]
            with source.open(item) as raw, (work / name).open("wb") as target:
                copyfileobj(raw, target)
        return work / entry.name


def invoke(engine, *args, reject=None):
    result = subprocess.run([engine, *args], capture_output=True, encoding="utf-8", timeout=90)
    if reject:
        assert result.returncode == 1 and reject in result.stderr and not result.stdout, (args, result)
    else:
        assert result.returncode == 0, (args, result.stderr)
    return result.stdout


def verify(engine, archive, work):
    db_name, sizes = ARCHIVES[archive.name]
    project = extract(archive, work)
    entry_name = ElementTree.parse(project).getroot().get("Name")
    identity = json.loads(invoke(engine, "identify-project", project))
    duplicate = work / ("alternate" + project.suffix)
    duplicate.write_bytes(project.read_bytes())
    invoke(engine, "identify-project", work, reject="多个工程入口")
    assert json.loads(invoke(engine, "identify-project", project)) == identity
    duplicate.unlink()
    difference = dict(path=str(project.resolve()), entry_name=entry_name, database_name=db_name)
    assert identity.get("source_difference") == difference, identity
    confirm = ["--confirmed-source", json.dumps(difference, ensure_ascii=False)]
    request = work / "scope.json"
    options = dict(blocks=None, standard_only=False, confirmed_source=difference)
    request.write_text(json.dumps(options), encoding="utf-8")
    rejected = work / "rejected.sqlite"
    for args in [("project-plcs", project), ("scope", project), ("read", project, rejected),
                 ("read-scope", project, rejected, request)]:
        invoke(engine, *args, reject="工程名")
        assert not rejected.exists()
    assert json.loads(invoke(engine, "project-plcs", project, *confirm)) == ["PLC_1"]
    scope = json.loads(invoke(engine, "scope", project, *confirm))
    assert scope["project_name"] == db_name
    native = {header for _, header in native_inventory(project)}
    assert {(b["plc"], b["db_number"], b["db_name"], b["optimized"]) for b in scope["blocks"]} == native
    result = work / "result.sqlite"
    invoke(engine, "review-project", project, result, request)
    with closing(sqlite3.connect(result)) as db:
        assert dict(db.execute("SELECT db_number,count(*) FROM members GROUP BY db_number")) == sizes
        assert db.execute("SELECT count(*) FROM members WHERE address_status <> 'symbolic-only'").fetchone() == (0,)
    for verb in ("review-init", "export", "review-export"):
        saved = work / (verb + ".sqlite")
        invoke(engine, verb, result, saved)
        catalog = json.loads(invoke(engine, "catalog", saved))
        assert catalog["entry_name"] == entry_name and catalog["project_name"] == db_name
        assert sum(b["member_count"] for b in catalog["blocks"]) == sum(sizes.values())
    for ext in ("csv", "json", "xlsx"):
        path = work / ("tags." + ext)
        invoke(engine, "review-file", result, path)
        if ext == "xlsx":
            with ZipFile(path) as book:
                text = book.read("xl/worksheets/sheet1.xml").decode()
        elif ext == "csv":
            with path.open(encoding="utf-8-sig", newline="") as stream:
                text = next(csv.DictReader(stream))["sourceNotice"]
        else:
            text = json.loads(path.read_text(encoding="utf-8"))["sourceNotice"]
        assert entry_name in text and db_name in text and str(work) not in text

    for bad in [None, dict(difference, path=str(work)), dict(difference, entry_name="other"),
                dict(difference, database_name="other")]:
        request.write_text(json.dumps(dict(options, confirmed_source=bad)), encoding="utf-8")
        invoke(engine, "review-project", project, rejected, request, reject="工程名")
        assert not rejected.exists()

    request.write_text(json.dumps(options), encoding="utf-8")
    # A confirmed name difference cannot override an unsupported volume or index mismatch.
    shard = work / "System/PEData-01.plf"
    shard.write_bytes(b"")
    invoke(engine, "review-project", project, rejected, request, reject="分片")
    assert not rejected.exists()
    shard.unlink()
    index = work / "System/PEData.idx"
    data = bytearray(index.read_bytes())
    # An index referencing another volume must fail even when no extra file is present.
    pos = 98
    while struct.unpack_from("<II", data, pos) == (421, 0x70014):
        pos += 421
    assert data[pos + 28] == 0
    data[pos + 28] = 1
    index.write_bytes(data)
    invoke(engine, "review-project", project, rejected, request, reject="分片")
    assert not rejected.exists()
    data[pos + 28] = 0
    data[4] ^= 1
    index.write_bytes(data)
    invoke(engine, "review-project", project, rejected, request, reject="文件头")
    assert not rejected.exists()
    print(f"{archive.name}: {len(sizes)} DBs, {sum(sizes.values())} symbolic members")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    parser.add_argument("--archive", required=True, type=Path, action="append")
    parser.add_argument("--invalid-entry", type=Path)
    args = parser.parse_args()
    for archive in args.archive:
        with TemporaryDirectory() as folder:
            verify(args.engine.resolve(), archive, Path(folder))
    if args.invalid_entry:
        for command in ("identify-project", "project-plcs", "scope"):
            invoke(args.engine.resolve(), command, args.invalid_entry, reject="XML 无效")
