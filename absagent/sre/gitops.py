"""Open a GitOps pull request for an incident fix, gated by human approval.

Safety rules, enforced here:
- The PR is always a draft and carries the `needs-human-approval` label.
- Nothing is merged and nothing is applied to a cluster. Argo CD / Flux only sync the
  change after a human reviews and merges it.
- With `approval: cli`, the RCA and diff are shown and the operator must type `y` before
  anything is pushed. Without an interactive terminal, the answer is "no".
"""

from __future__ import annotations

import shlex
import sys
from collections.abc import Callable
from typing import Literal

from ghapi.all import GhApi
from pydantic import BaseModel, Field
from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.syntax import Syntax

from absagent.sre.rca import RootCauseAnalysis

APPROVAL_LABEL = "needs-human-approval"


class GitOpsPRConfig(BaseModel):
    enabled: bool = False
    """Open a PR when the agent changed manifests. Off by default."""
    approval: Literal["cli", "pr-only"] = "cli"
    """`cli`: ask y/N in the terminal before pushing. `pr-only`: push a draft PR and let
    reviewers approve it on GitHub (used by the webhook server)."""
    github_repo: str = ""
    """owner/name of the GitOps repo. Empty uses `--env.repo.github_url`."""
    base_branch: str = ""
    """Target branch. Empty uses the repo's default branch."""
    branch_prefix: str = "abs-agent/incident-"
    labels: list[str] = Field(default_factory=lambda: [APPROVAL_LABEL, "incident"])
    reviewers: list[str] = Field(default_factory=list)
    """GitHub usernames to request a review from."""
    dry_run: bool = False
    """Commit locally in the sandbox but do not push or create the PR."""


def build_pr_body(*, rca: RootCauseAnalysis, alert_summary: str, diff: str, trajectory_md: str = "") -> str:
    parts = [
        "> [!IMPORTANT]",
        "> Opened by ABS-agent for incident response. **Draft: needs human review and approval.**",
        "> Merging this PR lets your GitOps controller roll the change out.",
        "",
        rca.to_markdown(),
        "## Alert",
        "",
        "```",
        alert_summary.strip()[:4000],
        "```",
        "",
        "## Change",
        "",
        "```diff",
        diff.strip()[:20000],
        "```",
    ]
    if trajectory_md:
        parts += ["", trajectory_md]
    return "\n".join(parts)[:65000]


def ask_cli_approval(
    *,
    rca: RootCauseAnalysis,
    diff: str,
    input_fn: Callable[[str], str] | None = None,
    interactive: bool | None = None,
    console: Console | None = None,
) -> bool:
    """Show the proposal and ask the operator. Returns False when nobody can answer."""
    if interactive is None:
        interactive = sys.stdin.isatty()
    console = console or Console()
    console.print()
    console.print(
        Panel(
            Markdown(rca.to_markdown()),
            title="[bold]Proposed remediation[/bold]",
            subtitle=f"confidence: {rca.confidence}",
            border_style="cyan",
        )
    )
    console.print(
        Panel(
            Syntax(diff, "diff", theme="ansi_dark", word_wrap=True),
            title="[bold]GitOps change[/bold]",
            border_style="yellow",
        )
    )
    if not interactive:
        console.print(
            "[yellow]No interactive terminal: not opening a PR.[/yellow] "
            "Re-run with --gitops.approval pr-only to open a draft PR."
        )
        return False
    prompt = "[bold]Open a DRAFT pull request with this change?[/bold] [y/N] "
    answer = input_fn(prompt) if input_fn is not None else console.input(prompt)
    return answer.strip().lower() in ("y", "yes")


def open_gitops_pr(
    *,
    env,
    repo_dir: str,
    owner: str,
    repo: str,
    incident_id: str,
    title: str,
    body: str,
    config: GitOpsPRConfig,
    token: str,
    logger,
    api: GhApi | None = None,
) -> str | None:
    """Commit the sandbox changes on a new branch, push it and open a draft PR.

    Returns the PR URL, or None in dry-run mode.
    """
    branch = f"{config.branch_prefix}{incident_id}"
    q = shlex.quote
    steps = [
        f"cd {q(repo_dir)}",
        "git config user.email 'bot@abs-agent.local'",
        "git config user.name 'ABS-agent[bot]'",
        f"git checkout -b {q(branch)}",
        "git add -A",
        f"git commit -m {q('fix(incident): ' + title)} -m {q('Incident ' + incident_id + '. Proposed by ABS-agent.')}",
    ]
    env.communicate(input=" && ".join(steps), error_msg="Failed to commit GitOps change", timeout=30, check="raise")
    if config.dry_run:
        logger.info("Dry run: committed on branch %s in the sandbox, not pushing.", branch)
        return None
    env.communicate(
        input=f"cd {q(repo_dir)} && git push origin {q(branch)}",
        error_msg="Failed to push branch. Check GITHUB_TOKEN permissions on the GitOps repo.",
        timeout=60,
        check="raise",
    )
    api = api or GhApi(token=token)
    base = config.base_branch or api.repos.get(owner, repo).default_branch
    pr = api.pulls.create(
        owner=owner, repo=repo, title=f"[incident] {title}", head=branch, base=base, body=body, draft=True
    )
    if config.labels:
        api.issues.add_labels(owner=owner, repo=repo, issue_number=pr.number, labels=config.labels)
    if config.reviewers:
        api.pulls.request_reviewers(owner=owner, repo=repo, pull_number=pr.number, reviewers=config.reviewers)
    logger.info("Draft PR opened at %s. It needs human approval before merge.", pr.html_url)
    return pr.html_url
