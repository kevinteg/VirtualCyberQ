# SPDX-License-Identifier: BSD-3-Clause
"""Tests for VirtualCyberQ CLI UX conformance (agentik_term)."""

from __future__ import annotations

import io
import json
import re
from typing import Any

import pytest

from virtualcyberq.agentik_term import term as aterm
from virtualcyberq.cli import EmulatorStatusBar, main
from virtualcyberq.core.simulation import Simulation

_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_BRAILLE_10 = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"


class _TtyBuffer(io.StringIO):
    """In-memory stream that simulates a TTY when requested."""

    def __init__(self, *, tty: bool = True) -> None:
        super().__init__()
        self._tty = tty

    def isatty(self) -> bool:
        return self._tty


def _run(
    argv: list[str],
    *,
    env: dict[str, str] | None = None,
    tty: bool = False,
) -> tuple[int, str, str]:
    out = _TtyBuffer(tty=tty)
    err = _TtyBuffer(tty=tty)
    code = main(argv, env=env if env is not None else {}, out=out, err=err)
    return code, out.getvalue(), err.getvalue()


class TestZeroConnectionMetadata:
    def test_help_exits_zero_without_connecting(self, capsys: pytest.CaptureFixture[str]) -> None:
        code = main(["--help"], env={})
        captured = capsys.readouterr()
        assert code == 0
        assert "virtual-cyberq" in captured.out
        assert "\u2014" not in captured.out

    def test_version_exits_zero(self) -> None:
        code, out, err = _run(["--version"])
        assert code == 0
        assert out.startswith("virtual-cyberq ")
        assert err == ""

    def test_version_json_is_valid_and_ansi_free(self) -> None:
        code, out, err = _run(["--version", "--json"], tty=True)
        assert code == 0
        assert err == ""
        assert not _ANSI_RE.search(out)
        data = json.loads(out)
        assert data["name"] == "virtual-cyberq"
        assert "version" in data

    def test_list_scenarios(self) -> None:
        code, out, err = _run(["--list-scenarios"])
        assert code == 0
        assert err == ""
        assert "brisket_with_flaky_wifi" in out


class TestRefusalCardsAndNoColor:
    def test_missing_scenario_renders_refusal_card_with_indented_fix(self) -> None:
        code, out, err = _run(["--scenario", "does_not_exist_xyz"])
        assert code == 2
        assert out == ""
        assert "does_not_exist_xyz" in err
        assert "    virtual-cyberq --list-scenarios" in err.splitlines()
        assert "\u2014" not in err

    def test_screen_refusal_card_uses_left_rail_and_visible_equals_no_color(self) -> None:
        screen_env = {"TERM": "xterm-256color", "COLUMNS": "80", "LANG": "en_US.UTF-8"}
        no_color_env = dict(screen_env, NO_COLOR="1")

        code_s, _, err_screen = _run(["--scenario", "missing_case"], env=screen_env, tty=True)
        code_n, _, err_nocolor = _run(["--scenario", "missing_case"], env=no_color_env, tty=True)

        assert code_s == 2
        assert code_n == 2
        assert _ANSI_RE.search(err_screen)
        assert not _ANSI_RE.search(err_nocolor)
        assert "\u2502" in err_nocolor
        assert "    virtual-cyberq --list-scenarios" in err_nocolor.splitlines()
        # Truth invariant: Visible(Screen) == NO_COLOR byte-for-byte.
        assert aterm.visible(err_screen) == err_nocolor

    def test_visible_screen_equals_no_color_for_list_personas(self) -> None:
        screen_env = {"TERM": "xterm-256color", "COLUMNS": "80", "LANG": "en_US.UTF-8"}
        no_color_env = dict(screen_env, NO_COLOR="1")

        code_s, out_s, _ = _run(["--list-personas"], env=screen_env, tty=True)
        code_n, out_n, _ = _run(["--list-personas"], env=no_color_env, tty=True)

        assert code_s == 0
        assert code_n == 0
        assert _ANSI_RE.search(out_s)
        assert not _ANSI_RE.search(out_n)
        assert aterm.visible(out_s) == out_n

    def test_visible_screen_equals_no_color_for_check_reading(self) -> None:
        screen_env = {"TERM": "xterm-256color", "COLUMNS": "80", "LANG": "en_US.UTF-8"}
        no_color_env = dict(screen_env, NO_COLOR="1")

        code_s, out_s, _ = _run(["--check", "--persona", "9.9"], env=screen_env, tty=True)
        code_n, out_n, _ = _run(["--check", "--persona", "9.9"], env=no_color_env, tty=True)

        assert code_s == 3
        assert code_n == 3
        assert _ANSI_RE.search(out_s)
        assert not _ANSI_RE.search(out_n)
        assert aterm.visible(out_s) == out_n

    def test_same_ports_refused_with_fix(self) -> None:
        code, _, err = _run(["--device-port", "8080", "--admin-port", "8080"])
        assert code == 2
        assert "    virtual-cyberq --device-port 8080 --admin-port 8081" in err.splitlines()


class TestCheckAndUnknownExit:
    def test_verified_persona_exits_zero(self) -> None:
        code, out, err = _run(["--check", "--persona", "1.7"])
        assert code == 0
        assert err == ""
        assert "healthy" in out
        assert "2 pass" in out
        assert "virtual-cyberq --check --all" in out

    def test_check_all_renders_row_labels_and_findings(self) -> None:
        code, out, err = _run(["--check", "--all", "--persona", "1.7"])
        assert code == 0
        assert err == ""
        assert "ports" in out
        assert "device 8080, admin 9000" in out
        assert "persona" in out
        assert "firmware 1.7 byte-verified" in out

    def test_unrecognized_persona_unknown_never_exits_zero(self) -> None:
        code, out, err = _run(["--check", "--persona", "9.9"])
        assert code == 3
        assert err == ""
        assert "?" in out
        assert "unknown" in out
        assert "nothing needs you" not in out
        assert "1 check could not be read" in out
        assert "persona" in out
        assert "firmware 9.9" in out

    def test_unrecognized_persona_json_preserves_exit_3(self) -> None:
        code, out, err = _run(["--check", "--persona", "9.9", "--json"])
        assert code == 3
        assert err == ""
        assert not _ANSI_RE.search(out)
        payload: dict[str, Any] = json.loads(out)
        assert payload["grade"] == "unknown"
        assert payload["exit_code"] == 3

    def test_fail_outranks_unknown(self) -> None:
        code, out, _ = _run(["--check", "--persona", "9.9", "--scenario", "missing_xyz"])
        assert code == 1
        assert "nothing needs you" not in out
        assert "1 check needs you" in out
        assert "scenario" in out
        assert "missing_xyz" in out


class TestEmulatorLiveStatusBar:
    def test_tty_uses_10_frame_braille_spinner_dec2026_and_restores_cursor(self) -> None:
        sim = Simulation(seed=1, speed=1.0)
        err = _TtyBuffer(tty=True)
        out = _TtyBuffer(tty=True)
        env = {"TERM": "xterm-256color", "COLUMNS": "120", "LANG": "en_US.UTF-8"}
        term = aterm.Term(env=env, out=out, err=err)
        bar = EmulatorStatusBar(
            sim,
            host="127.0.0.1",
            device_port=8080,
            admin_port=9000,
            term=term,
            width=120,
            install_signals=False,
        )
        for i in range(10):
            bar.draw_once(elapsed_s=i * 0.1)
        bar.close(elapsed_s=1.0)

        raw = err.getvalue()
        assert aterm.SYNC_BEGIN in raw
        assert aterm.SYNC_END in raw
        assert aterm.HIDE_CURSOR in raw
        assert aterm.SHOW_CURSOR in raw
        assert "\x1b[?1049h" not in raw
        visible_text = aterm.visible(raw)
        for frame_char in _BRAILLE_10:
            assert frame_char in visible_text

    def test_unknown_persona_never_spins_in_status_bar(self) -> None:
        sim = Simulation(seed=1, speed=1.0)
        sim.set_persona("9.9")
        err = _TtyBuffer(tty=True)
        out = _TtyBuffer(tty=True)
        env = {"TERM": "xterm-256color", "COLUMNS": "120", "LANG": "en_US.UTF-8"}
        term = aterm.Term(env=env, out=out, err=err)
        bar = EmulatorStatusBar(
            sim,
            host="127.0.0.1",
            device_port=8080,
            admin_port=9000,
            term=term,
            persona_known=False,
            width=120,
            install_signals=False,
        )
        bar.draw_once(elapsed_s=0.1)
        bar.draw_once(elapsed_s=0.2)
        bar.close(elapsed_s=0.3)

        visible_text = aterm.visible(err.getvalue())
        assert "?" in visible_text
        for frame_char in _BRAILLE_10:
            assert frame_char not in visible_text

    @pytest.mark.parametrize(
        ("env_override", "plain", "tty"),
        [
            ({"CI": "1", "TERM": "xterm-256color"}, False, True),
            ({"TERM": "dumb"}, False, True),
            ({"CLI_ACCESSIBLE": "1", "TERM": "xterm-256color"}, False, True),
            ({"VIRTUAL_CYBERQ_ACCESSIBLE": "1", "TERM": "xterm-256color"}, False, True),
            ({"TERM": "xterm-256color"}, True, True),
            ({"TERM": "xterm-256color"}, False, False),
        ],
    )
    def test_redraw_suppressed_on_degraded_surfaces(
        self,
        env_override: dict[str, str],
        plain: bool,
        tty: bool,
    ) -> None:
        sim = Simulation(seed=1, speed=1.0)
        err = _TtyBuffer(tty=tty)
        out = _TtyBuffer(tty=tty)
        term = aterm.Term(env=env_override, out=out, err=err, plain=plain)
        bar = EmulatorStatusBar(
            sim,
            host="127.0.0.1",
            device_port=8080,
            admin_port=9000,
            term=term,
            width=100,
            install_signals=False,
        )
        assert not bar.live._is_redrawing()
        bar.draw_once(elapsed_s=0.1)
        bar.close(elapsed_s=0.2)
        raw = err.getvalue()
        assert aterm.SYNC_BEGIN not in raw
        assert aterm.HIDE_CURSOR not in raw
