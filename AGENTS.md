# AGENTS.md — BMW G30 520d B47 fork

## Scope and handoff (2026-12-07)
Work on `feature/b47-battery-diagnostics` in `b1nmar/m550-analyzer`. Preserve the original M550i/N63 functionality and upstream documentation. Read PROJECT.md and docs/ before changes. Do not merge to main or sync upstream automatically.

Owner's target: 2018 BMW G30 520d, B47 diesel, 190 hp, rear-wheel drive, automatic; MacBook Air M2, USB-C Ethernet and ENET cable. A standalone macOS arm64 executable is required: no Python, Homebrew, compiler, repository clone or development dependencies on the user's Mac. Build in GitHub Actions, not on the user's workstation.

Symptoms: Start/Stop enabled but engine does not stop automatically for months; age of vehicle 12 V battery unknown; key-fob low-battery warning persists after a cheap replacement cell. Do not conflate the two batteries. No physical B47 tests have been performed.

## Current implementation and CI
- `src/n63read/b47_battery.py`: candidate battery records (SOC, SOH, actual capacity, IBS voltage/current/temperature, voltage dip and quiescent-current histories, wake reason), automatic ENET discovery, JSON on Desktop; `--battery-only`, `--selftest`, `--ip`, `--bind`, `--out`.
- Candidate layouts originate from N63 and BDC catalogs; same length is not proof of B47 semantics. Keep raw replies and provisional labels. Do not invent IDs or decoded values. Battery replacement history and actual Start/Stop inhibition reason are not implemented/verified.
- Commit `2803de88a93e4bdb0d9ab6373ef9507d9475f473` added ECU sweep and fault report using core.probe and core.read_all_faults; includes raw status byte/flags, fault text, snapshots and extended counters where supported. The current default filters some never-failed catalog entries; review whether relevant states are lost, preserve raw status and distinguish actual/pending/confirmed/historical/unknown. Do not claim coverage of emissions permanent DTCs or every ECU until verified. BDC faults may help diagnose key warning.
- `.github/workflows/b47-macos.yml` builds via PyInstaller, tests help and catalog self-test, packages `g30-battery-macos-arm64` with SHA256SUMS. Runs #1/#2 succeeded; #3 (47821468194) failed with cancelled job even after retry, no confirmed source error. #4 (47825406200), expanded fault scan, was queued at last inspection. Recheck actual status and logs; no runner allocation is not a compiler error.
- Current self-test checks catalog presence only, not the new DTC path or physical compatibility.

## Non-negotiable safety and privacy
- Preserve the exact UDS allowlist 0x19, 0x22, 0x3E; restrict DTC subfunctions to read operations. Never clear faults, code, flash, run routines, actuate, bypass security or write to ECUs. No wider allowlist or opt-in write path for this fork.
- Only contact local ENET link; restrict discovery to the link-local interface and target. No telemetry, cloud sync, update downloads, credentials, VIN, GPS, paired devices, or unnecessary personal data in the diagnostic output. Review raw snapshots for sensitive fields; warn user to review before sharing. Do not upload vehicle reports to GitHub. No root/admin, persistence or disabling Gatekeeper.
- Owner is a CISO with a sensitive Mac. Successful compilation/checksum is not an audit. Review reachable code, imported package initializers, build hooks, workflow actions, dependencies and provenance; pin actions by verified commit SHA and build dependencies by verified versions/hashes, generate SBOM and provenance/attestation where supported. Treat upstream changes and all received data as untrusted. Do not claim security certification. Recommend isolated test environment rather than executing unaudited binaries on a sensitive host.

## Next tasks / acceptance criteria
1. Inspect CI jobs/logs and resolve actual errors. Verify native ARM64 artifact, checksum, offline self-tests and actual catalog lookup (including fault text/freeze fields). Do not fake a macOS build in Linux.
2. Add hardware-free tests using mocked HSFZ replies: battery missing/size/refused, DTC flags, active/stored/pending, malformed frames, empty versus refused/unreachable modules, interrupted connection, BDC key warning if a verified catalog entry exists, report privacy and write-service rejection. Preserve partial results and explicit coverage. Distinguish probe completion from successful diagnostic coverage; do not assume all modules present or absent.
3. Review DTC scan duration and safety (stationary car, engine off, ignition on, sufficient battery charge; bounded timeouts, stop on connection loss, no unnecessary polling). Keep report useful even with unsupported records. Label 0x12 as DDE candidate rather than V8 DME; don't assume bank 2 or xDrive. Keep existing N63 tests passing.
4. Update README / fork-specific documentation with commands, limitations, security review status and exact CI artifact link once verified. Run tests and report exact outcomes. No unsupported claim of B47 compatibility until owner tests on the car.
5. Provide one downloadable executable and simple instructions; only request physical car connection once offline validation/security review is documented. Ask owner to share the local JSON privately for analysis, not commit it.

Make small reviewable commits on this branch. Explain blockers and distinguish verified results from hypotheses. User communication in Spanish (Spain). 
