import json
import os
import stat
import subprocess
from pathlib import Path

import pytest
from pydantic import ValidationError

from absagent import TOOLS_DIR
from absagent.sre.rca import RootCauseAnalysis

SUBMIT = TOOLS_DIR / "submit_rca" / "bin" / "submit_rca"
KUBECTL_RO = TOOLS_DIR / "k8s" / "bin" / "_kubectl_ro"


def test_rca_schema_and_markdown(valid_rca):
    rca = RootCauseAnalysis.model_validate(valid_rca)
    assert rca.has_gitops_change
    md = rca.to_markdown(title="RCA")
    assert "OOMKilled" in md and "Raise memory limit" in md and "confidence: high" in md


def test_rca_requires_evidence(valid_rca):
    valid_rca["evidence"] = []
    with pytest.raises(ValidationError):
        RootCauseAnalysis.model_validate(valid_rca)


def _git_repo(path: Path) -> Path:
    path.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=path, check=True)
    (path / "deploy.yaml").write_text("memory: 256Mi\n")
    subprocess.run(["git", "add", "."], cwd=path, check=True)
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "init"], cwd=path, check=True)
    return path


def _submit(tmp_path, rca, root):
    rca_path = tmp_path / "rca.json"
    if rca is not None:
        rca_path.write_text(json.dumps(rca) if isinstance(rca, dict) else rca)
    env = {
        **os.environ,
        "ROOT": str(root),
        "ABS_AGENT_RCA_PATH": str(rca_path),
        "ABS_AGENT_PATCH_PATH": str(tmp_path / "model.patch"),
    }
    return subprocess.run(["python3", str(SUBMIT)], capture_output=True, text=True, env=env)


def test_submit_rca_accepts_valid_rca_with_change(tmp_path, valid_rca):
    repo = _git_repo(tmp_path / "gitops")
    (repo / "deploy.yaml").write_text("memory: 512Mi\n")
    out = _submit(tmp_path, valid_rca, repo)
    assert out.returncode == 0, out.stderr
    assert "<<ABS_AGENT_SUBMISSION>>" in out.stdout
    assert "+memory: 512Mi" in (tmp_path / "model.patch").read_text()


def test_submit_rca_rejects_invalid(tmp_path, valid_rca):
    valid_rca["confidence"] = "certain"
    out = _submit(tmp_path, valid_rca, tmp_path)
    assert out.returncode != 0
    assert "confidence" in out.stderr
    assert "<<ABS_AGENT_SUBMISSION>>" not in out.stdout


def test_submit_rca_rejects_claimed_change_without_diff(tmp_path, valid_rca):
    repo = _git_repo(tmp_path / "gitops")
    out = _submit(tmp_path, valid_rca, repo)
    assert out.returncode != 0
    assert "gitops_change=true" in out.stderr


def test_submit_rca_without_repo_is_rca_only(tmp_path, valid_rca):
    valid_rca["remediation"][0]["gitops_change"] = False
    out = _submit(tmp_path, valid_rca, tmp_path)
    assert out.returncode == 0, out.stderr
    assert (tmp_path / "model.patch").read_text() == ""


@pytest.fixture
def fake_kubectl(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "kubectl"
    fake.write_text('#!/usr/bin/env bash\necho "kubectl $*"\n')
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    return {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "ABS_AGENT_KUBECONFIG_PATH": "/k/config"}


@pytest.mark.parametrize(
    "args",
    [
        ["get", "pods", "-n", "shop"],
        ["describe", "pod", "x"],
        ["logs", "x", "--previous"],
        ["rollout", "history", "deploy/x"],
    ],
)
def test_kubectl_guard_allows_reads(fake_kubectl, args):
    out = subprocess.run(["bash", str(KUBECTL_RO), *args], capture_output=True, text=True, env=fake_kubectl)
    assert out.returncode == 0, out.stderr
    assert "--kubeconfig /k/config" in out.stdout


@pytest.mark.parametrize(
    "args",
    [
        ["delete", "pod", "x"],
        ["apply", "-f", "x.yaml"],
        ["scale", "deploy/x", "--replicas=0"],
        ["exec", "x", "--", "sh"],
        ["rollout", "restart", "deploy/x"],
        ["get", "secrets", "-n", "shop"],
        ["get", "pods", "--as=system:admin"],
    ],
)
def test_kubectl_guard_blocks_writes_and_secrets(fake_kubectl, args):
    out = subprocess.run(["bash", str(KUBECTL_RO), *args], capture_output=True, text=True, env=fake_kubectl)
    assert out.returncode == 3
    assert "Blocked" in out.stderr


@pytest.mark.parametrize(
    ("tool", "args", "expected"),
    [
        ("k8s_get", ["deployments", "--namespace", "shop"], "get deployments -n shop -o wide"),
        (
            "k8s_logs",
            ["checkout-1", "--namespace", "shop", "--previous", "true"],
            "logs checkout-1 -n shop --tail=200 --all-containers --previous",
        ),
        ("k8s_events", ["checkout-1", "--namespace", "shop"], "involvedObject.name=checkout-1"),
        ("k8s_describe", ["pod", "checkout-1", "--namespace", "all"], "describe pod checkout-1 -A"),
    ],
)
def test_k8s_tools_build_read_only_commands(fake_kubectl, tool, args, expected):
    env = {**fake_kubectl, "PATH": f"{TOOLS_DIR / 'k8s' / 'bin'}:{fake_kubectl['PATH']}"}
    out = subprocess.run([str(TOOLS_DIR / "k8s" / "bin" / tool), *args], capture_output=True, text=True, env=env)
    assert out.returncode == 0, out.stderr
    assert expected in out.stdout
