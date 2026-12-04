"""Prometheus Alertmanager webhook payloads.

Alertmanager posts a JSON document (webhook format version 4) to a receiver whenever an
alert group fires or resolves. These models validate that document and turn it into a
short, model-readable summary.
"""

from __future__ import annotations

import hashlib
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

# Labels that usually identify where an incident happens. Used to scope context gathering
# and shown first in summaries.
SCOPE_LABELS = ("namespace", "pod", "container", "deployment", "statefulset", "daemonset", "service", "job", "node")


class Alert(BaseModel):
    status: Literal["firing", "resolved"]
    labels: dict[str, str] = Field(default_factory=dict)
    annotations: dict[str, str] = Field(default_factory=dict)
    startsAt: datetime | None = None
    endsAt: datetime | None = None
    generatorURL: str = ""
    fingerprint: str = ""

    model_config = ConfigDict(extra="allow")

    @property
    def name(self) -> str:
        return self.labels.get("alertname", "UnnamedAlert")

    @property
    def severity(self) -> str:
        return self.labels.get("severity", "unknown")

    def scope(self) -> dict[str, str]:
        return {k: self.labels[k] for k in SCOPE_LABELS if k in self.labels}


class AlertGroup(BaseModel):
    """One Alertmanager webhook notification (a group of related alerts)."""

    version: str = "4"
    groupKey: str = ""
    status: Literal["firing", "resolved"] = "firing"
    receiver: str = ""
    groupLabels: dict[str, str] = Field(default_factory=dict)
    commonLabels: dict[str, str] = Field(default_factory=dict)
    commonAnnotations: dict[str, str] = Field(default_factory=dict)
    externalURL: str = ""
    truncatedAlerts: int = 0
    alerts: list[Alert] = Field(default_factory=list)

    model_config = ConfigDict(extra="allow")

    @classmethod
    def from_file(cls, path: Path) -> AlertGroup:
        return cls.model_validate_json(path.read_text())

    @property
    def firing(self) -> list[Alert]:
        return [a for a in self.alerts if a.status == "firing"]

    @property
    def incident_id(self) -> str:
        """Stable id for deduplication: the group key, or the sorted fingerprints/labels."""
        basis = self.groupKey or "|".join(sorted(a.fingerprint or repr(sorted(a.labels.items())) for a in self.alerts))
        return "inc-" + hashlib.sha256(basis.encode()).hexdigest()[:10]

    @property
    def title(self) -> str:
        name = self.commonLabels.get("alertname") or (self.alerts[0].name if self.alerts else "Alert")
        scope = self.scope()
        where = "/".join(scope[k] for k in ("namespace", "deployment", "pod", "service") if k in scope)
        return f"{name} ({where})" if where else name

    @property
    def earliest_start(self) -> datetime | None:
        starts = [a.startsAt for a in self.alerts if a.startsAt]
        return min(starts) if starts else None

    def scope(self) -> dict[str, str]:
        """Labels shared by all alerts that tell us where to look."""
        scope = {k: v for k, v in self.commonLabels.items() if k in SCOPE_LABELS}
        if not scope and self.alerts:
            scope = self.alerts[0].scope()
        return scope

    def summary(self, max_alerts: int = 20) -> str:
        lines = [f"Alert group: {self.title}", f"Status: {self.status}  |  Alerts: {len(self.alerts)}"]
        if self.scope():
            lines.append("Scope: " + ", ".join(f"{k}={v}" for k, v in self.scope().items()))
        if self.commonAnnotations:
            for k in ("summary", "description", "runbook_url"):
                if k in self.commonAnnotations:
                    lines.append(f"{k}: {self.commonAnnotations[k]}")
        for alert in self.alerts[:max_alerts]:
            lines.append("")
            lines.append(f"- [{alert.status}] {alert.name} severity={alert.severity} startsAt={alert.startsAt}")
            labels = {k: v for k, v in alert.labels.items() if k not in ("alertname", "severity")}
            if labels:
                lines.append("  labels: " + ", ".join(f"{k}={v}" for k, v in sorted(labels.items())))
            for k, v in alert.annotations.items():
                if self.commonAnnotations.get(k) != v:
                    lines.append(f"  {k}: {v}")
            if alert.generatorURL:
                lines.append(f"  source: {alert.generatorURL}")
        if len(self.alerts) > max_alerts:
            lines.append(f"... and {len(self.alerts) - max_alerts} more alerts")
        if self.truncatedAlerts:
            lines.append(f"(Alertmanager truncated {self.truncatedAlerts} alerts)")
        return "\n".join(lines)

    def template_fields(self) -> dict[str, Any]:
        """Values exposed to the prompt templates."""
        scope = self.scope()
        return {
            "alert_summary": self.summary(),
            "alert_title": self.title,
            "alert_status": self.status,
            "incident_id": self.incident_id,
            "namespace": scope.get("namespace", ""),
            "workload": scope.get("deployment") or scope.get("statefulset") or scope.get("daemonset") or "",
            "pod": scope.get("pod", ""),
            "service": scope.get("service", ""),
        }
