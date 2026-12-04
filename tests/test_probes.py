from __future__ import annotations

import os
import types
from pathlib import Path
from unittest.mock import patch

from typer.testing import CliRunner

from ez_w5.cli import app
from ez_w5.probes import ProbeResult, Severity, safe
from ez_w5.probes.cpu import CpuProbe
from ez_w5.probes.disk import DiskProbe


def test_safe_degrades_exception_to_unknown() -> None:
    class _BrokenProbe:
        name = "broken"

        def run(self) -> ProbeResult:
            raise OSError("sysfs read error")

    res = safe(_BrokenProbe())
    assert res.name == "broken"
    assert res.severity is Severity.UNKNOWN
    assert "sysfs read error" in res.summary


def test_cpu_probe_nominal_and_throttle_notes(tmp_path: Path) -> None:
    thermal_dir = tmp_path / "thermal"
    zone0 = thermal_dir / "thermal_zone0"
    zone0.mkdir(parents=True)
    (zone0 / "temp").write_text("54250\n", encoding="utf-8")

    sys_cpu = tmp_path / "cpu"
    policy0 = sys_cpu / "cpu0" / "cpufreq"
    policy0.mkdir(parents=True)
    (policy0 / "scaling_cur_freq").write_text("1440000\n", encoding="utf-8")
    (policy0 / "scaling_governor").write_text("schedutil\n", encoding="utf-8")

    pstate = sys_cpu / "intel_pstate"
    pstate.mkdir(parents=True)
    (pstate / "status_throttle_count").write_text("3\n", encoding="utf-8")

    with (
        patch("ez_w5.probes.cpu._THERMAL", thermal_dir),
        patch("ez_w5.probes.cpu._SYS_CPU", sys_cpu),
    ):
        res = CpuProbe().run()

    assert res.severity is Severity.OK
    assert res.metrics["temp_c"] == 54.25
    assert res.metrics["freq_mhz"] == 1440.0
    assert res.metrics["throttle_status_throttle_count"] == 3.0
    assert "thermal throttle events recorded" in res.summary


def test_cpu_probe_thresholds_and_missing_thermal(tmp_path: Path) -> None:
    thermal_dir = tmp_path / "thermal"
    zone0 = thermal_dir / "thermal_zone0"
    zone0.mkdir(parents=True)

    sys_cpu = tmp_path / "cpu"
    gov_dir = sys_cpu / "cpu0" / "cpufreq"
    gov_dir.mkdir(parents=True)
    (gov_dir / "scaling_governor").write_text("performance\n", encoding="utf-8")

    with (
        patch("ez_w5.probes.cpu._THERMAL", thermal_dir),
        patch("ez_w5.probes.cpu._SYS_CPU", sys_cpu),
    ):
        (zone0 / "temp").write_text("82000\n", encoding="utf-8")
        warn_res = CpuProbe().run()
        assert warn_res.severity is Severity.WARN
        assert "governor is 'performance'" in warn_res.summary

        (zone0 / "temp").write_text("96000\n", encoding="utf-8")
        crit_res = CpuProbe().run()
        assert crit_res.severity is Severity.CRIT

    empty_thermal = tmp_path / "no_thermal"
    empty_thermal.mkdir()
    with (
        patch("ez_w5.probes.cpu._THERMAL", empty_thermal),
        patch("ez_w5.probes.cpu._SYS_CPU", sys_cpu),
    ):
        unk_res = CpuProbe().run()
        assert unk_res.severity is Severity.UNKNOWN
        assert "no usable thermal zone" in unk_res.summary


def test_disk_probe_bytes_and_inodes(tmp_path: Path) -> None:
    mounts_file = tmp_path / "mounts"
    mounts_file.write_text(
        "overlay / overlay rw 0 0\n"
        "/dev/mmcblk0p2 /var ext4 rw 0 0\n"
        "tmpfs /tmp tmpfs rw 0 0\n",
        encoding="utf-8",
    )

    def fake_statvfs(path: str):
        if path == "/":
            return types.SimpleNamespace(
                f_blocks=100,
                f_bavail=50,
                f_files=100,
                f_ffree=80,
            )
        if path == "/var":
            return types.SimpleNamespace(
                f_blocks=100,
                f_bavail=5,
                f_files=100,
                f_ffree=2,
            )
        raise OSError(f"unexpected path {path}")

    real_path_cls = Path

    class _PatchedPath(type(Path())):
        def __new__(cls, *args, **kwargs):
            if args and str(args[0]) == "/proc/mounts":
                return real_path_cls(mounts_file)
            return real_path_cls(*args, **kwargs)

    with (
        patch("ez_w5.probes.disk.pathlib.Path", _PatchedPath),
        patch.object(os, "statvfs", side_effect=fake_statvfs),
    ):
        res = DiskProbe().run()

    assert res.severity is Severity.CRIT
    assert res.metrics["/:used_bytes_pct"] == 50.0
    assert res.metrics["/var:used_bytes_pct"] == 95.0
    assert res.metrics["/var:inode_pct"] == 98.0
    assert "/var 95% full" in res.summary
    assert "/var inodes 98%" in res.summary


def test_cli_cpu_and_disk_subcommands() -> None:
    runner = CliRunner()

    cpu_ok = ProbeResult(
        name="cpu",
        severity=Severity.OK,
        summary="nominal",
        metrics={"temp_c": 48.0, "freq_mhz": 1440.0},
    )
    with patch("ez_w5.cli.safe", return_value=cpu_ok):
        res = runner.invoke(app, ["cpu"])
    assert res.exit_code == 0
    assert "temp_c: 48.0" in res.stdout

    disk_warn = ProbeResult(
        name="disk",
        severity=Severity.WARN,
        summary="/var 82% full",
        metrics={"/var:used_bytes_pct": 82.0},
    )
    with patch("ez_w5.cli.safe", return_value=disk_warn):
        res = runner.invoke(app, ["disk"])
    assert res.exit_code == 1
    assert "/var:used_bytes_pct: 82.0" in res.stdout
