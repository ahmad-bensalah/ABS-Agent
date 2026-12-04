"""[cyan][bold]Receive Alertmanager webhooks and investigate each firing alert group.[/bold][/cyan]

Point an Alertmanager receiver at [green]http://<host>:<port>/alerts[/green]:

[green]receivers:
  - name: abs-agent
    webhook_configs:
      - url: http://abs-agent.ops:9095/alerts
        send_resolved: false
        http_config:
          authorization:
            credentials: <same value as ABS_AGENT_WEBHOOK_TOKEN>
[/green]
Each new firing group starts one investigation in the background. Duplicate notifications
for the same group are ignored for [green]--dedupe_minutes[/green]. In this mode GitOps PRs use
approval "pr-only": a draft PR labelled needs-human-approval is the approval step.

[green]abs-agent serve-alerts --port 9095 --agent.model.name claude-sonnet-5-5 --gitops.enabled true \\
    --env.repo.github_url https://github.com/<owner>/<gitops-repo>[/green]
"""

from __future__ import annotations

import hmac
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from flask import Flask, jsonify, request
from pydantic import Field, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from absagent import CONFIG_DIR
from absagent.agent.agents import AgentConfig
from absagent.environment.abs_env import EnvironmentConfig
from absagent.run.common import BasicCLI, ConfigHelper
from absagent.run.run_incident import IncidentRunConfig, run_incident
from absagent.sre.alerts import AlertGroup
from absagent.sre.context import ContextConfig
from absagent.sre.gitops import GitOpsPRConfig
from absagent.utils.log import get_logger

logger = get_logger("absa-webhook", emoji="📟")


class ServeAlertsConfig(BaseSettings, cli_implicit_flags=False):
    env: EnvironmentConfig = Field(default_factory=EnvironmentConfig)
    agent: AgentConfig
    context: ContextConfig = Field(default_factory=ContextConfig)
    gitops: GitOpsPRConfig = Field(default_factory=GitOpsPRConfig)
    output_dir: Path = Path("trajectories/incidents")
    env_var_path: Path | None = None
    host: str = "127.0.0.1"
    port: int = 9095
    max_workers: int = 2
    """Investigations that may run at the same time."""
    dedupe_minutes: int = 60
    auth_token: str = Field(default_factory=lambda: os.getenv("ABS_AGENT_WEBHOOK_TOKEN", ""))
    """If set, requests must send `Authorization: Bearer <token>`."""

    model_config = SettingsConfigDict(extra="forbid", env_prefix="ABS_AGENT_SERVE_")


class AlertDispatcher:
    """Dedupe alert groups and run investigations on a worker pool."""

    def __init__(self, config: ServeAlertsConfig, runner=run_incident):
        self.config = config
        self._runner = runner
        self._pool = ThreadPoolExecutor(max_workers=config.max_workers)
        self._lock = threading.Lock()
        self._seen: dict[str, float] = {}

    def submit(self, group: AlertGroup) -> tuple[str, str]:
        """Returns (incident_id, status) where status is queued, duplicate or ignored."""
        incident_id = group.incident_id
        if group.status != "firing" or not group.firing:
            return incident_id, "ignored"
        now = time.time()
        with self._lock:
            last = self._seen.get(incident_id)
            if last is not None and now - last < self.config.dedupe_minutes * 60:
                return incident_id, "duplicate"
            self._seen[incident_id] = now
        self._pool.submit(self._run, group)
        return incident_id, "queued"

    def _run(self, group: AlertGroup) -> None:
        cfg = IncidentRunConfig(
            alert_file=Path("<webhook>"),
            env=self.config.env.model_copy(deep=True),
            agent=self.config.agent.model_copy(deep=True),
            context=self.config.context.model_copy(deep=True),
            gitops=self.config.gitops.model_copy(update={"approval": "pr-only"}),
            output_dir=self.config.output_dir,
            env_var_path=self.config.env_var_path,
        )
        try:
            self._runner(cfg, alert=group)
            logger.info("Investigation %s finished", group.incident_id)
        except Exception:
            logger.exception("Investigation %s failed", group.incident_id)


def create_app(dispatcher: AlertDispatcher) -> Flask:
    app = Flask("abs-agent")
    token = dispatcher.config.auth_token

    @app.get("/healthz")
    def healthz():
        return jsonify(status="ok")

    @app.post("/alerts")
    def alerts():
        if token:
            sent = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
            if not hmac.compare_digest(sent, token):
                return jsonify(error="unauthorized"), 401
        try:
            group = AlertGroup.model_validate(request.get_json(force=True, silent=False))
        except (ValidationError, TypeError, ValueError) as e:
            return jsonify(error="invalid Alertmanager payload", detail=str(e)[:2000]), 400
        incident_id, status = dispatcher.submit(group)
        logger.info("Alert group %s (%s): %s", incident_id, group.title, status)
        return jsonify(incident_id=incident_id, status=status), 202 if status == "queued" else 200

    return app


def run_from_cli(args: list[str] | None = None):
    if args is None:
        args = sys.argv[1:]
    assert __doc__ is not None
    help_text = (
        __doc__ + "\n[cyan][bold]=== ALL THE OPTIONS ===[/bold][/cyan]\n\n" + ConfigHelper().get_help(ServeAlertsConfig)
    )
    config: ServeAlertsConfig = BasicCLI(
        ServeAlertsConfig, help_text=help_text, default_config_file=CONFIG_DIR / "incident.yaml"
    ).get_config(args)  # type: ignore[assignment]
    if not config.auth_token and config.host not in ("127.0.0.1", "localhost"):
        logger.warning(
            "Listening on %s without ABS_AGENT_WEBHOOK_TOKEN: anyone who can reach it can start runs.", config.host
        )
    create_app(AlertDispatcher(config)).run(host=config.host, port=config.port)


if __name__ == "__main__":
    run_from_cli()
