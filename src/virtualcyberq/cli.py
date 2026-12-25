# SPDX-License-Identifier: BSD-3-Clause
"""The ``virtual-cyberq`` command-line entry point (DESIGN section 11).

Starts the device plane and admin plane on two ports over one shared
:class:`~virtualcyberq.core.simulation.Simulation`, optionally seeded, speed-
scaled, persona-set, and pre-loaded with a scenario::

    virtual-cyberq --device-port 8080 --admin-port 9000 --seed 42 \\
                   --scenario brisket_with_flaky_wifi --speed 600
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import os
import sys
import time
from collections.abc import Mapping
from typing import IO, Any, NoReturn

from virtualcyberq import __version__
from virtualcyberq.agentik_term import term as _aterm_mod
from virtualcyberq.core.personas import (
    DEFAULT_PERSONA,
    PERSONAS,
    get_persona,
    persona_choices,
)
from virtualcyberq.core.simulation import Simulation
from virtualcyberq.scenario import ScenarioRunner, builtin_names, load_builtin, load_scenario

__all__ = [
    "EmulatorStatusBar",
    "build_parser",
    "format_elapsed",
    "is_known_persona",
    "main",
]

#: Refresh period for the 10-frame braille live status region (100 ms).
STATUS_PERIOD_S = 0.1

aterm: Any = _aterm_mod

_PERSONA_ALIASES: dict[str, str] = {"2.2": "2.3", "3.0": "3.1"}


class _CliArgumentParser(argparse.ArgumentParser):
    """ArgumentParser that raises ValueError on parse failures for card rendering."""

    def error(self, message: str) -> NoReturn:
        raise ValueError(message)


def is_known_persona(fwver: str) -> bool:
    """Return whether ``fwver`` matches a registered persona or documented alias."""
    key = fwver.strip()
    return _PERSONA_ALIASES.get(key, key) in PERSONAS


def format_elapsed(seconds: float) -> str:
    """Format an elapsed wall-clock duration compactly (e.g. ``1.2s``, ``2m05s``)."""
    secs = max(0.0, float(seconds))
    if secs < 60.0:
        return f"{secs:.1f}s"
    mins, rem = divmod(int(secs), 60)
    if mins < 60:
        return f"{mins}m{rem:02d}s"
    hours, rem_m = divmod(mins, 60)
    return f"{hours}h{rem_m:02d}m"


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser for ``virtual-cyberq`` (zero-connection)."""
    parser = _CliArgumentParser(
        prog="virtual-cyberq",
        description="Run a virtual BBQ Guru CyberQ WiFi emulator.",
    )
    parser.add_argument(
        "--device-port",
        type=int,
        default=8080,
        help="Device-plane TCP port (default: 8080).",
    )
    parser.add_argument(
        "--admin-port",
        type=int,
        default=9000,
        help="Admin/control-plane TCP port (default: 9000).",
    )
    parser.add_argument(
        "--host",
        default="0.0.0.0",
        help="Bind address for both planes (default: 0.0.0.0).",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=0,
        help="RNG seed for deterministic fault/noise replay (default: 0).",
    )
    parser.add_argument(
        "--speed",
        type=float,
        default=1.0,
        help="Clock acceleration (sim-seconds per wall-second; 0 freezes).",
    )
    parser.add_argument(
        "--scenario",
        default=None,
        help="Builtin scenario name, YAML file path, or inline YAML to preload.",
    )
    parser.add_argument(
        "--persona",
        "--firmware",
        dest="persona",
        default=DEFAULT_PERSONA,
        metavar="FWVER",
        help=(
            f"Firmware version to emulate (default: {DEFAULT_PERSONA}; only 1.7 is "
            "byte-verified). Use --list-personas to see choices."
        ),
    )
    parser.add_argument(
        "--list-personas",
        action="store_true",
        help="List supported firmware personas and exit.",
    )
    parser.add_argument(
        "--list-scenarios",
        action="store_true",
        help="List shipped builtin scenarios and exit.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Check configuration, persona, and scenario without starting servers.",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Include ok rows in --check output.",
    )
    parser.add_argument(
        "--no-tick",
        action="store_true",
        help="Disable the background physics tick loop (manual stepping only).",
    )
    parser.add_argument(
        "--plain",
        action="store_true",
        help="Emit plain unstyled output without live redraws.",
    )
    parser.add_argument(
        "--json",
        dest="json_mode",
        action="store_true",
        help="Emit machine-readable JSON on stdout.",
    )
    parser.add_argument(
        "--no-color",
        action="store_true",
        help="Disable ANSI color escapes (also honors NO_COLOR).",
    )
    parser.add_argument(
        "--color",
        dest="force_color",
        action="store_true",
        help="Force ANSI color output unless --plain or --json is set.",
    )
    parser.add_argument(
        "--ascii",
        dest="ascii_mode",
        action="store_true",
        help="Use ASCII fallback glyphs instead of UTF-8.",
    )
    parser.add_argument(
        "--accessible",
        action="store_true",
        help="Disable live redraws and spinners (also honors CLI_ACCESSIBLE).",
    )
    parser.add_argument(
        "--version",
        action="store_true",
        help="Show virtual-cyberq version and exit.",
    )
    return parser


def _load_scenario_onto(sim: Simulation, source: str) -> ScenarioRunner:
    """Resolve a scenario source (builtin name or path/inline) and load it."""
    if "\n" not in source and "/" not in source and not source.endswith(".yaml"):
        try:
            scenario = load_builtin(source)
        except FileNotFoundError:
            scenario = load_scenario(source)
    else:
        scenario = load_scenario(source)
    return ScenarioRunner(sim, scenario)


def _make_term(
    *,
    env: Mapping[str, str] | None = None,
    out: IO[str] | None = None,
    err: IO[str] | None = None,
    plain: bool = False,
    no_color: bool = False,
    force_color: bool = False,
    ascii_mode: bool = False,
    accessible: bool = False,
) -> Any:
    """Construct an ``agentik_term.Term`` honoring flags and environment."""
    resolved_env = dict(os.environ if env is None else env)
    return aterm.Term(
        no_color=no_color,
        env=resolved_env,
        out=out if out is not None else sys.stdout,
        err=err if err is not None else sys.stderr,
        plain=plain,
        force_color=force_color,
        ascii_mode=ascii_mode,
        accessible=accessible,
        accessible_env="VIRTUAL_CYBERQ_ACCESSIBLE",
    )


def _emit_refusal(
    term: Any,
    *,
    label: str,
    state: str,
    thing: str = "",
    why: str = "",
    fix: str = "",
    rows: tuple[tuple[str, str], ...] = (),
) -> None:
    """Render a copy-safe refusal card on stderr with a 4-space indented fix line."""
    mode = term.mode(err=True)
    stream = term.err
    width = stream.width() if (stream.tty and mode.surface == aterm.SURFACE_SCREEN) else 0
    lines = aterm.format_refusal_card(
        label=label,
        thing=thing,
        state=state,
        why=why,
        rows=rows,
        fix=fix,
        next_command=bool(fix),
        mode=mode,
        width=width,
        command_openings=("virtual-cyberq",),
    )
    # Guarantee every fix command sits on its own 4-space indented copy-safe line,
    # even on Plain / non-TTY surfaces where format_refusal_card may inline short fixes.
    normalized: list[str] = []
    fix_clean = aterm.clean(fix)
    for line in lines:
        if (
            fix_clean
            and line.startswith("  fix")
            and fix_clean in line
            and not line.startswith("    ")
        ):
            normalized.append("  fix")
            normalized.append("    " + fix_clean)
        else:
            normalized.append(line)
    term.out.flush()
    for line in normalized:
        stream.write(line)
    stream.flush()


class EmulatorStatusBar:
    """Live emulator status bar backed by ``agentik_term.LiveRegion``.

    Uses the 10-frame braille spinner on interactive TTYs (ASCII ``| / - \\`` in
    ASCII mode) and degrades cleanly to static lines without redraw on non-TTY,
    ``NO_COLOR``, ``--plain``, ``CI``, ``TERM=dumb``, and accessible runs.
    """

    def __init__(
        self,
        sim: Simulation,
        *,
        host: str,
        device_port: int,
        admin_port: int,
        term: Any,
        persona_known: bool = True,
        width: int | None = None,
        install_signals: bool = True,
    ) -> None:
        self._sim = sim
        self._host = host
        self._device_port = device_port
        self._admin_port = admin_port
        self._term = term
        self._persona_known = persona_known
        self._started = time.monotonic()
        self._live = aterm.LiveRegion(
            stream=term.err,
            mode=term.mode(err=True),
            width=width,
            cursor=True,
            install_signals=install_signals,
        )

    @property
    def live(self) -> Any:
        """Underlying ``agentik_term.LiveRegion``."""
        return self._live

    def snapshot_detail(self) -> str:
        """Build the current emulator status summary string."""
        state = self._sim.state
        pit_temp = "OPEN" if state.cook.temp is None else f"{state.cook.temp / 10.0:.1f}F"
        pit_set = f"{state.cook.set / 10.0:.1f}F"
        fw = state.fwver
        return (
            f"device http://{self._host}:{self._device_port}  "
            f"admin http://{self._host}:{self._admin_port}/__admin/docs  "
            f"fw {fw}  pit {pit_temp}/{pit_set}"
        )

    def draw_once(self, *, elapsed_s: float | None = None) -> None:
        """Render one status frame into the live region."""
        elapsed = time.monotonic() - self._started if elapsed_s is None else elapsed_s
        # Unrecognized personas show static unknown (?) instead of spinning.
        state = "active" if self._persona_known else "unknown"
        self._live.update(
            "virtual-cyberq",
            state=state,
            elapsed=format_elapsed(elapsed),
            detail=self.snapshot_detail(),
        )

    def close(self, *, elapsed_s: float | None = None) -> None:
        """Finalize the live region and restore cursor visibility."""
        elapsed = time.monotonic() - self._started if elapsed_s is None else elapsed_s
        mode = self._term.mode(err=True)
        g = aterm.glyphs_for(mode)
        mark = aterm.paint_token(g.ok, aterm.TokenOK, mode)
        el = aterm.paint_token(format_elapsed(elapsed), aterm.TokenMuted, mode)
        self._live.close([f"{mark} virtual-cyberq stopped  {el}"])

    async def run(self, stop_event: asyncio.Event, period: float = STATUS_PERIOD_S) -> None:
        """Drive the live status region until ``stop_event`` is set."""
        try:
            self.draw_once()
            if not self._live._is_redrawing():
                await stop_event.wait()
                return
            while not stop_event.is_set():
                with contextlib.suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(stop_event.wait(), timeout=period)
                if not stop_event.is_set():
                    self.draw_once()
        finally:
            self.close()


def _validate_ports(device_port: int, admin_port: int) -> tuple[str, str, str] | None:
    """Return ``(thing, why, fix)`` on invalid ports, or ``None`` if valid."""
    if not (1 <= device_port <= 65535):
        return (
            f"--device-port {device_port}",
            "Port must be between 1 and 65535.",
            "virtual-cyberq --device-port 8080",
        )
    if not (1 <= admin_port <= 65535):
        return (
            f"--admin-port {admin_port}",
            "Port must be between 1 and 65535.",
            "virtual-cyberq --admin-port 9000",
        )
    if device_port == admin_port:
        return (
            f"port {device_port}",
            "Device plane and admin plane require distinct TCP ports.",
            f"virtual-cyberq --device-port {device_port} --admin-port {device_port + 1}",
        )
    return None


def _run_check(args: argparse.Namespace, term: Any) -> int:
    """Grade persona, port configuration, and optional scenario with 0/1/2/3 exits."""
    rows: list[dict[str, str]] = []
    outcomes: list[str] = []

    port_err = _validate_ports(args.device_port, args.admin_port)
    if port_err is not None:
        _thing, why, fix = port_err
        rows.append({"state": "fail", "name": "ports", "detail": why, "fix": fix})
        outcomes.append("fail")
    else:
        rows.append(
            {
                "state": "ok",
                "name": "ports",
                "detail": f"device {args.device_port}, admin {args.admin_port}",
            }
        )
        outcomes.append("ok")

    persona = get_persona(args.persona)
    if is_known_persona(args.persona):
        if persona.verified:
            rows.append(
                {
                    "state": "ok",
                    "name": "persona",
                    "detail": f"firmware {persona.fwver} byte-verified",
                }
            )
            outcomes.append("ok")
        else:
            rows.append(
                {
                    "state": "warn",
                    "name": "persona",
                    "detail": f"firmware {persona.fwver} documented, wire capture unverified",
                }
            )
            outcomes.append("warn")
    else:
        rows.append(
            {
                "state": "unknown",
                "name": "persona",
                "detail": f"firmware {args.persona} is not in the registered persona table",
                "fix": "virtual-cyberq --list-personas",
            }
        )
        outcomes.append("unknown")

    if args.scenario:
        sim = Simulation(seed=args.seed, speed=args.speed)
        sim.set_persona(args.persona)
        try:
            runner = _load_scenario_onto(sim, args.scenario)
            rows.append(
                {
                    "state": "ok",
                    "name": "scenario",
                    "detail": f"{runner.scenario.name} ({runner.total_steps} steps)",
                }
            )
            outcomes.append("ok")
        except (FileNotFoundError, ValueError, OSError) as exc:
            rows.append(
                {
                    "state": "fail",
                    "name": "scenario",
                    "detail": f"{args.scenario}: {exc}",
                    "fix": "virtual-cyberq --list-scenarios",
                }
            )
            outcomes.append("fail")

    exit_code: int = aterm.grade_exit(outcomes)
    if exit_code == aterm.EXIT_FAIL:
        grade = "broken"
    elif exit_code == aterm.EXIT_UNKNOWN:
        grade = "unknown"
    elif "warn" in outcomes:
        grade = "degraded"
    else:
        grade = "healthy"

    if args.json_mode:
        term.json({"grade": grade, "exit_code": exit_code, "checks": rows})
        return exit_code

    reading_rows = [
        {
            "state": row["state"],
            "label": row["name"],
            "finding": row["detail"],
            "fix": row.get("fix", ""),
        }
        for row in rows
    ]
    need = sum(1 for o in outcomes if o in ("fail", "warn"))
    unknown = sum(1 for o in outcomes if o == "unknown")
    passed = sum(1 for o in outcomes if o == "ok")
    more = "virtual-cyberq --check --all" if (not args.all and passed > 0) else ""

    term.reading(
        header="virtual-cyberq check",
        grade=grade,
        rows=reading_rows,
        need=need,
        unknown=unknown,
        passed=passed,
        more=more,
        all_rows=args.all,
        command_openings=("virtual-cyberq",),
    )
    term.out.flush()
    return exit_code


def main(
    argv: list[str] | None = None,
    *,
    env: Mapping[str, str] | None = None,
    out: IO[str] | None = None,
    err: IO[str] | None = None,
) -> int:
    """CLI entry point. Returns a process exit code (0/1/2/3).

    Args:
        argv: Argument vector (defaults to ``sys.argv[1:]``).
        env: Optional environment mapping (defaults to ``os.environ``).
        out: Optional stdout stream (defaults to ``sys.stdout``).
        err: Optional stderr stream (defaults to ``sys.stderr``).
    """
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    pre_plain = "--plain" in raw_argv
    pre_no_color = "--no-color" in raw_argv
    pre_force_color = "--color" in raw_argv
    pre_ascii = "--ascii" in raw_argv
    pre_accessible = "--accessible" in raw_argv

    parser = build_parser()
    try:
        args = parser.parse_args(raw_argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 0
    except ValueError as exc:
        term = _make_term(
            env=env,
            out=out,
            err=err,
            plain=pre_plain,
            no_color=pre_no_color,
            force_color=pre_force_color,
            ascii_mode=pre_ascii,
            accessible=pre_accessible,
        )
        _emit_refusal(
            term,
            label="usage",
            state="invalid arguments",
            why=str(exc),
            fix="virtual-cyberq --help",
        )
        return int(aterm.EXIT_USAGE)

    if args.json_mode and args.plain:
        term = _make_term(
            env=env,
            out=out,
            err=err,
            plain=True,
            no_color=args.no_color,
            ascii_mode=args.ascii_mode,
            accessible=args.accessible,
        )
        _emit_refusal(
            term,
            label="usage",
            state="conflicting output flags",
            why="Pass either --json or --plain, not both.",
            fix="virtual-cyberq --help",
        )
        return int(aterm.EXIT_USAGE)

    term = _make_term(
        env=env,
        out=out,
        err=err,
        plain=args.plain,
        no_color=args.no_color,
        force_color=args.force_color,
        ascii_mode=args.ascii_mode,
        accessible=args.accessible,
    )

    if args.version:
        if args.json_mode:
            term.json({"name": "virtual-cyberq", "version": __version__})
        else:
            term.out.write(f"virtual-cyberq {__version__}")
            term.out.flush()
        return int(aterm.EXIT_OK)

    if args.list_personas:
        entries = [
            {
                "fwver": fwver,
                "label": label,
                "status": "verified" if get_persona(fwver).verified else "documented",
            }
            for fwver, label in persona_choices()
        ]
        if args.json_mode:
            term.json({"personas": entries})
            return int(aterm.EXIT_OK)
        rows = [
            (
                "ok" if item["status"] == "verified" else "warn",
                [item["fwver"], item["label"], item["status"]],
                None,
            )
            for item in entries
        ]
        term.out.write("Supported firmware personas:")
        term.table(rows)
        term.out.flush()
        return int(aterm.EXIT_OK)

    if args.list_scenarios:
        names = list(builtin_names())
        if args.json_mode:
            term.json({"scenarios": names})
            return int(aterm.EXIT_OK)
        term.out.write("Builtin scenarios:")
        for name in names:
            term.out.write(f"  {name}")
        term.out.flush()
        return int(aterm.EXIT_OK)

    if args.check:
        return _run_check(args, term)

    port_err = _validate_ports(args.device_port, args.admin_port)
    if port_err is not None:
        thing, why, fix = port_err
        _emit_refusal(
            term,
            label="ports",
            thing=thing,
            state="refused",
            why=why,
            fix=fix,
        )
        return int(aterm.EXIT_USAGE)

    sim = Simulation(seed=args.seed, speed=args.speed)
    sim.set_persona(args.persona)
    if args.scenario:
        try:
            _load_scenario_onto(sim, args.scenario)
        except (FileNotFoundError, ValueError, OSError) as exc:
            _emit_refusal(
                term,
                label="scenario",
                thing=args.scenario,
                state="could not be loaded",
                why=str(exc),
                fix="virtual-cyberq --list-scenarios",
            )
            return int(aterm.EXIT_USAGE)

    from virtualcyberq.web.server import run_servers

    status_bar = EmulatorStatusBar(
        sim,
        host=args.host,
        device_port=args.device_port,
        admin_port=args.admin_port,
        term=term,
        persona_known=is_known_persona(args.persona),
    )
    log_level = "warning" if status_bar.live._is_redrawing() else "info"
    try:
        run_servers(
            sim,
            device_port=args.device_port,
            admin_port=args.admin_port,
            host=args.host,
            tick=not args.no_tick,
            log_level=log_level,
            status_task=status_bar.run,
        )
    except KeyboardInterrupt:  # pragma: no cover - interactive
        return int(aterm.EXIT_OK)
    return int(aterm.EXIT_OK)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
