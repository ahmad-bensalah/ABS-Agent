"""Single adapter for the sandbox runtime backend.

ABS-agent runs commands in sandboxes (Docker, Modal, AWS, local) through the third-party
`swe-rex` package. Every other module imports runtime types from here, so the backend is
referenced in one place only and can be swapped or pinned without touching the agent code.
"""

from __future__ import annotations

from functools import partial
from pathlib import Path

import swerex as _backend
import swerex.utils.log as _backend_log
from swerex.deployment.abstract import AbstractDeployment
from swerex.deployment.config import DeploymentConfig, DockerDeploymentConfig, DummyDeploymentConfig, get_deployment
from swerex.exceptions import BashIncorrectSyntaxError, CommandTimeoutError
from swerex.exceptions import SwerexException as SandboxException
from swerex.runtime.abstract import (
    Action,
    BashAction,
    BashInterruptAction,
    BashObservation,
    Command,
    CreateBashSessionRequest,
    Observation,
    ReadFileRequest,
    UploadRequest,
    WriteFileRequest,
)
from swerex.runtime.dummy import DummyRuntime

__all__ = [
    "AbstractDeployment",
    "Action",
    "BashAction",
    "BashIncorrectSyntaxError",
    "BashInterruptAction",
    "BashObservation",
    "Command",
    "CommandTimeoutError",
    "CreateBashSessionRequest",
    "DeploymentConfig",
    "DockerDeploymentConfig",
    "DummyDeploymentConfig",
    "DummyRuntime",
    "Observation",
    "ReadFileRequest",
    "SandboxException",
    "UploadRequest",
    "WriteFileRequest",
    "backend_install_dir",
    "backend_version",
    "get_deployment",
    "route_backend_logs",
]


def backend_version() -> str:
    return _backend.__version__


def backend_install_dir() -> Path:
    return Path(_backend.__file__).resolve().parent.parent.parent


def route_backend_logs(get_logger) -> None:
    """Send the backend's log records through ABS-agent's logger."""
    _backend_log.get_logger = partial(get_logger, emoji="🦖")
