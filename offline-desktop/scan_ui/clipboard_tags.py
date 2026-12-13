import csv
import re
from io import StringIO

from .online_addresses import DB_PATTERN, NODE_PATTERN, db_operand, node_identity


_TOKENS = re.compile(
    rf"(?<![\w.#%/])(?P<db>(?i:P#)?{DB_PATTERN})(?![\w.#])"
    rf"|(?<![\w./=])(?P<node>{NODE_PATTERN})"
)


def _scan_row(fields):
    # Review.copy_checked writes six TSV fields and prepends the PLC name
    # when the point table has more than one PLC.
    if len(fields) not in (6, 7) or any(flag not in ("T", "F") for flag in fields[-2:]):
        return None
    symbol, address, _offset, kind, _, _ = fields[-6:]
    return dict(plc=fields[0] if len(fields) == 7 else "", symbol=symbol,
                absolute_address=address, data_type=kind)


def _tab_records(text):
    stream = StringIO(text, newline="")
    start = 0
    try:
        for fields in csv.reader(stream, dialect="excel-tab"):
            yield fields
            start = stream.tell()
    except csv.Error:
        # The clipboard may contain ordinary text with a tab and an oversized field.
        stream.seek(start)
        for line in stream:
            yield line.rstrip("\r\n").split("\t")


def parse_clipboard(text):
    entries = {0: [], 1: []}
    seen = set()

    def add(mode, key, target, kind="", source=None):
        identity = (mode, key, kind.upper(), (source["plc"], source["symbol"]) if source else None)
        if identity not in seen:
            seen.add(identity)
            entries[mode].append(dict(target=target, kind=kind, source=source))

    def add_db(address, source=None):
        target = address.upper()
        parsed = db_operand(target.removeprefix("P#"))
        if parsed is None or not parsed.fits(1):
            return
        operand = parsed.address
        if source is not None:
            source["absolute_address"] = operand
            kind = source["data_type"]
        else:
            kind = "Bool" if parsed.unit == "X" and not target.startswith("P#") else ""
        add(0, operand, target, kind, source)

    def parse_cell(cell):
        for match in _TOKENS.finditer(cell):
            if match["db"]:
                add_db(match["db"])
            else:
                key = node_identity(match["node"])
                if key is not None:
                    add(1, key, match["node"])

    if "\t" in text:
        for fields in _tab_records(text):
            source = _scan_row(fields)
            if source is not None:
                add_db(source["absolute_address"], source)
            else:
                for field in fields:
                    parse_cell(field)
    else:
        for line in text.splitlines():
            parse_cell(line)
    return entries
