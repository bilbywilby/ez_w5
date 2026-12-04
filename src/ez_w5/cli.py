"""ez-w5 command line interface."""
from __future__ import annotations

import sys

import typer

from ez_w5.doctor import EXIT_MAP, run_checks
from ez_w5.probes import Severity

app = typer.Typer(help="Appliance control deck for Intel Atom Z8350 mini PCs")

_COLORS = {Severity.OK: "green", Severity.WARN: "yellow", Severity.CRIT: "red", Severity.UNKNOWN: "bright_black"}

@app.callback()
def _root() -> None:
    """Manage appliance probes and convergence checks."""


@app.command()
def doctor() -> None:
    """Verify appliance convergence. Exit code reflects worst severity."""
    results = run_checks()
    for r in results:
        typer.secho(f"{r.severity.value:<8} {r.name:<26} {r.summary}", fg=_COLORS[r.severity])
    sys.exit(max(EXIT_MAP[r.severity] for r in results))

def main() -> None:
    app()

if __name__ == "__main__":
    main()
