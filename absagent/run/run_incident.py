"""[cyan][bold]Investigate a Prometheus alert with ABS-agent.[/bold][/cyan]

[cyan][bold]=== WHAT IT DOES ===[/bold][/cyan]

1. Reads an Alertmanager webhook payload (JSON) from [green]--alert_file[/green].
2. Gathers context on the host: Prometheus metrics, pods, events, log signatures.
3. Runs the agent in a sandbox with read-only Kubernetes/Prometheus tools.
4. Saves an RCA (rca.json, rca.md) next to the trajectory.
5. If the agent changed manifests in the GitOps repo and [green]--gitops.enabled true[/green]:
   shows the change, asks for your approval, then opens a [bold]draft[/bold] PR labelled
   needs-human-approval. Nothing is merged or applied to the cluster.

[cyan][bold]=== EXAMPLE ===[/bold][/cyan]

[green]abs-agent incident --alert_file alert.json --agent.model.name claude-sonnet-5-5 \\
    --context.prometheus_url http://localhost:9090 --context.kubeconfig ~/.kube/abs-agent-view \\
    --env.repo.github_url https://github.com/<owner>/<gitops-repo> --gitops.enabled true
[/green]
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from absagent import CONFIG_DIR
from absagent.agent.agents import AgentConfig, get_agent_from_config
from absagent.agent.problem_statement import IncidentProblemStatement
from absagent.environment.abs_env import AbsEnv, EnvironmentConfig
from absagent.run.common import BasicCLI, ConfigHelper
from absagent.run.hooks.abstract import RunHook
from absagent.run.hooks.apply_patch import SaveApplyPatchHook
from absagent.run.hooks.incident import GitOpsPRHook, RcaSaveHook
from absagent.run.run_single import RunSingle
from absagent.sre.alerts import AlertGroup
from absagent.sre.context import ContextConfig, ContextGatherer
from absagent.sre.gitops import GitOpsPRConfig
from absagent.utils.config import load_environment_variables
from absagent.utils.log import get_logger

SANDBOX_KUBECONFIG = "/root/.kube/abs-agent-view.yaml"


class IncidentRunConfig(BaseSettings, cli_implicit_flags=False):
    alert_file: Path = Field(description="Alertmanager webhook payload (JSON).")
    env: EnvironmentConfig = Field(default_factory=EnvironmentConfig, description="Sandbox options.")
    agent: AgentConfig = Field(description="Agent options.")
    context: ContextConfig = Field(default_factory=ContextConfig, description="Context gathering options.")
    gitops: GitOpsPRConfig = Field(default_factory=GitOpsPRConfig, description="GitOps PR options.")
    output_dir: Path = Field(default=Path("trajectories/incidents"), description="Output directory.")
    env_var_path: Path | None = None
    """Path to a .env file to load before running."""

    model_config = SettingsConfigDict(extra="forbid", env_prefix="ABS_AGENT_INCIDENT_")


class IncidentSandboxHook(RunHook):
    """Give the sandbox what the read-only tools need: kubeconfig and endpoints."""

    def __init__(self, context: ContextConfig, namespace: str):
        self._context = context
        self._namespace = namespace
        self.logger = get_logger("absa-incident", emoji="🚨")

    def on_instance_start(self, *, index, env: AbsEnv, problem_statement):
        variables: dict[str, str] = {}
        kubeconfig = self._context.kubeconfig or os.getenv("KUBECONFIG", "")
        if kubeconfig and Path(kubeconfig).expanduser().is_file():
            env.communicate("mkdir -p /root/.kube", check="raise")
            env.write_file(SANDBOX_KUBECONFIG, Path(kubeconfig).expanduser().read_text())
            variables["ABS_AGENT_KUBECONFIG_PATH"] = SANDBOX_KUBECONFIG
        else:
            self.logger.warning("No kubeconfig found; k8s_* tools will not reach a cluster.")
        if self._context.prometheus_url:
            variables["ABS_AGENT_PROMETHEUS_URL"] = self._context.prometheus_url
        if self._context.kube_context:
            variables["ABS_AGENT_KUBE_CONTEXT"] = self._context.kube_context
        if self._namespace:
            variables["ABS_AGENT_DEFAULT_NAMESPACE"] = self._namespace
        env.set_env_variables(variables)


def build_problem_statement(config: IncidentRunConfig, alert: AlertGroup | None = None) -> IncidentProblemStatement:
    alert = alert or AlertGroup.from_file(config.alert_file)
    context = ContextGatherer(config.context).gather(alert)
    return IncidentProblemStatement(alert=alert, context=context)


def run_incident(config: IncidentRunConfig, alert: AlertGroup | None = None) -> RunSingle:
    load_environment_variables(config.env_var_path)
    logger = get_logger("absa-incident", emoji="🚨")
    ps = build_problem_statement(config, alert)
    if ps.alert.status == "resolved":
        logger.info("Alert group %s is resolved; investigating anyway because it was requested.", ps.id)
    config.output_dir.mkdir(parents=True, exist_ok=True)
    agent = get_agent_from_config(config.agent)
    run = RunSingle(
        env=AbsEnv.from_config(config.env),
        agent=agent,
        problem_statement=ps,
        output_dir=config.output_dir,
    )
    rca_hook = RcaSaveHook()
    run.add_hook(SaveApplyPatchHook(apply_patch_locally=False))
    run.add_hook(IncidentSandboxHook(config.context, ps.alert.scope().get("namespace", "")))
    run.add_hook(rca_hook)
    if config.gitops.enabled:
        run.add_hook(GitOpsPRHook(config.gitops, rca_hook))
    run.run()
    return run


def run_from_cli(args: list[str] | None = None):
    if args is None:
        args = sys.argv[1:]
    assert __doc__ is not None
    help_text = (
        __doc__ + "\n[cyan][bold]=== ALL THE OPTIONS ===[/bold][/cyan]\n\n" + ConfigHelper().get_help(IncidentRunConfig)
    )
    config = BasicCLI(
        IncidentRunConfig, help_text=help_text, default_config_file=CONFIG_DIR / "incident.yaml"
    ).get_config(args)
    run_incident(config)  # type: ignore[arg-type]


__all__ = ["IncidentRunConfig", "run_incident"]

if __name__ == "__main__":
    run_from_cli()
