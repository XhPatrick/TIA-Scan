"""Compare one authorized device's explicitly listed points against known display values."""

import argparse
from datetime import datetime, timezone
from getpass import GetPassWarning, getpass
from ipaddress import IPv4Address
import json
import logging
from pathlib import Path
import sys
from urllib.parse import urlsplit
import warnings


def secure_settings():
    if not sys.stdin.isatty():
        raise ValueError("Use an interactive terminal for OPC UA security settings.")
    with warnings.catch_warnings():
        warnings.simplefilter("error", GetPassWarning)
        files = {
            "certificate": input("Client certificate path: "),
            "private_key": getpass("Client key path: "),
            "server_certificate": input("Trusted server certificate path: "),
        }
        if any(not Path(path).is_file() for path in files.values()):
            raise ValueError("Check all three OPC UA certificate and key paths.")
        username = getpass("Username (blank for anonymous): ")
        if username:
            files.update(username=username, password=getpass("Password: "))
        return files


def check_fields(record, names):
    if not isinstance(record, dict) or record.keys() != set(names.split()):
        raise ValueError(f"Required fields: {names}")


def prepare(config, runtime, secure):
    from scan_ui import online_addresses, online_opc, online_s7

    if runtime:
        for module in (online_addresses, online_opc, online_s7):
            path = Path(module.__file__).resolve()
            if path.parent != runtime / "scan_ui" or path.suffix not in (".pyd", ".so"):
                raise ValueError("Expected compiled drivers from the selected runtime directory.")

    device = config.get("device") if isinstance(config, dict) else None
    if device not in ("S7-1200", "S7-1500", "OPC UA"):
        raise ValueError("Select one S7-1200, S7-1500 or OPC UA endpoint.")
    opc = device == "OPC UA"
    check_fields(config, "device endpoint points" if opc else "device host port rack slot points")
    points = config["points"]
    if not isinstance(points, list) or not points:
        raise ValueError("Provide at least one point and its expected display value.")

    targets, uris = [], []
    for index, point in enumerate(points, 1):
        check_fields(point, "node namespace_uri expected" if opc else "address type expected")
        if not all(isinstance(x, str) for x in point.values()):
            raise ValueError(f"All fields of point {index} must be strings.")
        if opc:
            if online_addresses.node_identity(point["node"]) is None or not point["namespace_uri"].strip():
                raise ValueError(f"Invalid NodeId or missing namespace URI in point {index}.")
            targets.append((point["node"], ""))
            uris.append(point["namespace_uri"])
        else:
            target = point["address"], point["type"]
            if not online_s7.is_readable_s7(*target):
                raise ValueError(f"Invalid S7 address or type in point {index}.")
            targets.append(target)

    if opc:
        try:
            address = urlsplit(config["endpoint"])
            if (address.scheme != "opc.tcp" or not address.port or not address.hostname
                    or address.username is not None or address.query or address.fragment
                    or any(c in address.hostname for c in " ,;*")):
                raise ValueError
        except (AttributeError, TypeError, ValueError):
            raise ValueError("Use one opc.tcp endpoint with an explicit port and no credentials.") from None
        settings = secure_settings() if secure else {}
        return lambda: online_opc.read_opc_batch(config["endpoint"], targets, stopped=lambda: False,
                                                 namespace_uris=uris, **settings)

    if secure:
        raise ValueError("--secure applies to OPC UA only.")
    try:
        ip = IPv4Address(config["host"])
        if not isinstance(config["host"], str) or ip.is_unspecified or ip.is_multicast or int(ip) == 0xffffffff:
            raise ValueError
    except ValueError:
        raise ValueError("Provide a single PLC IPv4 address.") from None
    for key, low, high in (("port", 1, 65535), ("rack", 0, 7), ("slot", 0, 31)):
        if type(config[key]) is not int or not low <= config[key] <= high:
            raise ValueError(f"Invalid S7 {key}.")
    return lambda: online_s7.read_s7_batch(str(ip), config["rack"], config["slot"], targets,
                                          port=config["port"], stopped=lambda: False)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("plan", type=Path, help="Local JSON plan with one endpoint and expected values")
    parser.add_argument("--authorized-read", action="store_true", required=True,
                        help="Confirm that this endpoint and every listed point are authorized for reading")
    parser.add_argument("--runtime", type=Path, help="Load compiled drivers from an extracted runtime directory")
    parser.add_argument("--secure", action="store_true", help="Prompt for OPC UA certificate paths and optional login")
    args = parser.parse_args()
    logging.disable(logging.CRITICAL)
    runtime = args.runtime.resolve() if args.runtime else None
    sys.path.insert(0, str(runtime or Path(__file__).resolve().parents[1]))
    try:
        config = json.loads(args.plan.read_text(encoding="utf-8-sig"))
        read = prepare(config, runtime, args.secure)
    except ValueError as exc:
        parser.error(str(exc))
    except (ImportError, OSError, EOFError, GetPassWarning) as exc:
        parser.error(f"Check the plan, runtime and local security settings ({type(exc).__name__}).")

    report = dict(device=config["device"], utc=datetime.now(timezone.utc).isoformat(),
                  driver="compiled" if runtime else "source", passed=False)
    try:
        readings = read()
        results = ["read-failed" if not ok else "matched" if value == point["expected"] else "mismatch"
                   for (ok, value), point in zip(readings, config["points"], strict=True)]
        report.update(results=results, passed=all(result == "matched" for result in results))
    except Exception as exc:
        # Client exceptions may contain endpoint, certificate, point or server details.
        report["error"] = type(exc).__name__
    print(json.dumps(report))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
