"""Read-only BMW G30 B47 battery compatibility report.

Candidate identifiers come from the upstream N63 DME_BATTERY and BDC_G11
catalogs. A matching response size does NOT prove B47 semantics.
"""
import argparse
from datetime import datetime, timezone
import ipaddress
import json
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ip", help="ENET gateway IPv4 address (default: discover)")
    parser.add_argument("--bind", help="Local ENET adapter IPv4 address")
    parser.add_argument("--selftest", action="store_true", help="Check bundled catalogs offline")
    parser.add_argument("--out", default=None, help="Report path (default: Desktop)")
    args = parser.parse_args()
    layouts = core.record_layouts(core.load_module_catalogs())
    if args.selftest:
        missing = [key for key in RECORDS if not layouts.get(key)]
        if missing:
            parser.error(f"Missing catalog records: {missing}")
        print(f"Offline self-test OK: {len(RECORDS)} battery records")
        return 0
    if not args.ip:
        print("Discovering BMW on ENET (switch off Wi-Fi temporarily)...", flush=True)
        hits = core.discover(timeout=5.0, bind_ip=args.bind)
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
        "schema_version": 1,
        "interpretation": "N63/BDC candidate layouts; B47 meanings unverified",
        "records": [],
    }
    try:
        with core.Hsfz(str(ip), timeout=3.0) as tester:
            report["records"] = collect(tester, layouts)
    except (core.HsfzError, OSError) as exc:
        report["connection_error"] = str(exc)
    with Path(args.out).open("x", encoding="utf-8") as output:
        json.dump(report, output, indent=2, ensure_ascii=False)
        output.write("\n")
    for row in report["records"]:
        print(row["module"], row["did"], row["status"], row["label"])
    print("Report:", args.out)
    print("Candidate values are not validated B47 measurements.")
    return 0 if any(row["status"] == "ok" for row in report["records"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
