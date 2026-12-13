"""Compare a full Mingcedar snapshot to an independent TIA Portal Openness capture.

Exit 0 = matched, 1 = discrepancies, 2 = insufficient evidence or invalid input.
Use --xml-dir with --plc to inspect earlier exports without a capture manifest.
"""

import argparse
from collections import Counter
from contextlib import closing
from itertools import product
import json
from pathlib import Path
import re
import sqlite3
import sys
from xml.etree import ElementTree as ET


XML_ONLY_GAP = "Standalone XML cannot verify Openness project path, name or PLC ownership"
ALIAS = {"dt": "date_and_time", "tod": "time_of_day", "ltod": "ltime_of_day", "ldt": "ldate_and_time"}
UNITS = {
    "X": {"bool", "date_and_time"},
    "B": {"byte", "char", "usint", "sint", "string", "wstring", "lreal", "lword", "lint",
          "ulint", "ltime", "ldate_and_time", "ltime_of_day", "dtl"},
    "W": {"int", "uint", "word", "wchar", "date", "s5time"},
    "D": {"dint", "udint", "dword", "real", "time", "time_of_day"},
}

# Relative bytes in Siemens' standard DTL layout, independent of the scanner.
# https://docs.tia.siemens.cloud/r/en-us/v20/data-types/date-and-time/dtl-s7-1200-s7-1500
DTL_FIELDS = (
    ("YEAR", "UInt", 0), ("MONTH", "USInt", 2), ("DAY", "USInt", 3),
    ("WEEKDAY", "USInt", 4), ("HOUR", "USInt", 5), ("MINUTE", "USInt", 6),
    ("SECOND", "USInt", 7), ("NANOSECOND", "UDInt", 8),
)


def canonical(kind):
    kind = kind.casefold()
    return ALIAS.get(kind, kind)


def operand(number, kind, bit):
    """Check Mingcedar's DB operand convention independently from the exported bit position."""
    unit = next((u for u, kinds in UNITS.items() if canonical(kind).split("[")[0] in kinds), None)
    if unit is None:
        return None
    if bit < 0 or (unit != "X" and bit % 8):
        raise ValueError(f"Invalid XML offset {bit} for {kind}")
    return f"DB{number}.DB{unit}{bit // 8}" + (f".{bit % 8}" if unit == "X" else "")


def attribute(member, name):
    # Search direct attributes only. A nested member's Offset belongs to that member.
    value = member.find(f"./{{*}}AttributeList/{{*}}IntegerAttribute[@Name='{name}']")
    return None if value is None else int(value.text)


def elements(member, base):
    """Expand fixed bounds using the exported element stride, never a calculated PLC type size."""
    kind = member.attrib["Datatype"]
    name = member.attrib["Name"]
    offset = attribute(member, "Offset")
    start = None if base is None or offset is None else base + offset
    array = re.fullmatch(r"Array\s*\[([^\]]+)\]\s+of\s+(.+)", kind, re.I)
    if not array:
        yield name, kind, start
        return
    bounds, kind = array.groups()
    dimensions = []
    for dim in bounds.split(","):
        lo, hi = map(int, dim.split(".."))
        if hi < lo:
            raise ValueError(f"Invalid array bounds for {name}: {bounds}")
        dimensions.append(range(lo, hi + 1))
    stride = attribute(member, "PaddedSize")
    if base is not None and canonical(kind) == "dtl" and stride is not None and stride != 96:
        raise ValueError(f"{name}: standard DTL PaddedSize is {stride} bits, expected 96")
    columns = len(dimensions[-1])
    for ordinal, indices in enumerate(product(*dimensions)):
        bit = None
        if start is not None and stride:
            row, column = divmod(ordinal, columns)
            row_bits = columns * stride
            if canonical(kind) == "bool":
                row_bits = (row_bits + 7) // 8 * 8
            bit = start + row * row_bits + column * stride
        yield name + "[" + ",".join(map(str, indices)) + "]", kind, bit


def leaves(parent, prefix="", base=0):
    for member in parent.findall("./{*}Member"):
        children = [member] if member.find("./{*}Member") is not None else []
        children.extend(member.findall("./{*}Sections/{*}Section"))
        for name, kind, bit in elements(member, base):
            if children:
                for child in children:
                    yield from leaves(child, prefix + name + ".", bit)
            else:
                yield prefix + name, kind, bit


def db_xml(path, version):
    root = ET.parse(path).getroot()
    block = [e for e in root if e.tag in ("SW.Blocks.GlobalDB", "SW.Blocks.InstanceDB", "SW.Blocks.ArrayDB")]
    if not block:
        return None
    if len(block) != 1 or root.find("Engineering").get("version") != "V" + version:
        raise ValueError(f"Expected one V{version} DB in {path}")
    return block[0].find("AttributeList")


def inspect_dtl(actual, number, section, path, bit, location, counts, errors):
    # Some projects expose only the DTL value. An expanded value must be complete.
    if not any((section, f"{path}.{field}") in actual for field, _, _ in DTL_FIELDS):
        return
    for field, kind, byte in DTL_FIELDS:
        start = bit + byte * 8
        expected = [kind, start, operand(number, kind, start), "absolute"]
        value = actual.pop((section, f"{path}.{field}"), None)
        if not value or canonical(value[0]) != canonical(kind) or value[1:] != expected[1:]:
            errors.append(f"{location}.{field}: DTL layout {expected}, snapshot {value}")
        else:
            counts["dtl_components"] += 1


def inspect_block(db, key, xml, counts, errors, gaps):
    plc, number = key
    label = f"{plc}/DB{number}"
    block = db.execute("SELECT db_name,optimized FROM blocks WHERE plc=? AND db_number=?", key).fetchone()
    if not block or block[0] != xml.findtext("Name"):
        errors.append(f"{label}: XML name {xml.findtext('Name')!r}, snapshot {block}")
        return
    optimized = bool(block[1])
    layout = xml.findtext("MemoryLayout")
    if layout not in ("Optimized", "Standard"):
        gaps.append(f"{label}: no explicit standard/optimized layout in XML")
    elif (layout == "Optimized") != optimized:
        errors.append(f"{label}: XML {layout}, snapshot optimized={optimized}")
        return
    counts["blocks"] += 1
    rows = db.execute("SELECT section,path,data_type,layout_bit,absolute_address,address_status FROM members "
                      "WHERE plc=? AND db_number=?", key)
    actual = {}
    for section, path, *values in rows:
        if (section, path) in actual:
            raise ValueError(f"{label}: ambiguous snapshot path {section}/{path}")
        actual[section, path] = values
    sections = xml.findall("Interface/{*}Sections/{*}Section")
    if not sections:
        gaps.append(f"{label}: XML has no interface sections")
        return
    for section in sections:
        part = section.attrib["Name"]
        for path, kind, bit in leaves(section, base=None if optimized else 0):
            value = actual.pop((part, path), None)
            location = f"{label}/{part}/{path}"
            if not value or canonical(value[0]) != canonical(kind):
                errors.append(f"{location}: XML {kind}, snapshot {value}")
                continue
            counts["paths_and_types"] += 1
            if optimized:
                if value[1:] != [None, None, "symbolic-only"]:
                    errors.append(f"{location}: unexpected optimized address {value[1:]}")
                else:
                    counts["symbolic"] += 1
            elif bit is None:
                counts["no_xml_offset"] += 1
            elif value[1] != bit:
                errors.append(f"{location}: XML {bit} bits, snapshot {value[1]} bits")
            else:
                counts["offsets"] += 1
                expected = operand(number, kind, bit)
                if not expected:
                    counts["unknown_operand_kind"] += 1
                elif value[2:] != [expected, "absolute"]:
                    errors.append(f"{location}: expected {expected}, snapshot {value[2:]}")
                else:
                    counts["operands"] += 1
                    if layout == "Standard" and canonical(kind) == "dtl":
                        inspect_dtl(actual, number, part, path, bit, location, counts, errors)
    if actual:
        counts["snapshot_only_members"] += len(actual)
        gaps.append(f"{label}: {len(actual)} snapshot members without XML leaves, e.g. {next(iter(actual))}")


def verify(args, db):
    entry = ET.parse(args.project).getroot()
    name, version, subset = db.execute("SELECT project_name,project_version,is_subset FROM origin").fetchone()
    if (subset or entry.get("Type") != "Project" or version != entry.get("ProjectCompatibilityVersion")):
        raise ValueError("Expected a full snapshot of the same TIA version")
    entry_name = name
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='source_difference'").fetchone():
        row = db.execute("SELECT entry_name FROM source_difference").fetchone()
        if row:
            entry_name = row[0]
    if entry.get("Name") != entry_name:
        raise ValueError("Project entry name does not match the selected snapshot")
    major = version.split(".")[0]
    if args.project.suffix.lower() != ".ap" + major:
        raise ValueError("Expected a matching .apNN project entry")
    counts, errors, gaps = Counter(), [], []
    report = dict(project=str(args.project.resolve()), entry_name=entry_name, snapshot_name=name,
                  version=version, counts=counts, differences=errors, incomplete=gaps)
    remaining = set(db.execute("SELECT plc,db_number FROM blocks"))
    plcs = {plc for plc, number in remaining}

    def compare(plc, xml):
        key = plc, int(xml.findtext("Number"))
        if key not in remaining:
            errors.append(f"{key}: DB absent from snapshot or repeated in evidence")
            return
        remaining.remove(key)
        try:
            inspect_block(db, key, xml, counts, errors, gaps)
        except ValueError as exc:
            errors.append(f"{plc}/DB{key[1]}: {exc}")

    if args.xml_dir:
        gaps.append(XML_ONLY_GAP)
        for path in sorted(args.xml_dir.rglob("*.xml")):
            xml = db_xml(path, major)
            if xml is not None:
                compare(args.plc, xml)
    else:
        manifest = ET.parse(args.capture / "openness.xml").getroot()
        report["openness"] = manifest.attrib
        if manifest.tag != "Project" or manifest.get("mode") != "Secondary":
            raise ValueError("Missing read-only Openness project identity")
        if Path(manifest.attrib["path"]).resolve() != args.project.resolve():
            errors.append("Openness opened a different project path")
        if manifest.attrib["name"] != name:
            errors.append("Openness project name differs from snapshot project name")
        # Project.Version is project metadata. The installed PublicAPI and each XML
        # Engineering/@version identify the TIA release used to perform the export.
        if manifest.attrib["api"].split(".")[0] != major:
            errors.append("Openness API version differs from the project entry")
        for cpu in manifest.findall("PLC"):
            plc = cpu.attrib["name"]
            if plc not in plcs:
                gaps.append(f"{plc}: duplicate or no snapshot DB for this PLC")
            plcs.discard(plc)
            for record in cpu.findall("DB"):
                if "error" in record.attrib:
                    gaps.append(f"{plc}/{record.get('name')}: {record.get('error')}")
                    continue
                xml = db_xml(args.capture / record.attrib["file"], major)
                if (xml is None or xml.findtext("Name") != record.get("name")
                        or xml.findtext("Number") != record.get("number")):
                    errors.append(f"{plc}/{record.get('name')}: export does not match Openness inventory")
                    continue
                compare(plc, xml)
        if plcs:
            errors.append(f"Snapshot PLCs missing from Openness: {sorted(plcs)}")
    for plc, number in sorted(remaining):
        gaps.append(f"{plc}/DB{number}: no corresponding DB XML")
    if not counts["paths_and_types"]:
        gaps.append("No members independently matched")
    if counts["no_xml_offset"] or counts["unknown_operand_kind"]:
        gaps.append("Some standard members lack explicit offsets or verified operand kinds")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--snapshot", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--capture", type=Path)
    mode.add_argument("--xml-dir", type=Path)
    parser.add_argument("--plc")
    args = parser.parse_args()
    if bool(args.xml_dir) != bool(args.plc):
        parser.error("--xml-dir and --plc must be used together")
    try:
        with closing(sqlite3.connect(args.snapshot.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            report = verify(args, db)
    except (ET.ParseError, sqlite3.Error, ValueError, OSError, KeyError, AttributeError, TypeError) as exc:
        parser.error(str(exc))
    status = 1 if report["differences"] else 2 if report["incomplete"] else 0
    report["status"] = {0: "matched", 1: "different", 2: "incomplete"}[status]
    print(json.dumps(report, ensure_ascii=False, indent=2))
    sys.exit(status)
