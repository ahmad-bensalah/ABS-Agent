<div align="center">

# ABS-agent

**An AI SRE for Kubernetes incidents: from Prometheus alert to evidence-backed root cause and a reviewed GitOps fix.**

[![CI](https://github.com/ahmad-bensalah/ABS-Agent/actions/workflows/pytest.yaml/badge.svg)](https://github.com/ahmad-bensalah/ABS-Agent/actions/workflows/pytest.yaml)
![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12-blue)
![License](https://img.shields.io/badge/license-MIT-green)
![Kubernetes](https://img.shields.io/badge/kubernetes-read--only-326CE5?logo=kubernetes&logoColor=white)
![Prometheus](https://img.shields.io/badge/prometheus-alertmanager-E6522C?logo=prometheus&logoColor=white)

[Quick start](#quick-start) · [Demo](#run-the-demo-no-cluster-no-api-key) · [How it works](#how-it-works) · [Safety](#safety-model) · [Configuration](#configuration)

</div>

---

When an alert fires, ABS-agent investigates it the way an on-call engineer would:

1. It reads the Alertmanager notification and gathers metrics, pod state, events and logs.
2. It runs an LLM agent in a sandbox with **read-only** Kubernetes and Prometheus tools. The agent forms hypotheses, tests them, and discards the ones the evidence rules out.
3. It writes a **root-cause analysis**: a summary, the cause, a confidence level, evidence (the exact command and its output), and remediation steps, each with a risk level and a rollback plan.
4. If a manifest change fixes the problem, it edits your **GitOps repository** and, after **you approve it**, opens a **draft pull request**. Argo CD or Flux applies the change only after a human merges it.

ABS-agent never changes your cluster directly.

<p align="center">
  <img src="docs/images/incident-investigation.svg" alt="ABS-agent investigating a KubePodCrashLooping alert" width="900">
</p>

## Features

| | |
|---|---|
| 🚨 **Alert ingestion** | Alertmanager webhook (v4) as a file (`abs-agent incident`) or as an HTTP receiver (`abs-agent serve-alerts`). Includes bearer-token auth, deduplication per alert group, and skipping of resolved alerts. |
| 🔎 **Context gathering** | PromQL range queries around the alert start, pod status, `describe`, events, and recent logs (from `kubectl` or Loki). Secret-looking values are redacted. |
| 🧾 **Log analysis** | Normalises timestamps, IDs, IPs and numbers, groups lines into signatures, and ranks them by severity and count. |
| ☸️ **Kubernetes tools** | `k8s_get`, `k8s_describe`, `k8s_logs`, `k8s_events`, `k8s_top`, `k8s_rollout_history`, `prom_query`, `prom_range`, `log_signatures`, all behind a read-only guard. |
| 🧭 **Root-cause analysis** | A validated JSON schema (`rca.json`) plus a Markdown report (`rca.md`). Every claim needs evidence. |
| 🛠️ **Remediation** | Each suggested step has a risk level and a rollback plan. Steps that change manifests are made in the GitOps repo. |
| 🔀 **GitOps PRs with human approval** | A y/N prompt in the terminal, then a **draft** PR labelled `needs-human-approval` with optional reviewers. Nothing is merged automatically. |
| 🤖 **Any LLM** | Claude, GPT, Gemini, local models and more, through [LiteLLM](https://github.com/BerriAI/litellm). |

## Screenshots

<details open>
<summary><b>Human approval before any change</b></summary>
<br>
<p align="center"><img src="docs/images/approval.svg" alt="Approval prompt showing the RCA and the diff" width="900"></p>
</details>

<details>
<summary><b>The root-cause report (rca.md)</b></summary>
<br>
<p align="center"><img src="docs/images/rca-report.svg" alt="Rendered RCA report" width="900"></p>
</details>

<details>
<summary><b>Webhook receiver for Alertmanager</b></summary>
<br>
<p align="center"><img src="docs/images/webhook.svg" alt="serve-alerts accepting, deduplicating and rejecting requests" width="900"></p>
</details>

<details>
<summary><b>Command-line interface</b></summary>
<br>
<p align="center"><img src="docs/images/cli-help.svg" alt="abs-agent --help" width="800"></p>
</details>

> The screenshots come from `examples/demo/run_demo.sh`. That script uses a **simulated** cluster and Prometheus, and replays a scripted agent run, so anyone can reproduce them. With a real model, the agent chooses its own steps.

## Quick start

**Requirements:** Python 3.11+, Docker (the agent's tools run in a container), and an API key for your LLM provider.

```bash
git clone https://github.com/ahmad-bensalah/ABS-Agent.git
cd ABS-Agent
uv venv && source .venv/bin/activate
uv pip install -e '.[dev]'
cp .env.example .env        # add your model key, GITHUB_TOKEN, Prometheus URL
```

Investigate one alert, saved as an Alertmanager JSON payload:

```bash
abs-agent incident \
  --alert_file alert.json \
  --agent.model.name claude-sonnet-5-5 \
  --context.prometheus_url http://prometheus.monitoring:9090 \
  --context.kubeconfig ~/.kube/abs-agent-view.yaml
```

To have the agent also propose a manifest fix as a draft PR:

```bash
abs-agent incident --alert_file alert.json --agent.model.name claude-sonnet-5-5 \
  --context.kubeconfig ~/.kube/abs-agent-view.yaml \
  --env.repo.github_url https://github.com/<owner>/<gitops-repo> \
  --gitops.enabled true --gitops.reviewers '["oncall-lead"]'
```

Each run writes these files to `trajectories/incidents/<incident-id>/`:

| File | Contents |
|---|---|
| `rca.md`, `rca.json` | The root-cause analysis |
| `<id>.traj` | Every thought, tool call and observation (open it with `abs-agent inspect`) |
| `<id>.patch` | The proposed manifest change, if any |

## Run the demo (no cluster, no API key)

```bash
examples/demo/run_demo.sh
```

The demo starts a mock Prometheus, a mock `kubectl` and a throwaway GitOps repo. It then replays a scripted investigation of a `KubePodCrashLooping` alert. The cause in the demo: a JVM heap was raised to 384m while the container limit stayed at 256Mi. GitOps runs in dry-run mode, so nothing is pushed. To let a real model drive the same scenario:

```bash
MODEL=claude-sonnet-5-5 examples/demo/run_demo.sh
```

## How it works

```mermaid
flowchart LR
    AM[Alertmanager] -->|webhook / JSON| IN[Alert ingestion]
    IN --> CTX[Context gathering<br/>metrics · pods · events · logs]
    CTX --> AG[LLM agent<br/>in Docker sandbox]
    AG <-->|read-only| K8S[(Kubernetes)]
    AG <-->|PromQL| PROM[(Prometheus)]
    AG -->|edits manifests| GIT[GitOps repo checkout]
    AG --> RCA[rca.json / rca.md]
    RCA --> APP{Human approval}
    GIT --> APP
    APP -->|yes| PR[Draft PR<br/>needs-human-approval]
    PR -->|human merges| CD[Argo CD / Flux]
    CD --> K8S
```

| Component | Path |
|---|---|
| Alert models, incident problem statement | `absagent/sre/alerts.py`, `absagent/agent/problem_statement.py` |
| Context gathering, redaction | `absagent/sre/context.py` |
| Log signatures | `absagent/sre/log_analysis.py`, `tools/logs/` |
| Read-only tool bundles | `tools/k8s/`, `tools/prometheus/` |
| RCA schema and `submit_rca` | `absagent/sre/rca.py`, `tools/submit_rca/` |
| Approval gate and GitOps PRs | `absagent/sre/gitops.py`, `absagent/run/hooks/incident.py` |
| CLI and webhook server | `absagent/run/run_incident.py`, `absagent/run/serve_alerts.py` |
| Prompt, tools and guardrails | `config/incident.yaml` |
| Agent loop, sandbox, tool calling (core) | `absagent/agent/`, `absagent/environment/`, `absagent/tools/` |

## Webhook mode

```bash
export ABS_AGENT_WEBHOOK_TOKEN=change-me
abs-agent serve-alerts --host 0.0.0.0 --port 9095 \
  --agent.model.name claude-sonnet-5-5 \
  --gitops.enabled true --env.repo.github_url https://github.com/<owner>/<gitops-repo>
```

```yaml
# alertmanager.yml
receivers:
  - name: abs-agent
    webhook_configs:
      - url: http://abs-agent.ops.svc:9095/alerts
        send_resolved: false
        http_config:
          authorization:
            credentials: change-me
```

Each new firing alert group starts one investigation, with at most `--max_workers` running at once. Repeats of the same group are ignored for `--dedupe_minutes`. In webhook mode the approval step is the draft PR review.

## Safety model

| Layer | What it does |
|---|---|
| **RBAC (the real guarantee)** | Give ABS-agent a ServiceAccount bound to the built-in `view` ClusterRole. It can read workloads, events and logs, but cannot read Secrets or change anything. |
| **Read-only wrapper** | `tools/k8s/bin/_kubectl_ro` allows only get, describe, logs, top, events, `rollout history\|status` and `auth can-i`. It blocks Secrets and impersonation. |
| **Command filter** | The agent's shell blocks `kubectl`, `helm`, `argocd`, `flux`, `git push` and `git commit`. Only the wrapper receives the kubeconfig. |
| **Redaction** | Values that look like passwords or tokens are masked before they reach the model or a PR. |
| **Human approval** | A y/N prompt in the terminal, a **draft** PR, and the `needs-human-approval` label. ABS-agent never merges anything. |

```bash
kubectl create serviceaccount abs-agent -n ops
kubectl create clusterrolebinding abs-agent-view --clusterrole=view --serviceaccount=ops:abs-agent
```

## Configuration

| Setting | CLI flag | Environment variable |
|---|---|---|
| LLM | `--agent.model.name` | provider key, e.g. `ANTHROPIC_API_KEY` |
| Prometheus | `--context.prometheus_url` | `ABS_AGENT_PROMETHEUS_URL` |
| Loki (optional) | `--context.loki_url` | `ABS_AGENT_LOKI_URL` |
| Read-only kubeconfig | `--context.kubeconfig`, `--context.kube_context` | `ABS_AGENT_KUBECONFIG` |
| Extra PromQL (`{namespace}`, `{pod}`, `{workload}` are filled in) | `--context.extra_promql` | |
| GitOps repo | `--env.repo.github_url` or `--gitops.github_repo owner/name` | |
| Approval | `--gitops.approval cli\|pr-only`, `--gitops.dry_run` | |
| PR labels / reviewers | `--gitops.labels`, `--gitops.reviewers` | |
| Push and open PRs | | `GITHUB_TOKEN` |
| Webhook auth | `--auth_token` | `ABS_AGENT_WEBHOOK_TOKEN` |

Run `abs-agent incident --help` for every option.

**Local clusters (kind):** run the sandbox on the kind network and use the internal kubeconfig:

```bash
kind get kubeconfig --internal > ~/.kube/kind-internal.yaml
abs-agent incident ... --context.kubeconfig ~/.kube/kind-internal.yaml --env.deployment.docker_args '["--network=kind"]'
```

## Development

```bash
pytest -m "not slow"          # fast suite
ruff check absagent tests && ruff format --check absagent tests
```

- Tests marked `slow` need Docker.
- Tests marked `network` need a GitHub fixture repo and are skipped unless `ABS_AGENT_TEST_REPO=<owner>/<repo>` is set.
- To regenerate the README screenshots, run the demo and then `docs/scripts/render_terminal_svg.py`.

## Roadmap

- [ ] Slack / Microsoft Teams notifications with the RCA summary
- [ ] Runbook retrieval (link `runbook_url` annotations into the prompt)
- [ ] Tempo / Jaeger traces as an evidence source
- [ ] Incident memory: reuse past RCAs for recurring alerts
- [ ] Helm chart for running `serve-alerts` in-cluster

## License

MIT. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
