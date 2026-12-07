"""Read-only BMW G30 B47 battery and control-unit fault report.

Candidate identifiers come from the upstream N63 DME_BATTERY and BDC_G11
catalogs. A matching response size does NOT prove B47 semantics.
"""
import argparse
from datetime import datetime, timezone
import ipaddress
import json
import time
from pathlib import Path

from n63read import core

# Only documented battery-related records, never a full DID scan.
RECORDS = {
    (0x12, 0x40AC): "Actual capacity",
    (0x12, 0x40AD): "State of charge",
    (0x12, 0x40AE): "Quiescent current history",
    (0x12, 0x40B5): "State of health",
    (0x12, 0x40B7): "Start-stop starting voltage dip history",
    (0x12, 0x40C4): "Engine starting voltage dip history",
    (0x12, 0x40C6): "IBS voltage, current, temperature, validity",
    (0x40, 0x4F0E): "IBS last wake-up reason",
}


def collect(tester, layouts):
    """One read per record. Keep raw replies and mark all decoding provisional."""
    result = []
    for key, label in RECORDS.items():
        module, did = key
        row = {"module": f"0x{module:02X}", "did": f"0x{did:04X}",
               "label": label}
        result.append(row)
        fields = layouts.get(key)
        if not fields:
            row["status"] = "missing_catalog"
            continue
        try:
            status, detail, raw = core.check_identifier(tester, key, fields)
        except (core.ConnectionLost, OSError) as exc:
            row.update(status="connection_lost", detail=str(exc))
            break
        row.update(status=status, detail=detail, raw_hex=raw.hex())
        size, exact = core.expected_size(fields)
        if status == "ok" and exact and size > 0 and len(raw) == size:
            row["candidate_values"] = {
                name: {"value": value, "unit": unit, "note": note}
                for name, (value, unit, note) in core.decode_record(raw, fields).items()
            }
        # A partial or differently sized layout is never decoded here.
    return result


def collect_faults(tester, section):
    """Read-only ECU discovery and fault memory, including stored faults."""
    lo, hi = core.SWEEP_RANGE
    section.update(scan_range=[lo, hi], modules=[], rows=[], errors=[],
                   scan_complete=False, fault_reads_complete=False)
    deadline = time.monotonic() + 180

    def time_remaining(module, phase):
        if time.monotonic() < deadline:
            return True
        section["errors"].append({"module": module, "phase": phase, "error": "scan budget reached"})
        return False

    print("Discovering control units...", flush=True)
    for addr in range(lo, hi + 1):
        if not time_remaining(f"0x{addr:02X}", "scan"):
            return
        try:
            if tester.probe(addr, 0.5):
                section["modules"].append(f"0x{addr:02X}")
        except (core.HsfzError, OSError) as exc:
            section["errors"].append({"module": f"0x{addr:02X}", "phase": "scan",
                                      "error": str(exc)})
            return
    section["scan_complete"] = True
    texts = core.load_fault_texts()
    fields = core.load_freeze_fields()
    names = {0x12: "DDE candidate", 0x40: "BDC candidate"}
    for module in section["modules"]:
        if not time_remaining(module, "faults"):
            return
        print("Reading faults:", module, flush=True)
        try:
            addr = int(module, 16)
            rows = core._module_fault_rows(
                tester, addr, texts, names, datetime.now(timezone.utc).isoformat(),
                everything=True, stop_on_disconnect=True)
            section["rows"].extend(rows)
            for row in rows:
                if row["code"]:
                    status = int(row["status"], 16)
                    row["status_flags"] = core.dtc_status_flags(status)
                    if status & 0x20 and not status & 0x0F:
                        row["state"] = "historical"
                    elif not status & 0x2F:
                        row["state"] = "unknown"
            for row in rows:
                if not row["code"] or not core.dtc_failed(int(row["status"], 16)):
                    continue
                if not time_remaining(module, "details"):
                    return
                details = core.fault_details(tester, addr, row["code"], fields)
                row["details"] = {
                    "snapshot_power_states": [
                        {"id": field["id"], "value": field["value"]}
                        for rec in details["snapshots"] for field in rec["fields"]
                        if field["id"] in (0x1750, 0x1751)
                    ],
                    "counters": {entry["name"]: entry["value"] for entry in details["extended"]
                                 if entry["name"] and isinstance(entry["value"], int)},
                    "errors": details["errors"],
                }
        except (core.HsfzError, OSError) as exc:
            section["errors"].append({"module": module, "phase": "faults",
                                      "error": str(exc)})
            if isinstance(exc, (core.ConnectionLost, OSError)):
                break
    section["fault_reads_complete"] = bool(section["modules"]) and not section["errors"] and not any(
        row.get("state", "").startswith(("refused", "no reply"))
        for row in section["rows"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ip", help="ENET gateway IPv4 address (default: discover)")
    parser.add_argument("--bind", help="Local ENET adapter IPv4 address")
    parser.add_argument("--selftest", action="store_true", help="Check bundled catalogs offline")
    parser.add_argument("--battery-only", action="store_true", help="Skip control-unit fault scan")
    parser.add_argument("--out", default=None, help="Report path (default: Desktop)")
    args = parser.parse_args()
    layouts = core.record_layouts(core.load_module_catalogs())
    if args.selftest:
        missing = [key for key in RECORDS if not layouts.get(key)]
        if missing:
            parser.error(f"Missing catalog records: {missing}")
        if core.load_fault_texts().get("020100", {}).get("text_en") != "Energy-saving mode active":
            parser.error("Fault text catalog lookup failed")
        if core.load_freeze_fields().get((None, 0x1700), {}).get("name_de") != "KM_STAND":
            parser.error("Freeze field catalog lookup failed")
        print(f"Offline self-test OK: {len(RECORDS)} battery records, fault text and freeze field")
        return 0
    if not args.bind:
        adapters = core.link_local(core.local_ipv4s())
        if len(adapters) != 1:
            parser.error("Specify --bind with the local ENET adapter address")
        args.bind = adapters[0]
    try:
        if not ipaddress.IPv4Address(args.bind).is_link_local:
            raise ValueError("use a 169.254.x.x local ENET adapter address")
    except ValueError as exc:
        parser.error(str(exc))
    if not args.ip:
        print("Discovering BMW on ENET...", flush=True)
        hits = core.discover(timeout=5.0, bind_ip=args.bind, enet_only=True)
        ips = sorted({addr for addr, payload in hits
                      if core.reply_protocol(payload) == "HSFZ"
                      and ipaddress.IPv4Address(addr).is_link_local})
        if len(ips) != 1:
            parser.error("Expected one HSFZ car; check cable/contact or specify --ip")
        args.ip = ips[0]
    try:
        ip = ipaddress.IPv4Address(args.ip)
        if not ip.is_link_local:
            raise ValueError("use the car's 169.254.x.x ENET address")
    except ValueError as exc:
        parser.error(str(exc))
    if args.out is None:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        args.out = str(Path.home() / "Desktop" / f"b47-battery-{stamp}.json")
    report = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "schema_version": 3,
        "fault_scan": {"skipped": args.battery_only},
        "interpretation": "N63/BDC candidate layouts; B47 meanings unverified",
        "records": [],
    }
    try:
        with core.Hsfz(str(ip), timeout=3.0, bind_ip=args.bind) as tester:
            report["records"] = collect(tester, layouts)
            if any(row["status"] == "connection_lost" for row in report["records"]):
                report["fault_scan"].update(skipped=True, reason="connection_lost")
            elif not args.battery_only:
                collect_faults(tester, report["fault_scan"])
    except (core.HsfzError, OSError) as exc:
        report["connection_error"] = str(exc)
    with Path(args.out).open("x", encoding="utf-8") as output:
        json.dump(report, output, indent=2, ensure_ascii=False)
        output.write("\n")
    for row in report["records"]:
        print(row["module"], row["did"], row["status"], row["label"])
    print("Report:", args.out)
    print("Review the local report before sharing privately.")
    print("Candidate values are not validated B47 measurements.")
    return 0 if (any(row["status"] == "ok" for row in report["records"])
                 or report["fault_scan"].get("fault_reads_complete")) else 1


if __name__ == "__main__":
    raise SystemExit(main())
