"""Check controller ownership in the V18 SistemaArbitraje_Cliente_Arbitro_Final project."""

import argparse
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from compare_tia import cli


def verify(engine, project, folder):
    clients = [f"PLC_Cliente_{i}" for i in range(1, 5)]
    selected = clients[1]
    address = "DB1.DBX0.1"
    symbol = '"DB_Arbitraje_Cliente".Liberar_Turno'
    source, work = folder / "all.sqlite", folder / "review.sqlite"
    spec = folder / "request.json"

    def request(**values):
        spec.write_text(json.dumps(values), encoding="utf-8")
        return spec

    def members(file, *filters):
        return [json.loads(line) for line in cli(engine, "list", file, *filters).splitlines()]

    def review(action, **filters):
        return json.loads(cli(engine, "review", work, request(action=action, **filters)))

    cli(engine, "read", project, source)
    shared = members(source, "--address", address)
    assert [(r["plc"], r["symbol"], r["layout_bit"]) for r in shared] == [(p, symbol, 1) for p in clients]
    scoped = members(source, "--plc", selected)
    assert len(scoped) == 35
    for command in ("read-scope", "review-project"):
        output = folder / f"{command}.sqlite"
        cli(engine, command, project, output, request(plc=selected, blocks=None, standard_only=False))
        assert members(output) == scoped, command

    cli(engine, "review-init", source, work)
    filtered = review("page", plc="PLC_Arbitro", db_number=1, take=1000)
    assert filtered["total"] == len(members(source, "--plc", "PLC_Arbitro", "--db", "1"))
    assert all(r["db_number"] == 1 for r in filtered["rows"])
    assert review("page", plc=clients[0], block_plc=selected)["total"] == 0
    rule = {"alarmEnabled": True, "alarmIncludeNames": ["Liberar_Turno"]}
    alarms = review("apply", rules=rule, query=address, alarm_only=True)
    assert [r["plc"] for r in alarms["rows"]] == clients
    # The first ID belongs to the selected PLC, the second is the same symbol on another PLC.
    ids = [alarms["rows"][1]["id"], alarms["rows"][0]["id"]]
    for action in ("pick", "pick_ids"):
        invalid = request(action=action, ids=ids, picked=True, plc=selected, db_number=1)
        result = subprocess.run([engine, "review", work, invalid], capture_output=True, timeout=120)
        assert result.returncode and "点位" in result.stderr.decode("utf-8"), action
        assert review("page", only_checked=True)["total"] == 0, action
    picked = review("check_all", query=address, block_plc=selected)
    assert picked["total"] == picked["checked_count"] == 1
    row, = review("page", only_checked=True)["rows"]
    assert (row["plc"], row["symbol"], row["absolute_address"], row["alarm"]) == (selected, symbol, address, True)

    output = folder / "picked.sqlite"
    cli(engine, "review-export", work, output, request(only_checked=True))
    assert members(output) == [shared[1]]
    reopened = folder / "reopened.sqlite"
    cli(engine, "review-init", output, reopened)
    json_file = folder / "points.json"
    cli(engine, "review-file", reopened, json_file)
    entry, = json.loads(json_file.read_text(encoding="utf-8"))["rows"]
    assert (entry["plcName"], entry["dbNo"], entry["symbolicAddress"], entry["absoluteAddress"],
            entry["ioOffset"], entry["bitOffset"], entry["alarm"]) == (selected, "DB1", symbol, address, "0", "1", "T")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    parser.add_argument("--project", required=True, type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as directory:
        verify(args.engine.resolve(), args.project.resolve(), Path(directory))
    print("Verified scoped scan, address search, alarm, selection, export and reopen across five PLCs.")
