"""Compare the MC20_Instance fixture with offsets recorded in a compiled TIA V20 IDB."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess
from tempfile import TemporaryDirectory

from compare_tia import cli


BLOCK = "MC20_Instance"
GROUPS = ("FirstChild", "SecondChild")
CHILD = {"InputWord": "Word", "OutputWord": "Word", "FirstBit": "Bool", "NextBit": "Bool", "CycleCount": "DInt"}
TYPES = {"BeforeInstances": "DWord", "SharedValue.Token": "Word",
         **{f"{g}.{p}": t for g in GROUPS for p, t in CHILD.items()}, "AfterInstances": "DWord"}
SLOTS = {f"{g}.Shared" for g in GROUPS}
WIDTH = {"Bool": 1, "Word": 16, "DWord": 32, "DInt": 32}


def tia_bits(offsets, slots):
    if offsets.keys() != TYPES.keys() | set(GROUPS):
        raise ValueError("Expected both instance starts and all 13 value offsets from the TIA instance DB.")
    if slots.keys() != SLOTS:
        raise ValueError("Expected both structured IN_OUT slots in the TIA record.")
    bits = {}
    for path, value in {**offsets, **slots}.items():
        if path in SLOTS and value is None:
            bits[path] = None
            continue
        if not isinstance(value, str) or not re.fullmatch(r"[0-9]+\.[0-7]", value):
            raise ValueError(f"{path}: enter the TIA byte.bit offset, got {value!r}")
        byte, bit = map(int, value.split("."))
        if bit and TYPES.get(path) != "Bool":
            raise ValueError(f"{path}: byte-aligned field has a non-zero bit")
        bits[path] = byte * 8 + bit
    for path, following in zip(TYPES, list(TYPES)[1:]):
        if bits[path] + WIDTH[TYPES[path]] > bits[following]:
            raise ValueError(f"Overlapping or out-of-order TIA offsets for {path} and {following}")
    for group, previous in zip(GROUPS, ("SharedValue.Token", "FirstChild.CycleCount")):
        if not bits[previous] + WIDTH[TYPES[previous]] <= bits[group] <= bits[f"{group}.InputWord"]:
            raise ValueError(f"{group}: start is inconsistent with adjacent TIA fields")
        slot = bits[f"{group}.Shared"]
        if slot is not None and not bits[f"{group}.OutputWord"] + WIDTH["Word"] <= slot < bits[f"{group}.FirstBit"]:
            raise ValueError(f"{group}: reference slot is outside its TIA interface section")
    for name in CHILD:
        if len({bits[f"{g}.{name}"] - bits[g] for g in GROUPS}) != 1:
            raise ValueError(f"{name}: the two instances have different offsets within the child FB")
    if all(bits[p] is not None for p in SLOTS) and len({bits[f"{g}.Shared"] - bits[g] for g in GROUPS}) != 1:
        raise ValueError("The two TIA IN_OUT offsets within the child FB disagree.")
    return bits


def operand(number, dtype, bit):
    if dtype == "Bool":
        return f"DB{number}.DBX{bit // 8}.{bit % 8}"
    unit = "W" if dtype == "Word" else "D"
    return f"DB{number}.DB{unit}{bit // 8}"


def check_snapshot(engine, snapshot, request, plc, number, bits):
    rows = [json.loads(line) for line in cli(engine, "list", snapshot).splitlines()]
    expected_paths = TYPES.keys() | SLOTS
    if len(rows) != len(expected_paths) or {r["path"] for r in rows} != expected_paths:
        raise AssertionError(f"{snapshot.name}: unexpected members {[r['path'] for r in rows]}")
    for row in rows:
        path = row["path"]
        if path in SLOTS:
            bit = row["layout_bit"]
            status = "symbolic-only" if bit is None else "layout-only"
            if ((row["plc"], row["db_number"], row["symbol"]) != (plc, number, f'"{BLOCK}".{path}')
                    or row["data_type"] not in ('"MC20_SharedData"', "MC20_SharedData")
                    or row["absolute_address"] is not None or row["address_status"] != status
                    or (bits[path] is not None and bit != bits[path])):
                raise AssertionError(f"{snapshot.name}, {path}: unexpected IN_OUT slot {row}")
            continue
        dtype, bit = TYPES[path], bits[path]
        actual = tuple(row[k] for k in ("plc", "db_number", "symbol", "data_type", "layout_bit",
                                        "absolute_address", "address_status"))
        expected = (plc, number, f'"{BLOCK}".{path}', dtype, bit, operand(number, dtype, bit), "absolute")
        if actual != expected:
            raise AssertionError(f"{snapshot.name}, {path}: {actual} != {expected}")
    probe = "SecondChild.NextBit"
    address = operand(number, TYPES[probe], bits[probe])
    request.write_text(json.dumps({"action": "page", "query": address}), encoding="utf-8")
    page = json.loads(cli(engine, "review", snapshot, request))
    if [row["symbol"] for row in page["rows"]] != [f'"{BLOCK}".{probe}']:
        raise AssertionError(f"{snapshot.name}: address search for {address} did not isolate {probe}")


def check_compiled_instance(engine, project, scope, work, number):
    # The pinned V20 compiler produced an independent 42-byte image for this DB.
    original = (project.parent / "System" / "PEData.plf").read_bytes()
    index = (project.parent / "System" / "PEData.idx").read_bytes()
    assert struct.unpack_from("<IQ", index, 37637) == (0x221011, 0xC6A)
    record, = struct.unpack_from("<I", index, 37637 + 29)
    assert struct.unpack_from("<IQ", original, record + 4) == (0x221011, 0xC6A)
    image = record + struct.unpack_from("<I", original, record + 68)[0]
    packet = image + struct.unpack_from("<I", original, image + 4)[0]
    assert original[packet:packet + 2] == bytes((67, 0)) and struct.unpack_from("<I", original, packet + 2)[0] == 42
    owners = record + struct.unpack_from("<I", original, record + 72)[0]
    assert struct.unpack_from("<IIQ", original, owners + 4) == (0x2204B, 0x221002, 0xC67)
    request = work / "instance-scope.json"
    request.write_text(json.dumps({"standard_only": True, "blocks": scope}), encoding="utf-8")
    for mode in ("short-image", "different-owner"):
        system = work / mode / "System"
        system.mkdir(parents=True)
        copy = Path(shutil.copyfile(project, system.parent / project.name))
        (system / "PEData.idx").write_bytes(index)
        store = bytearray(original)
        if mode == "short-image":
            # Finish the initial-value image just before AfterInstances, keeping a well-sized raw packet.
            store[packet] = 63
            struct.pack_into("<I", store, packet + 2, 38)
        else:
            struct.pack_into("<Q", store, owners + 12, 0xC68)
        (system / "PEData.plf").write_bytes(store)
        for command, args in (("read", ("--db", str(number))), ("review-project", (request,))):
            output = system.parent / (command + ".sqlite")
            proc = subprocess.run([engine, command, copy, output, *args], capture_output=True, encoding="utf-8", timeout=60)
            assert proc.returncode and "实例 DB" in proc.stderr and not output.exists(), (mode, command, proc.stderr)


def verify(engine, project, reference, work):
    bits = tia_bits(reference["offsets"], reference["in_out_slots"])
    plc, number = reference["plc"], reference["db_number"]
    with (project.parent / "System" / "PEData.plf").open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    if digest != reference["pedata_plf_sha256"].lower():
        raise ValueError("The TIA offset record belongs to a different saved PEData.plf.")
    scope = json.loads(cli(engine, "scope", project))
    if project.suffix.lower() != ".ap20" or scope["project_version"].split(".")[0] != "20":
        raise ValueError("Expected a native V20 project.")
    matched = [b for b in scope["blocks"] if (b["plc"], b["db_number"], b["db_name"]) == (plc, number, BLOCK)]
    if len(matched) != 1 or matched[0]["optimized"]:
        raise ValueError(f"Expected the standard {BLOCK} instance DB on {plc}, DB{number}.")

    request = work / "request.json"
    request.write_text(json.dumps({"blocks": matched, "standard_only": True}), encoding="utf-8")
    original, exported, reopened = work / "source.sqlite", work / "export.sqlite", work / "reopened.sqlite"
    cli(engine, "review-project", project, original, request)
    cli(engine, "review-export", original, exported)
    cli(engine, "review-init", exported, reopened)
    for snapshot in (original, reopened):
        check_snapshot(engine, snapshot, request, plc, number, bits)
    observed = sum(bits[p] is not None for p in SLOTS)
    if digest == "8ae14ebc1ea63e0ebffbb6d38ef223b5160defcc00fb5c1867983ef42a62af6d":
        check_compiled_instance(engine, project, matched, work, number)
    print(f"{project.name}, {plc} DB{number}: 13 values, two indirect parameters, search and reopened export matched. "
          f"TIA provided {observed}/2 reference-slot offsets.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("engine", "project", "reference"):
        parser.add_argument(f"--{option}", type=Path, required=True)
    args = parser.parse_args()
    with TemporaryDirectory() as temp:
        verify(args.engine.resolve(), args.project.resolve(), json.loads(args.reference.read_text(encoding="utf-8-sig")),
               Path(temp))
