"""Run hooks for incident mode: save the RCA and open the GitOps PR."""

from __future__ import annotations

import json
import os
from pathlib import Path, PurePosixPath

from pydantic import ValidationError

from absagent.environment.repo import GithubRepoConfig
from absagent.run.hooks.abstract import RunHook
from absagent.run.hooks.open_pr import format_trajectory_markdown
from absagent.sre.gitops import GitOpsPRConfig, ask_cli_approval, build_pr_body, open_gitops_pr
from absagent.sre.rca import RCA_PATH, RootCauseAnalysis
from absagent.types import AgentRunResult
from absagent.utils.github import _parse_gh_repo_url
from absagent.utils.log import get_logger


def read_rca(env, logger) -> RootCauseAnalysis | None:
    try:
        raw = env.read_file(RCA_PATH)
    except Exception:
        logger.warning("No RCA found at %s", RCA_PATH)
        return None
    try:
        return RootCauseAnalysis.model_validate(json.loads(raw))
    except (ValueError, ValidationError) as e:
        logger.error("RCA at %s is invalid: %s", RCA_PATH, e)
        return None


class RcaSaveHook(RunHook):
    """Copy the agent's RCA next to the trajectory as rca.json and rca.md."""

    def __init__(self):
        self.logger = get_logger("absa-rca", emoji="🧭")
        self.rca: RootCauseAnalysis | None = None

    def on_init(self, *, run):
        self._env = run.env
        self._output_dir: Path = run.output_dir
        self._problem_statement = run.problem_statement

    def on_instance_completed(self, *, result: AgentRunResult):
        self.rca = read_rca(self._env, self.logger)
        if self.rca is None:
            return
        out = self._output_dir / self._problem_statement.id
        out.mkdir(parents=True, exist_ok=True)
        (out / "rca.json").write_text(self.rca.model_dump_json(indent=2))
        title = getattr(getattr(self._problem_statement, "alert", None), "title", self._problem_statement.id)
        (out / "rca.md").write_text(self.rca.to_markdown(title=f"RCA: {title}"))
        self.logger.info("RCA saved to %s (confidence: %s)", out / "rca.md", self.rca.confidence)


class GitOpsPRHook(RunHook):
    """Propose the agent's manifest change as a draft PR after human approval."""

    def __init__(self, config: GitOpsPRConfig, rca_hook: RcaSaveHook):
        self.logger = get_logger("absa-gitops", emoji="🔀")
        self._config = config
        self._rca_hook = rca_hook
        self.pr_url: str | None = None

    def on_init(self, *, run):
        self._env = run.env
        self._problem_statement = run.problem_statement
        self._token = os.getenv("GITHUB_TOKEN", "")

    def _target_repo(self) -> tuple[str, str] | None:
        if self._config.github_repo:
            repo = self._config.github_repo.strip()
            if "github.com" not in repo:  # accept plain "owner/name"
                repo = f"https://github.com/{repo}"
            return _parse_gh_repo_url(repo)
        repo = self._env.repo
        if isinstance(repo, GithubRepoConfig):
            return _parse_gh_repo_url(repo.github_url)
        return None

    def on_instance_completed(self, *, result: AgentRunResult):
        rca = self._rca_hook.rca
        diff = (result.info.get("submission") or "").strip()
        if rca is None:
            self.logger.info("No valid RCA, so no PR.")
            return
        if not diff:
            self.logger.info("The agent made no manifest change. The RCA is the only output.")
            return
        target = self._target_repo()
        if target is None or self._env.repo is None:
            self.logger.warning("No GitHub GitOps repo configured (--gitops.github_repo or --env.repo.github_url).")
            return
        if self._config.approval == "cli" and not ask_cli_approval(rca=rca, diff=diff):
            self.logger.info("Not approved. No PR opened.")
            return
        owner, repo = target
        ps = self._problem_statement
        alert = getattr(ps, "alert", None)
        body = build_pr_body(
            rca=rca,
            alert_summary=alert.summary() if alert else ps.get_problem_statement(),
            diff=diff,
            trajectory_md=format_trajectory_markdown(result.trajectory, char_limit=20_000),
        )
        self.pr_url = open_gitops_pr(
            env=self._env,
            repo_dir=str(PurePosixPath("/") / self._env.repo.repo_name),
            owner=owner,
            repo=repo,
            incident_id=ps.id,
            title=alert.title if alert else rca.summary[:80],
            body=body,
            config=self._config,
            token=self._token,
            logger=self.logger,
        )
