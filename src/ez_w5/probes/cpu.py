"""CPU probe: frequency, thermal zones, throttle history, governor."""
from __future__ import annotations

import pathlib

from ez_w5.probes import ProbeResult, Severity

_SYS_CPU = pathlib.Path("/sys/devices/system/cpu")
_THERMAL = pathlib.Path("/sys/class/thermal")
WARN_TEMP_C, CRIT_TEMP_C = 80.0, 95.0


class CpuProbe:
    name = "cpu"

    def run(self) -> ProbeResult:
        metrics: dict[str, float] = {}
        notes: list[str] = []

        temp = self._package_temp_c()
        if temp is not None:
            metrics["temp_c"] = temp
        else:
            notes.append("no usable thermal zone")

        freqs = self._median_freq_khz()
        if freqs is not None:
            metrics["freq_mhz"] = freqs / 1000.0

        throttles = self._throttle_counts()
        metrics.update({f"throttle_{k}": float(v) for k, v in throttles.items()})
        if throttles.get("status_throttle_count", 0) > 0:
            notes.append("thermal throttle events recorded")

        governor = self._governor()
        if governor and governor != "schedutil":
            notes.append(f"governor is '{governor}', recommend schedutil")

        severity = Severity.UNKNOWN if temp is None else (
            Severity.CRIT if temp >= CRIT_TEMP_C
            else Severity.WARN if temp >= WARN_TEMP_C else Severity.OK
        )
        return ProbeResult(self.name, severity, ", ".join(notes) or "nominal", metrics)

    @staticmethod
    def _package_temp_c() -> float | None:
        for zone in sorted(_THERMAL.glob("thermal_zone*/temp")):
            try:
                millis = int(zone.read_text().strip())
            except (OSError, ValueError):
                continue
            if 0 < millis < 200_000:
                return millis / 1000.0
        return None

    @staticmethod
    def _median_freq_khz() -> float | None:
        freqs = []
        for policy in sorted(_SYS_CPU.glob("cpu*/cpufreq/scaling_cur_freq")):
            try:
                freqs.append(int(policy.read_text().strip()))
            except (OSError, ValueError):
                continue
        return sum(freqs) / len(freqs) if freqs else None

    @staticmethod
    def _throttle_counts() -> dict[str, int]:
        out: dict[str, int] = {}
        seen: set[str] = set()
        for path in _SYS_CPU.glob("intel_pstate/*throttle*"):
            key = str(path)
            if key in seen:
                continue
            seen.add(key)
            try:
                out[path.name] = int(path.read_text().strip())
            except (OSError, ValueError):
                continue
        return out

    @staticmethod
    def _governor() -> str | None:
        try:
            return (_SYS_CPU / "cpu0/cpufreq/scaling_governor").read_text().strip()
        except OSError:
            return None
