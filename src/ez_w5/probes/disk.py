"""Dual-mount disk audit — bytes AND inodes (overlayfs lies about bytes alone)."""
from __future__ import annotations

import os
import pathlib

from ez_w5.probes import ProbeResult, Severity

INTERESTING_MOUNTS = ("/", "/var", "/opt", "/srv", "/boot")
WARN_PCT, CRIT_PCT = 80.0, 90.0


class DiskProbe:
    name = "disk"

    def run(self) -> ProbeResult:
        metrics: dict[str, float] = {}
        worst = Severity.OK
        notes: list[str] = []

        seen: set[str] = set()
        for line in pathlib.Path("/proc/mounts").read_text().splitlines():
            parts = line.split()
            if len(parts) < 3 or parts[1] not in INTERESTING_MOUNTS or parts[1] in seen:
                continue
            seen.add(parts[1])
            try:
                st = os.statvfs(parts[1])
            except OSError:
                continue

            if st.f_blocks > 0:
                used = 100.0 * (st.f_blocks - st.f_bavail) / st.f_blocks
                metrics[f"{parts[1]}:used_bytes_pct"] = round(used, 1)
                if used >= CRIT_PCT:
                    worst, _ = Severity.CRIT, notes.append(f"{parts[1]} {used:.0f}% full")
                elif used >= WARN_PCT and worst is not Severity.CRIT:
                    worst = Severity.WARN

            if st.f_files > 0:
                inodes = 100.0 * (st.f_files - st.f_ffree) / st.f_files
                metrics[f"{parts[1]}:inode_pct"] = round(inodes, 1)
                if inodes >= CRIT_PCT:
                    worst, _ = Severity.CRIT, notes.append(f"{parts[1]} inodes {inodes:.0f}%")

        return ProbeResult(self.name, worst, ", ".join(notes) or "all mounts healthy", metrics)
