from __future__ import annotations

import json
import subprocess
from argparse import Namespace
from pathlib import Path

import pytest

from nekoclaw.cli import _build_parser, _run_gateway
from nekoclaw.gateway.process_control import (
    GatewayCloseReport,
    acquire_gateway_guard,
    close_all_gateways,
)


def test_gateway_guard_enforces_singleton(tmp_path: Path) -> None:
    guard1 = acquire_gateway_guard(tmp_path)
    assert guard1 is not None
    guard2 = acquire_gateway_guard(tmp_path)
    assert guard2 is None
    guard1.release()

    guard3 = acquire_gateway_guard(tmp_path)
    assert guard3 is not None
    guard3.release()


def test_gateway_guard_uses_data_home_from_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("NEKOCLAW_HOME", str(tmp_path / "data-home"))
    guard = acquire_gateway_guard()
    assert guard is not None
    try:
        assert guard.registry_path == (tmp_path / "data-home" / "runtime" / "gateway_pids.json")
    finally:
        guard.release()


def test_close_all_gateways_terminates_registered_process(tmp_path: Path) -> None:
    process = subprocess.Popen(["sleep", "60"])
    registry = tmp_path / "gateway_pids.json"
    try:
        registry.write_text(
            json.dumps({"entries": [{"pid": process.pid, "start": None}]}),
            encoding="utf-8",
        )
        report = close_all_gateways(runtime_dir=tmp_path, grace_seconds=0.1)
        assert report.found == 1
        assert report.remaining == 0
        process.wait(timeout=2)
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=2)


@pytest.mark.asyncio
async def test_run_gateway_close_does_not_require_runtime_options(monkeypatch: pytest.MonkeyPatch) -> None:
    called = {"close": 0}

    def _fake_close_all_gateways() -> GatewayCloseReport:
        called["close"] += 1
        return GatewayCloseReport(found=0, terminated=0, killed=0, remaining=0)

    def _should_not_call_runtime_options(_args: Namespace):
        raise AssertionError("_runtime_options should not be called for `gateway close`")

    monkeypatch.setattr("nekoclaw.cli.close_all_gateways", _fake_close_all_gateways)
    monkeypatch.setattr("nekoclaw.cli._runtime_options", _should_not_call_runtime_options)

    args = Namespace(gateway_action="close")
    exit_code = await _run_gateway(args)
    assert exit_code == 0
    assert called["close"] == 1


def test_parser_supports_gateway_close() -> None:
    parser = _build_parser()
    close_args = parser.parse_args(["gateway", "close"])
    assert close_args.command == "gateway"
    assert close_args.gateway_action == "close"

    start_args = parser.parse_args(["gateway", "--port", "19000"])
    assert start_args.command == "gateway"
    assert start_args.gateway_action == "start"
    assert start_args.port == 19000
