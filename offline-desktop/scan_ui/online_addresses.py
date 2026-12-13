"""Shared operand parsing for clipboard import, tag identity and protocol reads."""

import base64
import re
from typing import NamedTuple
from uuid import UUID


DB_PATTERN = r"(?i:%?DB(?P<block>[0-9]+)\.DB(?:X(?P<bit_byte>[0-9]+)\.(?P<bit>[0-7])|(?P<unit>[BWD])(?P<byte>[0-9]+)))"
NODE_PATTERN = (
    r"(?:ns=(?P<ns>[0-9]+);|(?<!;))(?:(?P<string>s)=(?P<name>[^\r\n]+)"
    r"|(?P<type>[igb])=(?P<value>[^\s,;，；]+))"
)
_DB = re.compile(DB_PATTERN)
_NODE = re.compile(NODE_PATTERN)


class DbOperand(NamedTuple):
    block: int
    unit: str
    byte: int
    bit: str | None

    @property
    def address(self):
        offset = str(self.byte) if self.bit is None else f"{self.byte}.{self.bit}"
        return f"DB{self.block}.DB{self.unit}{offset}"

    def fits(self, size):
        # S7ANY encodes a 16-bit DB number and a 24-bit bit address.
        return 1 <= self.block <= 65535 and self.byte + size <= 2**21


def db_operand(text):
    match = _DB.fullmatch(text)
    if match is None:
        return None
    try:
        block = int(match["block"])
        byte = int(match["byte"] or match["bit_byte"])
    except ValueError:
        return None
    return DbOperand(block, (match["unit"] or "X").upper(), byte, match["bit"])


def normalize_address(address):
    operand = address.strip().upper().removeprefix("P#")
    parsed = db_operand(operand)
    return parsed.address if parsed else operand


def node_identity(target):
    """Return the OPC UA namespace, type and value for a complete NodeId."""
    match = _NODE.fullmatch(target)
    if match is None:
        return None
    try:
        return _node_key(match)
    except ValueError:
        return None


def _node_key(match):
    namespace = int(match["ns"] or 0)
    if namespace > 65535:
        return None
    if match["string"]:
        return namespace, "s", match["name"]
    kind, value = match["type"], match["value"]
    if kind == "i":
        if not value.isascii() or not value.isdecimal():
            return None
        value = int(value)
        if value > 0xffffffff:
            return None
    elif kind == "g":
        value = UUID(value)
    else:
        value = base64.b64decode(value, validate=True)
    return namespace, kind, value
