"""Read-only BMW G30 B47 battery and control-unit fault report.

Candidate identifiers come from the upstream N63 DME_BATTERY and BDC_G11
catalogs. A matching response size does NOT prove B47 semantics.
"""
import argparse
from datetime import date, datetime, timezone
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


# The three reviewed diesel SGBDs share these read-only MSA records.
# See docs/b47-start-stop.md for sources and interpretation limits.
MSA_VARIANTS = dict.fromkeys(("0F1F70", "0F1F80"), "D75BX7A0")
MSA_VARIANTS.update(dict.fromkeys(("0F1F90", "0F1FA0"), "D70BX7A0"))
MSA_VARIANTS.update(dict.fromkeys(("0F1FE8", "0F1FF0", "0F1FF4", "0F1FF8",
                                   "0F2670", "0F2674", "0F2678", "0F267C"), "D83BX7C0"))
MSA_COUNTERS = {
    42: "Carga baja de la batería",
    43: "Tensión de arranque baja",
    44: "Temperatura alta de la batería",
    45: "Consumo eléctrico elevado",
    53: "Temperatura baja de la batería",
}


def collect_msa(tester):
    """Identify the DDE, then read the current status words and energy counters once."""
    section = {"module": "0x12", "records": [], "status": "unavailable"}
    # Keep both observations on one HSFZ connection. A negative UDS reply
    # confirms communication, but does not identify the ECU variant.
    try:
        reply = tester.request(0x12, bytes.fromhex("3E00"), retries=0)
        section["presence"] = {"status": "positive" if reply == b"\x7e\x00" else "invalid_reply"}
    except core.NegativeResponse as exc:
        section["presence"] = {"status": "negative", "nrc": f"0x{exc.code:02X}"}
    except core.HsfzTimeout:
        section["presence"] = {"status": "no_answer"}
    except (core.ConnectionLost, OSError):
        section["presence"] = {"status": "connection_lost"}
        return section
    except core.HsfzError as exc:
        section["presence"] = {"status": "protocol_error", "detail": str(exc)}
    requests = [(0xF150, "Identificación de la variante DDE"),
                (0x58B4, "Estado actual MSA asociado al conductor"),
                (0x58B5, "Estado actual MSA asociado al sistema"),
                (0x4092, "Historial de inhibiciones eléctricas"),
                (0x401D, "Fechas de reducción de consumidores eléctricos")]
    for did, label in requests:
        row = {"did": f"0x{did:04X}", "label": label}
        section["records"].append(row)
        try:
            raw = tester.read_did(0x12, did, timeout=core.CHECK_TIMEOUT)
        except (core.ConnectionLost, OSError):
            row["status"] = "connection_lost"
            break
        except core.NegativeResponse as exc:
            row.update(status="refused", nrc=f"0x{exc.code:02X}")
        except core.HsfzTimeout:
            row["status"] = "no_answer"
        except core.HsfzError:
            row["status"] = "invalid_reply"
        else:
            row["bytes_received"] = len(raw)
            if did == 0xF150 and len(raw) == 3:
                row["index"] = raw.hex().upper()
                section["variant"] = MSA_VARIANTS.get(row["index"])
                row["status"] = "ok" if section["variant"] else "unsupported_variant"
                if section["variant"] == "D83BX7C0":
                    requests.append((0x40AA, "Historial de cambios de batería registrados"))
            elif did == 0x401D and len(raw) == 29:
                row.update(status="ok", events=[])
                for slot in range(4):
                    day, month, duration = raw[7 * slot:7 * slot + 3]
                    try:
                        date(2000, month, day)  # February 29 is valid; the year is absent.
                    except ValueError:
                        continue
                    row["events"].append({"slot": slot + 1, "day": day, "month": month,
                                          "duration_minutes": duration})
            elif did == 0x40AA and len(raw) == 9:
                count = raw[0]
                row.update(status="ok", registered_changes=None if count == 255 else count)
                if 0 < count < 255:
                    km = int.from_bytes(raw[1:3], "big")
                    day = int.from_bytes(raw[5:7], "big")
                    row["last_change_km"] = km * 10 if km != 65535 else None
                    row["last_change_day_counter"] = day if day != 65535 else None
            elif did in (0x58B4, 0x58B5) and len(raw) == 4:
                row.update(status="ok", raw_hex=raw.hex())
            elif did == 0x4092 and len(raw) in (53, 59):
                row["historical_counts"] = {
                    cause: raw[pos] if raw[pos] != 255 else None
                    for pos, cause in MSA_COUNTERS.items() if pos < len(raw)
                }
                row["status"] = "ok"
            else:
                row["status"] = "unexpected_length"
        if did == 0xF150 and row["status"] != "ok":
            break
    successes = sum(row["status"] == "ok" for row in section["records"][1:])
    if successes:
        section["status"] = "complete" if successes == len(requests) - 1 else "partial"
    return section


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ip", help="ENET gateway IPv4 address (default: discover)")
    parser.add_argument("--bind", help="Local ENET adapter IPv4 address")
    parser.add_argument("--selftest", action="store_true", help="Check bundled catalogs offline")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--start-stop", action="store_true", help="Read diesel MSA inhibition data only")
    modes.add_argument("--battery-only", action="store_true", help="Skip control-unit fault scan")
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
        "fault_scan": {"skipped": args.battery_only or args.start_stop},
        "interpretation": "N63/BDC candidate layouts; B47 meanings unverified",
        "records": [],
    }
    try:
        with core.Hsfz(str(ip), timeout=3.0, bind_ip=args.bind) as tester:
            if args.start_stop:
                report["interpretation"] = "MSA: estados actuales en bruto y contadores históricos por causa."
                report["start_stop"] = collect_msa(tester)
            else:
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
    if args.start_stop:
        msa = report.get("start_stop", {})
        presence = msa.get("presence", {})
        print("0x12 presencia (3E 00):", presence.get("status", "sin consultar"),
              presence.get("nrc", presence.get("detail", "")))
        print("DDE:", msa.get("variant") or "sin identificar")
        for row in msa.get("records", []):
            print(row["did"], row["label"], row["status"], row.get("nrc", row.get("index", row.get("raw_hex", ""))))
            for event in row.get("events", []):
                print(f"  Reducción de consumo: {event['day']:02d}/{event['month']:02d} (sin año)")
            if "registered_changes" in row:
                print("  Cambios registrados:", row["registered_changes"])
                print("  Último cambio: km =", row.get("last_change_km"),
                      "; día interno (origen desconocido) =", row.get("last_change_day_counter"))
            for cause, count in row.get("historical_counts", {}).items():
                print("  Historial:", cause, "=", count if count is not None else "sin dato")
        print("Informe:", args.out)
        return 0 if msa.get("status") in ("complete", "partial") else 1
    for row in report["records"]:
        print(row["module"], row["did"], row["status"], row["label"])
    print("Report:", args.out)
    print("Review the local report before sharing privately.")
    print("Candidate values are not validated B47 measurements.")
    return 0 if (any(row["status"] == "ok" for row in report["records"])
                 or report["fault_scan"].get("fault_reads_complete")) else 1


if __name__ == "__main__":
    raise SystemExit(main())
