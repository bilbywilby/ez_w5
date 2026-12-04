"""ez_w5 doctor — verify convergence. Exit 0/1/2 = ok/warn/crit."""
from __future__ import annotations

import pathlib
import shutil
import subprocess
from typing import Callable

from ez_w5.probes import ProbeResult, Severity

SUPPORTED_FLOOR = {"debian": 11, "ubuntu": 2004}
CheckFn = Callable[[], tuple[Severity, str]]


def _sh(cmd: str) -> subprocess.CompletedProcess[str]:
    prefix = ["sudo"] if shutil.which("sudo") else []
    return subprocess.run(
        [*prefix, *cmd.split()],
        capture_output=True,
        text=True,
        timeout=120,
    )


def _systemd_available() -> bool:
    return shutil.which("systemctl") is not None and _sh("systemctl --version").returncode == 0


CHECKS: list[tuple[str, CheckFn]] = []


def check(name: str) -> Callable[[CheckFn], CheckFn]:
    def deco(fn: CheckFn) -> CheckFn:
        CHECKS.append((name, fn))
        return fn

    return deco


@check("distribution supported")
def _distro() -> tuple[Severity, str]:
    os_release = pathlib.Path("/etc/os-release")
    try:
        lines = os_release.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        return Severity.UNKNOWN, f"/etc/os-release unreadable ({exc.strerror or exc})"

    info: dict[str, str] = {}
    for line in lines:
        k, _, v = line.partition("=")
        if k:
            info[k] = v.strip().strip('"')

    distro, ver = info.get("ID", ""), info.get("VERSION_ID", "")
    floor = SUPPORTED_FLOOR.get(distro)
    if floor is None:
        return Severity.WARN, f"{distro or 'unknown'} unknown — rescue unsupported, reflash advised"
    try:
        numeric_ver = int(float(ver.replace(".", "")))
    except ValueError:
        return Severity.UNKNOWN, f"unparseable VERSION_ID: {ver}"

    if numeric_ver < floor:
        return Severity.CRIT, f"{distro} {ver} is below supported floor — reflash, do not rescue"
    return Severity.OK, f"{distro} {ver}"


@check("zram active")
def _zram() -> tuple[Severity, str]:
    if not pathlib.Path("/sys/block/zram0").exists():
        return Severity.CRIT, "no zram device — run rescue stage 'tuning'"
    try:
        fields = pathlib.Path("/sys/block/zram0/mm_stat").read_text(encoding="utf-8").split()
        ratio = int(fields[0]) / max(int(fields[1]), 1)
        return Severity.OK, f"ratio {ratio:.2f}x"
    except (OSError, IndexError, ValueError):
        return Severity.WARN, "zram present but mm_stat unreadable"


@check("cpu governor schedutil")
def _governor() -> tuple[Severity, str]:
    try:
        gov = (
            pathlib.Path("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor")
            .read_text(encoding="utf-8")
            .strip()
        )
    except OSError:
        return Severity.UNKNOWN, "cpufreq not exposed"
    return (Severity.OK, gov) if gov == "schedutil" else (Severity.WARN, f"'{gov}' — see rescue")


@check("thermal throttling")
def _throttle() -> tuple[Severity, str]:
    total = 0
    for p in pathlib.Path("/sys/devices/system/cpu").glob("intel_pstate/*throttle_count"):
        try:
            total += int(p.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            pass
    if total == 0:
        return Severity.OK, "no throttle events"
    return (Severity.WARN if total < 1000 else Severity.CRIT), f"{total} throttle events recorded"


@check("port 53 free")
def _dns_port() -> tuple[Severity, str]:
    r = _sh("ss -lun")
    if r.returncode != 0:
        return Severity.UNKNOWN, "ss unavailable or failed"
    if "127.0.0.53" in r.stdout:
        return Severity.CRIT, "systemd-resolved stub squatting on :53"
    return Severity.OK, "port 53 available"


@check("unattended-upgrades enabled")
def _autoup() -> tuple[Severity, str]:
    installed = _sh("dpkg -l unattended-upgrades").returncode == 0
    timer = _sh("systemctl is-enabled apt-daily-upgrade.timer").returncode == 0
    return (
        (Severity.OK, "active")
        if installed and timer
        else (Severity.WARN, "not enabled — box will rot again without it")
    )


@check("fstrim.timer enabled")
def _fstrim() -> tuple[Severity, str]:
    if not _systemd_available():
        return Severity.UNKNOWN, "systemd not present (non-appliance host?)"
    ok = _sh("systemctl is-enabled fstrim.timer").returncode == 0
    return (
        (Severity.OK, "weekly trim scheduled")
        if ok
        else (Severity.CRIT, "eMMC will degrade without periodic TRIM")
    )


@check("microcode current")
def _microcode() -> tuple[Severity, str]:
    ok = _sh("dpkg -l intel-microcode").returncode == 0
    return (
        (Severity.OK, "installed")
        if ok
        else (Severity.WARN, "not installed — Cherry Trail errata unfixed")
    )


@check("journald capped")
def _journal() -> tuple[Severity, str]:
    r = _sh("journalctl --disk-usage")
    usage = r.stdout.strip()
    if r.returncode != 0 or not usage:
        return Severity.UNKNOWN, "journalctl unavailable or gave no output"
    first_tok = usage.split()[0]
    if first_tok.startswith("99"):
        return Severity.OK, usage
    for tok in usage.split():
        if tok.endswith("M") and tok[:-1].replace(".", "", 1).isdigit():
            if float(tok[:-1]) <= 100.0:
                return Severity.OK, usage
    return Severity.WARN, f"{usage} uncapped — see rescue"


@check("thermald active")
def _thermald() -> tuple[Severity, str]:
    ok = _sh("systemctl is-active thermald").returncode == 0
    return (Severity.OK, "running") if ok else (Severity.WARN, "not running")


def run_checks() -> list[ProbeResult]:
    out: list[ProbeResult] = []
    seen_checks: set[str] = set()
    for name, fn in CHECKS:
        if name in seen_checks:
            continue
        seen_checks.add(name)
        try:
            sev, note = fn()
        except Exception as exc:
            sev, note = Severity.UNKNOWN, f"check error: {exc}"
        out.append(ProbeResult(name=name, severity=sev, summary=note))
    return out


EXIT_MAP = {
    Severity.OK: 0,
    Severity.UNKNOWN: 0,
    Severity.WARN: 1,
    Severity.CRIT: 2,
}
