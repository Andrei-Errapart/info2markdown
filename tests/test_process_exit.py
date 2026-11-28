"""Process-exit behaviour: telemetry opt-out in the wrapper, and an exit path
that does not depend on native-library teardown."""

import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

import pdf2markdown as p

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
WRAPPER = SCRIPTS / "pdf2markdown"
ENGINE = SCRIPTS / "pdf2markdown.py"

# Stands in for the venv interpreter: succeeds the wrapper's import check,
# then reports the environment the converter would have been started with.
FAKE_PYTHON = """#!/usr/bin/env bash
if [ "$1" = "-c" ]; then exit 0; fi
echo "ORT_DISABLE_TELEMETRY=${ORT_DISABLE_TELEMETRY-unset}"
echo "NO_ALBUMENTATIONS_UPDATE=${NO_ALBUMENTATIONS_UPDATE-unset}"
"""


def _run_wrapper(tmp_path, **env_overrides):
    venv_bin = tmp_path / "venv" / "bin"
    venv_bin.mkdir(parents=True)
    fake = venv_bin / "python"
    fake.write_text(FAKE_PYTHON, encoding="utf-8")
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    env = {k: v for k, v in os.environ.items()
           if k not in ("ORT_DISABLE_TELEMETRY", "NO_ALBUMENTATIONS_UPDATE")}
    env["PDF2MARKDOWN_VENV"] = str(tmp_path / "venv")
    env.update(env_overrides)
    result = subprocess.run(["bash", str(WRAPPER), "input.pdf"], env=env,
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    return result.stdout.splitlines()


def test_wrapper_disables_telemetry_by_default(tmp_path):
    assert _run_wrapper(tmp_path) == [
        "ORT_DISABLE_TELEMETRY=1",
        "NO_ALBUMENTATIONS_UPDATE=1",
    ]


def test_wrapper_keeps_caller_telemetry_setting(tmp_path):
    lines = _run_wrapper(tmp_path, ORT_DISABLE_TELEMETRY="0",
                         NO_ALBUMENTATIONS_UPDATE="0")
    assert lines == ["ORT_DISABLE_TELEMETRY=0", "NO_ALBUMENTATIONS_UPDATE=0"]


class _Exited(Exception):
    def __init__(self, status):
        self.status = status


@pytest.mark.parametrize("code, status", [(None, 0), (0, 0), (3, 3)])
def test_exit_without_teardown_maps_codes(monkeypatch, code, status):
    def fake_exit(value):
        raise _Exited(value)
    monkeypatch.setattr(p.os, "_exit", fake_exit)
    with pytest.raises(_Exited) as exc:
        p.exit_without_teardown(code)
    assert exc.value.status == status


def test_exit_without_teardown_prints_message(monkeypatch, capsys):
    def fake_exit(value):
        raise _Exited(value)
    monkeypatch.setattr(p.os, "_exit", fake_exit)
    with pytest.raises(_Exited) as exc:
        p.exit_without_teardown("Error: boom")
    assert exc.value.status == 1
    assert capsys.readouterr().err == "Error: boom\n"


def test_engine_help_exits_zero_with_output():
    result = subprocess.run([sys.executable, str(ENGINE), "--help"],
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0
    assert "usage: pdf2markdown" in result.stdout


def test_engine_error_keeps_status_and_message(tmp_path):
    missing = tmp_path / "missing.pdf"
    result = subprocess.run([sys.executable, str(ENGINE), str(missing)],
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 1
    assert "Error: not a file" in result.stderr
