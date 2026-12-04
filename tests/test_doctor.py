from __future__ import annotations

import pathlib
import subprocess
from unittest.mock import patch

import pytest
from typer.testing import CliRunner

from ez_w5 import doctor
from ez_w5.cli import app
from ez_w5.probes import Severity


def _cp(returncode: int = 0, stdout: str = "", stderr: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args=["cmd"], returncode=returncode, stdout=stdout, stderr=stderr)


class _FakePath:
    """Minimal Path stand-in supporting read_text, exists, and glob."""

    _files: dict[str, str] = {}
    _globs: dict[tuple[str, str], list["_FakePath"]] = {}

    def __init__(self, raw: str) -> None:
        self._raw = raw

    def __truediv__(self, other: str) -> "_FakePath":
        joined = f"{self._raw.rstrip('/')}/{other.lstrip('/')}"
        return _FakePath(joined)

    def exists(self) -> bool:
        return self._raw in self._files

    def read_text(self, encoding: str = "utf-8") -> str:
        if self._raw not in self._files:
            raise FileNotFoundError(self._raw)
        return self._files[self._raw]

    def glob(self, pattern: str) -> list["_FakePath"]:
        return list(self._globs.get((self._raw, pattern), []))

    def __str__(self) -> str:
        return self._raw


def _check_fn(name: str):
    for check_name, fn in doctor.CHECKS:
        if check_name == name:
            return fn
    raise KeyError(f"Check not registered: {name}")


def test_registered_checks_count_and_unique_names() -> None:
    names = [name for name, _ in doctor.CHECKS]
    assert len(names) == 10
    assert len(set(names)) == 10


@pytest.mark.parametrize(
    ("os_release", "expected_sev"),
    [
        ("ID=debian\nVERSION_ID=12\n", Severity.OK),
        ("ID=ubuntu\nVERSION_ID=22.04\n", Severity.OK),
        ("ID=debian\nVERSION_ID=10\n", Severity.CRIT),
        ("ID=ubuntu\nVERSION_ID=18.04\n", Severity.CRIT),
        ("ID=alpine\nVERSION_ID=3.20\n", Severity.WARN),
        ("ID=debian\nVERSION_ID=not-a-version\n", Severity.UNKNOWN),
    ],
)
def test_distro_check(os_release: str, expected_sev: Severity) -> None:
    _FakePath._files = {"/etc/os-release": os_release}
    _FakePath._globs = {}
    with patch.object(doctor.pathlib, "Path", _FakePath):
        sev, _ = _check_fn("distribution supported")()
    assert sev is expected_sev


def test_distro_missing_file_returns_unknown() -> None:
    _FakePath._files = {}
    _FakePath._globs = {}
    with patch.object(doctor.pathlib, "Path", _FakePath):
        sev, _ = _check_fn("distribution supported")()
    assert sev is Severity.UNKNOWN


def test_zram_check_states() -> None:
    _FakePath._files = {"/sys/block/zram0": "", "/sys/block/zram0/mm_stat": "2048 1024\n"}
    with patch.object(doctor.pathlib, "Path", _FakePath):
        assert _check_fn("zram active")()[0] is Severity.OK

    _FakePath._files = {"/sys/block/zram0": "", "/sys/block/zram0/mm_stat": "corrupt\n"}
    with patch.object(doctor.pathlib, "Path", _FakePath):
        assert _check_fn("zram active")()[0] is Severity.WARN

    _FakePath._files = {}
    with patch.object(doctor.pathlib, "Path", _FakePath):
        assert _check_fn("zram active")()[0] is Severity.CRIT


def test_governor_check_states() -> None:
    gov_path = "/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor"
    _FakePath._files = {gov_path: "schedutil\n"}
    with patch.object(doctor.pathlib, "Path", _FakePath):
        assert _check_fn("cpu governor schedutil")()[0] is Severity.OK

    _FakePath._files = {gov_path: "performance\n"}
    with patch.object(doctor.pathlib, "Path", _FakePath):
        assert _check_fn("cpu governor schedutil")()[0] is Severity.WARN

    _FakePath._files = {}
    with patch.object(doctor.pathlib, "Path", _FakePath):
        assert _check_fn("cpu governor schedutil")()[0] is Severity.UNKNOWN


def test_throttle_check_states() -> None:
    p1 = _FakePath("/sys/devices/system/cpu/intel_pstate/pkg_throttle_count")
    _FakePath._globs = {("/sys/devices/system/cpu", "intel_pstate/*throttle_count"): [p1]}

    _FakePath._files = {str(p1): "0\n"}
    with patch.object(doctor.pathlib, "Path", _FakePath):
        assert _check_fn("thermal throttling")()[0] is Severity.OK

    _FakePath._files = {str(p1): "250\n"}
    with patch.object(doctor.pathlib, "Path", _FakePath):
        assert _check_fn("thermal throttling")()[0] is Severity.WARN

    _FakePath._files = {str(p1): "1500\n"}
    with patch.object(doctor.pathlib, "Path", _FakePath):
        assert _check_fn("thermal throttling")()[0] is Severity.CRIT


def test_dns_port_check_states() -> None:
    with patch.object(doctor, "_sh", return_value=_cp(0, "UNCONN 0 0 0.0.0.0:53\n")):
        assert _check_fn("port 53 free")()[0] is Severity.OK

    with patch.object(doctor, "_sh", return_value=_cp(0, "UNCONN 0 0 127.0.0.53:53\n")):
        assert _check_fn("port 53 free")()[0] is Severity.CRIT

    with patch.object(doctor, "_sh", return_value=_cp(1, "")):
        assert _check_fn("port 53 free")()[0] is Severity.UNKNOWN


def test_autoup_check_states() -> None:
    def fake_sh(cmd: str):
        if "dpkg -l" in cmd:
            return _cp(0)
        if "systemctl is-enabled" in cmd:
            return _cp(0)
        return _cp(1)

    with patch.object(doctor, "_sh", side_effect=fake_sh):
        assert _check_fn("unattended-upgrades enabled")()[0] is Severity.OK

    with patch.object(doctor, "_sh", return_value=_cp(1)):
        assert _check_fn("unattended-upgrades enabled")()[0] is Severity.WARN


def test_fstrim_check_states() -> None:
    with patch.object(doctor, "_systemd_available", return_value=False):
        assert _check_fn("fstrim.timer enabled")()[0] is Severity.UNKNOWN

    with (
        patch.object(doctor, "_systemd_available", return_value=True),
        patch.object(doctor, "_sh", return_value=_cp(0)),
    ):
        assert _check_fn("fstrim.timer enabled")()[0] is Severity.OK

    with (
        patch.object(doctor, "_systemd_available", return_value=True),
        patch.object(doctor, "_sh", return_value=_cp(1)),
    ):
        assert _check_fn("fstrim.timer enabled")()[0] is Severity.CRIT


def test_microcode_check_states() -> None:
    with patch.object(doctor, "_sh", return_value=_cp(0)):
        assert _check_fn("microcode current")()[0] is Severity.OK

    with patch.object(doctor, "_sh", return_value=_cp(1)):
        assert _check_fn("microcode current")()[0] is Severity.WARN


def test_journal_check_states() -> None:
    with patch.object(doctor, "_sh", return_value=_cp(0, "Archived and active journals take up 100.0M in the file system.")):
        assert _check_fn("journald capped")()[0] is Severity.OK

    with patch.object(doctor, "_sh", return_value=_cp(0, "Archived and active journals take up 512.0M in the file system.")):
        assert _check_fn("journald capped")()[0] is Severity.WARN

    with patch.object(doctor, "_sh", return_value=_cp(1, "")):
        assert _check_fn("journald capped")()[0] is Severity.UNKNOWN


def test_thermald_check_states() -> None:
    with patch.object(doctor, "_sh", return_value=_cp(0)):
        assert _check_fn("thermald active")()[0] is Severity.OK

    with patch.object(doctor, "_sh", return_value=_cp(3)):
        assert _check_fn("thermald active")()[0] is Severity.WARN


def test_run_checks_deduplicates_and_isolates_exceptions() -> None:
    def boom() -> tuple[Severity, str]:
        raise RuntimeError("boom")

    fake_checks = [
        ("dup_check", lambda: (Severity.OK, "first")),
        ("dup_check", lambda: (Severity.CRIT, "second")),
        ("err_check", boom),
    ]
    with patch.object(doctor, "CHECKS", fake_checks):
        results = doctor.run_checks()

    assert [(r.name, r.severity, r.summary) for r in results] == [
        ("dup_check", Severity.OK, "first"),
        ("err_check", Severity.UNKNOWN, "check error: boom"),
    ]


def test_cli_doctor_exit_codes() -> None:
    runner = CliRunner()

    ok_results = [doctor.ProbeResult(name="c1", severity=Severity.OK, summary="ok")]
    with patch("ez_w5.cli.run_checks", return_value=ok_results):
        res = runner.invoke(app, ["doctor"])
    assert res.exit_code == 0

    crit_results = [doctor.ProbeResult(name="c1", severity=Severity.CRIT, summary="bad")]
    with patch("ez_w5.cli.run_checks", return_value=crit_results):
        res = runner.invoke(app, ["doctor"])
    assert res.exit_code == 2
