"""ez-w5 command line interface."""
from __future__ import annotations

import sys

import typer

from ez_w5.doctor import EXIT_MAP, run_checks
from ez_w5.probes import ProbeResult, Severity, safe
from ez_w5.probes.cpu import CpuProbe
from ez_w5.probes.disk import DiskProbe

app = typer.Typer(help="Appliance control deck for Intel Atom Z8350 mini PCs")

_COLORS = {
    Severity.OK: "green",
    Severity.WARN: "yellow",
    Severity.CRIT: "red",
    Severity.UNKNOWN: "bright_black",
}


def _emit_probe_result(result: ProbeResult, *, show_metrics: bool = True) -> None:
    typer.secho(
        f"{result.severity.value:<8} {result.name:<26} {result.summary}",
        fg=_COLORS[result.severity],
    )
    if show_metrics and result.metrics:
        for key in sorted(result.metrics):
            typer.echo(f"  {key}: {result.metrics[key]}")


@app.callback()
def _root() -> None:
    """Manage appliance probes and convergence checks."""


@app.command()
def doctor() -> None:
    """Verify appliance convergence. Exit code reflects worst severity."""
    results = run_checks()
    for r in results:
        _emit_probe_result(r, show_metrics=False)
    sys.exit(max(EXIT_MAP[r.severity] for r in results))


@app.command()
def cpu() -> None:
    """Run read-only CPU thermal, frequency, throttle, and governor probe."""
    result = safe(CpuProbe())
    _emit_probe_result(result, show_metrics=True)
    sys.exit(EXIT_MAP[result.severity])


@app.command()
def disk() -> None:
    """Run read-only mount byte and inode utilization probe."""
    result = safe(DiskProbe())
    _emit_probe_result(result, show_metrics=True)
    sys.exit(EXIT_MAP[result.severity])


def main() -> None:
    app()


if __name__ == "__main__":
    main()
