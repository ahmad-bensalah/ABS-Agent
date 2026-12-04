"""Gather incident evidence before the agent starts.

The gatherer runs on the host (where `abs-agent` runs), with read-only access:
- Prometheus range queries around the alert start,
- Kubernetes pod status, describe output and events (through `kubectl`),
- recent container logs (through `kubectl logs`, or Loki when configured), grouped into
  signatures by `absagent.sre.log_analysis`.

Every source is optional and best effort. A failing source adds a note to the context
instead of stopping the run.
"""

from __future__ import annotations

import os
import re
import subprocess
from datetime import UTC, datetime, timedelta

import requests
from pydantic import BaseModel, Field

from absagent.sre import log_analysis
from absagent.sre.alerts import AlertGroup
from absagent.utils.log import get_logger

logger = get_logger("absa-context", emoji="🔎")

_SECRET_RE = re.compile(
    r"(?i)\b([\w.-]*(?:password|passwd|secret|token|apikey|api_key|credential)[\w.-]*)(\s*[:=]\s*)(\S+)"
)


def redact(text: str) -> str:
    """Mask values that look like secrets before they reach the model or a PR."""
    return _SECRET_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}<redacted>", text)


class ContextConfig(BaseModel):
    enabled: bool = True
    prometheus_url: str = Field(default_factory=lambda: os.getenv("ABS_AGENT_PROMETHEUS_URL", ""))
    """Base URL of Prometheus, e.g. http://prometheus.monitoring:9090. Empty disables metrics."""
    loki_url: str = Field(default_factory=lambda: os.getenv("ABS_AGENT_LOKI_URL", ""))
    """Base URL of Loki. Empty means logs come from `kubectl logs`."""
    kubeconfig: str = Field(default_factory=lambda: os.getenv("ABS_AGENT_KUBECONFIG", ""))
    """Path to a kubeconfig with read-only (view) rights. Empty uses kubectl's default."""
    kube_context: str = ""
    kubectl: str = "kubectl"
    lookback_minutes: int = 30
    """How far before the alert start to look."""
    log_tail_lines: int = 500
    extra_promql: list[str] = Field(default_factory=list)
    """Extra PromQL queries. `{namespace}`, `{pod}` and `{workload}` are filled from the alert labels."""
    timeout_seconds: int = 20
    max_section_chars: int = 6000


class ContextGatherer:
    def __init__(self, config: ContextConfig):
        self.config = config

    # ---- public -------------------------------------------------------------------------

    def gather(self, alert: AlertGroup) -> str:
        if not self.config.enabled:
            return ""
        scope = alert.scope()
        ns = scope.get("namespace", "")
        pod = scope.get("pod", "")
        workload = scope.get("deployment") or scope.get("statefulset") or scope.get("daemonset") or ""
        end = datetime.now(UTC)
        start = (alert.earliest_start or end) - timedelta(minutes=self.config.lookback_minutes)

        sections: list[tuple[str, str]] = []
        if self.config.prometheus_url:
            sections.append(("Metrics", self._metrics(ns, pod, workload, start, end)))
        if ns:
            sections.append(("Pods", self._kubectl(["get", "pods", "-n", ns, "-o", "wide"], grep=workload or pod)))
            if pod:
                sections.append((f"Describe pod {pod}", self._kubectl(["describe", "pod", pod, "-n", ns])))
            elif workload:
                kind = next(k for k in ("deployment", "statefulset", "daemonset") if scope.get(k))
                sections.append((f"Describe {kind} {workload}", self._kubectl(["describe", kind, workload, "-n", ns])))
            sections.append(("Recent events", self._events(ns, grep=workload or pod)))
            sections.append(("Log signatures", self._logs(ns, pod, workload, start, end)))
        else:
            sections.append(
                ("Kubernetes", "The alert has no `namespace` label, so no Kubernetes context was gathered.")
            )

        out = []
        for title, body in sections:
            body = redact(body.strip())
            if len(body) > self.config.max_section_chars:
                body = body[: self.config.max_section_chars] + "\n... (truncated)"
            out.append(f"## {title}\n\n```\n{body}\n```")
        return "\n\n".join(out)

    # ---- metrics ------------------------------------------------------------------------

    def default_queries(self, ns: str, pod: str, workload: str) -> list[str]:
        if not ns:
            return []
        if pod:
            sel = f'namespace="{ns}",pod="{pod}"'
        elif workload:
            sel = f'namespace="{ns}",pod=~"{re.escape(workload)}-.*"'
        else:
            sel = f'namespace="{ns}"'
        return [
            f"sum by (pod, container) (increase(kube_pod_container_status_restarts_total{{{sel}}}[5m]))",
            f'sum by (pod, container) (container_memory_working_set_bytes{{{sel},container!=""}})',
            f'sum by (pod, container) (kube_pod_container_resource_limits{{{sel},resource="memory"}})',
            f'sum by (pod, container) (rate(container_cpu_usage_seconds_total{{{sel},container!=""}}[5m]))',
            f"max by (pod, container, reason) (kube_pod_container_status_last_terminated_reason{{{sel}}})",
        ]

    def _metrics(self, ns: str, pod: str, workload: str, start: datetime, end: datetime) -> str:
        queries = self.default_queries(ns, pod, workload) + [
            q.format(namespace=ns, pod=pod, workload=workload) for q in self.config.extra_promql
        ]
        if not queries:
            return "No metric queries apply (no namespace label)."
        step = max(15, int((end - start).total_seconds() // 120))
        lines = []
        for q in queries:
            lines.append(f"$ {q}")
            try:
                r = requests.get(
                    self.config.prometheus_url.rstrip("/") + "/api/v1/query_range",
                    params={"query": q, "start": start.timestamp(), "end": end.timestamp(), "step": step},
                    timeout=self.config.timeout_seconds,
                )
                r.raise_for_status()
                result = r.json().get("data", {}).get("result", [])
            except Exception as e:
                lines.append(f"  (query failed: {e})")
                continue
            if not result:
                lines.append("  (no data)")
            for series in result[:10]:
                labels = ",".join(f"{k}={v}" for k, v in sorted(series.get("metric", {}).items()))
                values = [float(v) for _, v in series.get("values", []) if v not in ("NaN", "+Inf", "-Inf")]
                if values:
                    lines.append(
                        f"  {{{labels}}} min={_fmt(min(values))} max={_fmt(max(values))} last={_fmt(values[-1])}"
                    )
        return "\n".join(lines)

    # ---- kubernetes ---------------------------------------------------------------------

    def _kubectl_base(self) -> list[str]:
        cmd = [self.config.kubectl]
        if self.config.kubeconfig:
            cmd += ["--kubeconfig", self.config.kubeconfig]
        if self.config.kube_context:
            cmd += ["--context", self.config.kube_context]
        return cmd

    def _run_kubectl(self, args: list[str]) -> tuple[bool, str]:
        """Returns (ok, stdout-or-error-message)."""
        cmd = self._kubectl_base() + args
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=self.config.timeout_seconds)
        except FileNotFoundError:
            return False, f"kubectl not found ({self.config.kubectl})."
        except subprocess.TimeoutExpired:
            return False, f"Timed out: {' '.join(args)}"
        if proc.returncode != 0:
            return False, f"(exit {proc.returncode}) {proc.stderr.strip()}"
        return True, proc.stdout

    def _kubectl(self, args: list[str], grep: str = "") -> str:
        ok, out = self._run_kubectl(args)
        if grep and ok:
            lines = out.splitlines()
            out = "\n".join(lines[:1] + [line for line in lines[1:] if grep in line])
        return out

    def _events(self, ns: str, grep: str) -> str:
        out = self._kubectl(["get", "events", "-n", ns, "--sort-by=.lastTimestamp"])
        lines = out.splitlines()
        if grep and len(lines) > 1:
            matching = [line for line in lines[1:] if grep in line]
            lines = lines[:1] + (matching or lines[1:])
        return "\n".join(lines[:1] + lines[1:][-40:])

    def _logs(self, ns: str, pod: str, workload: str, start: datetime, end: datetime) -> str:
        if self.config.loki_url:
            raw = self._loki_lines(ns, pod, workload, start, end)
        else:
            target = pod or (f"deployment/{workload}" if workload else "")
            if not target:
                return "No pod or workload label, so no logs were fetched."
            raw = []
            errors = []
            for previous in (False, True):
                args = ["logs", target, "-n", ns, "--all-containers", f"--tail={self.config.log_tail_lines}"]
                if previous:
                    args.append("--previous")
                ok, out = self._run_kubectl(args)
                if ok:
                    raw += out.splitlines()
                elif not previous:
                    errors.append(out)
            if not raw and errors:
                return "Could not read logs: " + errors[0]
        if not raw:
            return "No log lines found."
        return f"{len(raw)} lines analysed\n\n" + log_analysis.render(log_analysis.cluster(raw))

    def _loki_lines(self, ns: str, pod: str, workload: str, start: datetime, end: datetime) -> list[str]:
        sel = f'namespace="{ns}"'
        if pod:
            sel += f',pod="{pod}"'
        elif workload:
            sel += f',pod=~"{re.escape(workload)}-.*"'
        try:
            r = requests.get(
                self.config.loki_url.rstrip("/") + "/loki/api/v1/query_range",
                params={
                    "query": "{" + sel + "}",
                    "start": int(start.timestamp() * 1e9),
                    "end": int(end.timestamp() * 1e9),
                    "limit": self.config.log_tail_lines,
                },
                timeout=self.config.timeout_seconds,
            )
            r.raise_for_status()
            streams = r.json().get("data", {}).get("result", [])
        except Exception as e:
            logger.warning("Loki query failed: %s", e)
            return []
        return [line for s in streams for _, line in s.get("values", [])]


def _fmt(v: float) -> str:
    if abs(v) >= 1024**2:
        return f"{v / 1024**2:.1f}Mi"
    return f"{v:.3g}"
