from __future__ import annotations

import subprocess


def test_run_cli_no_arg_error():
    args = [
        "abs-agent",
    ]
    output = subprocess.run(args, check=False, capture_output=True)
    print(output.stdout.decode())
    print(output.stderr.decode())
    assert output.returncode in [1, 2]
    assert "incident" in output.stdout.decode()
    assert "run-replay" in output.stdout.decode()
    assert "run" in output.stdout.decode()


def test_run_cli_main_help():
    args = [
        "abs-agent",
        "--help",
    ]
    output = subprocess.run(args, check=True, capture_output=True)
    assert "incident" in output.stdout.decode()
    assert "run-replay" in output.stdout.decode()
    assert "run" in output.stdout.decode()


def test_run_cli_subcommand_help():
    args = [
        "abs-agent",
        "run",
        "--help",
    ]
    output = subprocess.run(args, check=True, capture_output=True)
    assert "--config" in output.stdout.decode()


def test_run_cli_incident_help():
    output = subprocess.run(["abs-agent", "incident", "--help"], check=True, capture_output=True)
    out = output.stdout.decode()
    assert "--alert_file" in out
    assert "gitops" in out
