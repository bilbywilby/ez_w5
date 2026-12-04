# ez_w5

[![CI](https://github.com/bilbywilby/ez_w5/actions/workflows/ci.yml/badge.svg)](../../actions)
[![License: MIT](https://img.shields.io/badge/license-MIT-purple.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](pyproject.toml)

> **Appliance control deck for Intel Atom Z8350 mini PCs** (W5 Pro and friends).
> For the box that sat in a drawer for years: restore it, tune it, watch it — over SSH, no GUI.

## Why this exists

A Cherry Trail Atom stick is a terrible general-purpose computer and an excellent
headless appliance — *if* it's set up properly. `ez_w5` turns "properly" into three
commands instead of a weekend of scattered forum posts:

- **`rescue`** — Day-0 restoration for a never-updated, never-tuned unit
- **`doctor`** — verify the box actually converged; CI-friendly exit codes
- **`tui`** — a live Textual dashboard: CPU/memory/disk probes, Docker services, logs

## Quickstart

```bash
pipx install ez-w5

# On a neglected unit (idempotent — safe to re-run):
ez-w5 rescue          # apt upgrade, microcode, fstrim, journald cap, zram, thermald
sudo reboot           # if rescue reports pending-reboot stages
ez-w5 doctor          # exit 0 = converged; anything red names the stage to re-run

ez-w5 tui             # live dashboard over SSH
```

Or start from a clean slate: `ez-w5 bootstrap` performs the Day-1 headless
Debian setup (zram, Docker, sysctl tuning, compose scaffolding).

## What rescue does (and refuses to do)

Seven checkpointed, idempotent stages, each snapshotted to
`/var/lib/ez_w5/rescue-backup-<timestamp>/` before anything is touched:

| Stage | What it does | Why it matters on this hardware |
|---|---|---|
| backup | snapshot packages, sysctl, disk/mem state | rescue is reversible |
| apt-update-upgrade | full upgrade with conf-old | old images miss CPU errata fixes |
| intel-microcode | microcode + thermald (reboot-applied) | Cherry Trail speculative-execution fixes |
| fstrim-eMMC | enable weekly trim + immediate `fstrim -av` | **highest-value step** — untrimmed eMMC crawls |
| journal-cap | cap journald at 100 MB + vacuum | years of logs eat the tiny eMMC |
| tuning | swappiness=120, vfs_cache_pressure=50, schedutil persisted via tmpfiles, zram (zstd, 50%) | appliance-grade responsiveness on 2–4 GB RAM |
| unattended-upgrades | security auto-patches | the box won't rot again |

**Policy: `rescue` never flashes BIOS/eMMC firmware.** There is no recovery path on
bricked Cherry Trail units; doctor reports the BIOS version and leaves flashing to you.

**Known boundary:** vendor images based on EOL releases (≤16.04-era) are too far gone for
in-place rescue. Doctor detects this via `/etc/os-release` and recommends reflashing.
Reflash → `bootstrap` → `doctor` is the supported path there. *(Gate ships as stage zero —
see HANDOVER.json roadmap.)*

## The dashboard

Keyboard-first (no mouse on an appliance):

| Key | Tab | Content |
|---|---|---|
| `1` | Overview | probe dots, temp sparkline (last 5 min), zram ratio, throttle count |
| `2` | Services | Docker compose table — `s` start, `x` stop, `R` restart, `L` logs |
| `3` | Pi-hole | FTL API poller: queries/min, blocked %, top clients *(in progress)* |
| `4` | Logs | journalctl -f + container logs |

Every probe returns a `ProbeResult`, never a raw value — a missing thermal zone
renders as a visible UNKNOWN row, never a crash or a lie. Probes are injected into
the app and doctor, so tests run on fakes with no hardware in CI.

## Architecture in one breath

`cli.py` (typer) → `tui/` (Textual) + `doctor.py` + `rescue.py`/`bootstrap.py`,
all reading through `probes/` (`cpu`, `memory`, `disk`, `docker_probe`, `pihole`),
plus `services.py` for compose lifecycle. Thresholds live in one place
(`tui/theme.py::THRESHOLDS`) so doctor, TUI, and future alerting can never disagree.
`DiskProbe` audits both **bytes and inodes** — overlay/thin-provisioned mounts can
show free space while inode exhaustion locks you out.

## Development

```bash
make dev     # venv + editable install
make test    # pytest + pytest-asyncio; fakes only, no hardware
make lint    # ruff
make run     # launch the TUI
```

Contributions welcome — see [CONTRIBUTING.md](CONTRIBUTING.md). Adding a probe =
implementing the `Probe` protocol and registering it; nothing else needs to know
it exists.

## License

MIT — see [LICENSE](LICENSE).
