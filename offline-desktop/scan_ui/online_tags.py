from dataclasses import dataclass
from datetime import datetime

from .online_addresses import node_identity, normalize_address


def exact_s7_match(rows, query, plc, has_more):
    """The engine returns all exact operands before longer prefix matches."""
    if not rows or not query:
        return None
    address = normalize_address(query)
    match = None
    for row in rows:
        target = row.get("absolute_address")
        if not target or normalize_address(target) != address:
            return match
        if plc and row["plc"] != plc:
            continue
        if match is not None:
            return None
        match = row
    # An entire page of exact matches may still have another alias on the next page.
    return None if has_more else match


@dataclass(eq=False)
class TagReading:
    source: dict | None
    target: str
    kind: str
    value: str = ""
    timestamp: datetime | None = None
    failed: bool = False
    manual_plc: str = ""
    namespace_uri: str | None = None

    @property
    def plc(self):
        return (self.source or {}).get("plc") or self.manual_plc

    @property
    def source_key(self):
        if self.source is not None:
            return self.plc, self.source["symbol"], normalize_address(self.source.get("absolute_address") or "")

    def operand(self, opc):
        if opc:
            return node_identity(self.target) or self.target
        return normalize_address(self.target)

    def key(self, opc):
        return self.source_key or (self.plc,), self.operand(opc), "" if opc else self.kind.upper()

    def matches_text(self, query):
        fields = [self.target, self.kind, self.plc]
        if self.source:
            fields.append(self.source["symbol"])
        return any(query.casefold() in field.casefold() for field in fields)


class WatchedTags:
    """One protocol's admitted rows, in insertion order and indexed by operand."""

    def __init__(self, opc):
        self.opc = opc
        self._entries = {}
        self._by_operand = {}

    def __len__(self):
        return len(self._entries)

    def __contains__(self, entry):
        return entry in self._entries

    def values(self):
        return self._entries.keys()

    def bind_unassigned(self, plc):
        for entry in self._entries:
            if not entry.plc:
                entry.manual_plc = plc

    def add(self, entry, plc):
        if not entry.plc:
            entry.manual_plc = plc
        operand = entry.operand(self.opc)
        siblings = self._by_operand.setdefault(operand, [])
        compatible = []
        for saved in siblings:
            if entry.plc != saved.plc:
                continue
            same_kind = self.opc or entry.kind.casefold() == saved.kind.casefold()
            if saved.source_key == entry.source_key and same_kind:
                return saved
            if not same_kind and saved.kind and entry.kind:
                continue
            if saved.source is None or entry.source is None or saved.source_key == entry.source_key:
                compatible.append(saved)
        if len(compatible) == 1:
            saved = compatible[0]
            if saved.source is None:
                saved.source = entry.source
            if not saved.kind:
                saved.kind = entry.kind
            return saved
        self._entries[entry] = None
        siblings.append(entry)
        return entry

    def discard(self, entry):
        if entry not in self._entries:
            return
        del self._entries[entry]
        operand = entry.operand(self.opc)
        siblings = self._by_operand[operand]
        siblings.remove(entry)
        if not siblings:
            del self._by_operand[operand]

    def associate(self, row):
        """Attach an exact, unambiguous catalog match to an already admitted S7 row."""
        address = row.get("absolute_address")
        if not address:
            return False
        siblings = self._by_operand.get(normalize_address(address), ())
        manual = next((entry for entry in siblings if entry.source is None and entry.plc in ("", row["plc"])
                       and entry.kind.casefold() == row["data_type"].casefold()), None)
        if manual is None:
            return False
        manual.source = row
        for saved in siblings:
            if saved is not manual and saved.key(False) == manual.key(False):
                if manual.timestamp and (not saved.timestamp or saved.timestamp < manual.timestamp):
                    saved.value, saved.timestamp, saved.failed = manual.value, manual.timestamp, manual.failed
                self.discard(manual)
                break
        return True

    def record(self, batch, results, when):
        updated = []
        for entry, (success, value) in zip(batch, results):
            if entry in self._entries:
                entry.value, entry.failed, entry.timestamp = str(value), not success, when
                updated.append(entry)
        return updated

    def rows(self, matches, query):
        if not query:
            return list(self._entries)
        recorded = {entry.source_key for entry in self._entries if entry.source}
        catalog = [TagReading(source, "" if self.opc else source.get("absolute_address") or "", source["data_type"])
                   for source in matches]
        matched = {entry.source_key for entry in catalog}
        rows = [entry for entry in self._entries if entry.source_key in matched or entry.matches_text(query)]
        rows.extend(entry for entry in catalog if entry.source_key not in recorded)
        return rows
