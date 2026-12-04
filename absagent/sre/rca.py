"""Root-cause analysis report written by the agent.

In incident mode the agent writes `/root/rca.json` and calls `submit_rca`. This module
validates that file and renders it as Markdown for the run output and the PR body.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

RCA_PATH = "/root/rca.json"


class Evidence(BaseModel):
    source: str
    """The command or query that produced this evidence."""
    excerpt: str
    """The relevant part of its output."""

    model_config = ConfigDict(extra="forbid")


class Remediation(BaseModel):
    action: str
    risk: Literal["low", "medium", "high"] = "medium"
    rollback: str = ""
    gitops_change: bool = False
    """True if the agent changed manifests in the GitOps repo for this action."""

    model_config = ConfigDict(extra="forbid")


class RootCauseAnalysis(BaseModel):
    summary: str
    root_cause: str
    confidence: Literal["low", "medium", "high"]
    evidence: list[Evidence] = Field(min_length=1)
    affected_resources: list[str] = Field(default_factory=list)
    remediation: list[Remediation] = Field(default_factory=list)

    model_config = ConfigDict(extra="forbid")

    @property
    def has_gitops_change(self) -> bool:
        return any(r.gitops_change for r in self.remediation)

    def to_markdown(self, title: str = "") -> str:
        md = []
        if title:
            md.append(f"# {title}\n")
        md.append(f"**Summary:** {self.summary}\n")
        md.append(f"**Root cause** (confidence: {self.confidence}): {self.root_cause}\n")
        if self.affected_resources:
            md.append("**Affected resources:** " + ", ".join(f"`{r}`" for r in self.affected_resources) + "\n")
        md.append("## Evidence\n")
        for e in self.evidence:
            md.append(f"- `{e.source}`\n\n  ```\n  " + e.excerpt.strip().replace("\n", "\n  ") + "\n  ```")
        if self.remediation:
            md.append("\n## Suggested remediation\n")
            for i, r in enumerate(self.remediation, 1):
                tag = " _(included in this PR)_" if r.gitops_change else ""
                md.append(f"{i}. {r.action} (risk: {r.risk}){tag}")
                if r.rollback:
                    md.append(f"   - Rollback: {r.rollback}")
        return "\n".join(md) + "\n"
