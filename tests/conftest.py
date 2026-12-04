from __future__ import annotations

import json
import shutil
import subprocess
import sys
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

import pytest

from absagent.environment.abs_env import AbsEnv, EnvironmentConfig
from absagent.environment.repo import LocalRepoConfig
from absagent.environment.runtime import DockerDeploymentConfig, DummyDeploymentConfig
from tests.utils import TEST_REPO

# this is a hack and should be removed when we have a better solution
_this_dir = Path(__file__).resolve().parent
root_dir = _this_dir.parent
package_dir = root_dir / "absagent"
sys.path.insert(0, str(root_dir))
sys.path.insert(1, str(package_dir))


@pytest.fixture
def test_data_path() -> Path:
    p = _this_dir / "test_data"
    assert p.is_dir()
    return p


@pytest.fixture
def test_trajectories_path(test_data_path) -> Path:
    p = test_data_path / "trajectories"
    assert p.is_dir()
    return p


@pytest.fixture
def test_trajectory_path(test_trajectories_path) -> Path:
    traj = test_trajectories_path / "issue_run_a" / "abs-agent__test-repo-i1.traj"
    assert traj.exists()
    return traj


@pytest.fixture
def test_trajectory(test_trajectory_path):
    return json.loads(test_trajectory_path.read_text())


@pytest.fixture(scope="module")
def test_env_args(
    tmpdir_factory,
) -> Generator[EnvironmentConfig]:
    """This will use a persistent container"""
    local_repo_path = tmpdir_factory.getbasetemp() / "test-repo"
    clone_cmd = ["git", "clone", f"https://github.com/{TEST_REPO}", str(local_repo_path)]
    subprocess.run(clone_cmd, check=True)
    test_env_args = EnvironmentConfig(
        deployment=DockerDeploymentConfig(image="python:3.11"),
        repo=LocalRepoConfig(path=Path(local_repo_path)),
    )
    yield test_env_args
    shutil.rmtree(local_repo_path)


@pytest.fixture
def dummy_env_args() -> EnvironmentConfig:
    return EnvironmentConfig(
        deployment=DummyDeploymentConfig(),
        repo=None,
    )


@pytest.fixture
def dummy_env(dummy_env_args) -> Generator[AbsEnv, None, None]:
    env = AbsEnv.from_config(dummy_env_args)
    env.start()
    yield env
    env.close()


@contextmanager
def abs_env_context(env_args):
    """Context manager to make sure we close the shell on the container
    so that we can reuse it.
    """

    env = AbsEnv.from_config(env_args)
    env.start()
    try:
        yield env
    finally:
        env.close()


@pytest.fixture
def abs_agent_test_repo_clone(tmp_path):
    local_repo_path = tmp_path / "test-repo"
    clone_cmd = ["git", "clone", f"https://github.com/{TEST_REPO}", local_repo_path]
    subprocess.run(clone_cmd, check=True)
    return local_repo_path


@pytest.fixture
def abs_agent_test_repo_traj(test_trajectories_path) -> Path:
    p = test_trajectories_path / "issue_run_b" / "6e44b9__absagenttestrepo-1c2844.traj"
    assert p.is_file()
    return p


_NETWORK_FIXTURES = {"test_env_args", "abs_agent_test_repo_clone"}


def pytest_collection_modifyitems(config, items):
    """Skip tests that need the external GitHub fixture repo unless it is configured."""
    if TEST_REPO:
        return
    skip = pytest.mark.skip(reason="set ABS_AGENT_TEST_REPO=<owner>/<repo> to run network tests")
    for item in items:
        if "network" in item.keywords or _NETWORK_FIXTURES & set(getattr(item, "fixturenames", ())):
            item.add_marker(skip)
