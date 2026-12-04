# ABS-agent

ABS-agent is an LLM agent for SRE incident response on Kubernetes. It receives a
Prometheus alert, investigates with read-only tools, writes a root-cause analysis (RCA)
backed by evidence, and can propose a fix as a **draft** GitOps pull request. A human
must approve that PR before anything changes.

```
Alertmanager ──► abs-agent ──► context gathering ──► agent in sandbox ──► RCA (rca.json / rca.md)
   webhook        incident      metrics, pods,        k8s_* (read-only)        │
   or JSON file   serve-alerts  events, log           prom_query/range         ▼
                                signatures            log_signatures      manifest edit in GitOps repo
                                                      str_replace_editor        │
                                                                                ▼
                                                    you approve (y/N) ──► draft PR, label needs-human-approval
                                                                          ──► human merges ──► Argo CD / Flux syncs
```

## What it does

| Feature | Where |
|---|---|
| Prometheus alert ingestion (Alertmanager webhook v4, file or HTTP) | `absagent/sre/alerts.py`, `absagent/run/serve_alerts.py` |
| Incident context: PromQL range queries, pod status, describe, events, logs (kubectl or Loki) | `absagent/sre/context.py` |
| Log analysis: normalise and group log lines into ranked error signatures | `absagent/sre/log_analysis.py`, `tools/logs` |
| Kubernetes troubleshooting tools for the agent (read-only) | `tools/k8s`, `tools/prometheus` |
| Root-cause analysis with a validated schema | `absagent/sre/rca.py`, `tools/submit_rca` |
| Remediation suggestions with risk and rollback for each step | RCA `remediation[]` |
| GitOps PR generation with human approval | `absagent/sre/gitops.py`, `absagent/run/hooks/incident.py` |

The agent loop, sandboxed execution, tool calling and repository handling are the
general-purpose core (`absagent/agent`, `absagent/environment`, `absagent/tools`). It
can still work on code issues with `abs-agent run`.

## Install

Requires Python 3.11+ and Docker (the agent runs its tools in a container).

```bash
uv venv && uv pip install -e '.[dev]'
```

```bash
cp .env.example .env   # then add your model API key, GITHUB_TOKEN, Prometheus URL
```

## Quick start: one alert

Save an Alertmanager payload as `alert.json` (see `tests/sre/conftest.py` for an example), then run:

```bash
abs-agent incident --alert_file alert.json --agent.model.name claude-sonnet-5-5 --context.prometheus_url http://localhost:9090 --context.kubeconfig ~/.kube/abs-agent-view.yaml
```

The run writes these files to `trajectories/incidents/<incident-id>/`:
- `rca.md` / `rca.json`: summary, root cause, confidence, evidence, remediation
- `<id>.traj`: every step the agent took (open it with `abs-agent inspect`)

To let the agent propose a manifest fix, attach your GitOps repo and enable PRs:

```bash
abs-agent incident --alert_file alert.json --agent.model.name claude-sonnet-5-5 --env.repo.github_url https://github.com/<owner>/<gitops-repo> --gitops.enabled true
```

When the agent changed manifests, you see the RCA and the diff and must answer `y`.
Only then does ABS-agent push a branch `abs-agent/incident-<id>` and open a **draft**
PR labelled `needs-human-approval`. Use `--gitops.dry_run true` to commit in the sandbox
without pushing.

> **Local clusters (kind, minikube):** the sandbox container must reach the API server.
> Add `--env.deployment.docker_args='["--network=host"]'`.

## Webhook mode

```bash
ABS_AGENT_WEBHOOK_TOKEN=change-me abs-agent serve-alerts --host 0.0.0.0 --port 9095 --agent.model.name claude-sonnet-5-5 --gitops.enabled true --env.repo.github_url https://github.com/<owner>/<gitops-repo>
```

Alertmanager receiver:

```yaml
receivers:
  - name: abs-agent
    webhook_configs:
      - url: http://abs-agent.ops.svc:9095/alerts
        send_resolved: false
        http_config:
          authorization:
            credentials: change-me
```

Each new firing alert group starts one investigation (at most `--max_workers` at a time).
Repeats of the same group are ignored for `--dedupe_minutes`. Webhook mode always uses
`approval: pr-only`: the draft PR review is the approval step.

## Safety model

ABS-agent never changes the cluster. It has these layers of protection:

1. **RBAC (the real guarantee).** Give ABS-agent a kubeconfig for a ServiceAccount bound
   to the built-in `view` ClusterRole. That role can read workloads, events and logs, but
   cannot read Secrets or change anything.
   ```bash
   kubectl create serviceaccount abs-agent -n ops
   kubectl create clusterrolebinding abs-agent-view --clusterrole=view --serviceaccount=ops:abs-agent
   ```
2. **Read-only tool wrapper.** `tools/k8s/bin/_kubectl_ro` allows only get, describe,
   logs, top, events, `rollout history|status` and `auth can-i`. It blocks Secrets and
   impersonation.
3. **Command filter.** The agent's shell blocks `kubectl`, `helm`, `argocd`, `flux`,
   `git push` and `git commit` (`config/incident.yaml`). The kubeconfig is only passed to
   the wrapper, so raw `kubectl` in the sandbox has no credentials.
4. **Secret redaction.** Values that look like passwords or tokens are masked in the
   gathered context.
5. **Human approval.** Changes go only to a draft PR, after a `y` in the terminal
   (`approval: cli`) or as a reviewable draft (`approval: pr-only`). ABS-agent never
   merges anything.

## Configuration

| Setting | CLI flag | Environment variable |
|---|---|---|
| Prometheus URL | `--context.prometheus_url` | `ABS_AGENT_PROMETHEUS_URL` |
| Loki URL (optional) | `--context.loki_url` | `ABS_AGENT_LOKI_URL` |
| Read-only kubeconfig | `--context.kubeconfig` | `ABS_AGENT_KUBECONFIG` |
| kube context | `--context.kube_context` | |
| Extra PromQL (`{namespace}`, `{pod}`, `{workload}` are filled in) | `--context.extra_promql` | |
| GitOps repo | `--env.repo.github_url` or `--gitops.github_repo owner/name` | |
| Approval mode | `--gitops.approval cli\|pr-only` | |
| PR reviewers | `--gitops.reviewers '["alice"]'` | |
| Webhook auth token | `--auth_token` | `ABS_AGENT_WEBHOOK_TOKEN` |
| GitHub token (push + PR) | | `GITHUB_TOKEN` |
| Model and keys | `--agent.model.name ...` | provider keys, e.g. `ANTHROPIC_API_KEY` |

The prompt, tools and guardrails for incident mode are in `config/incident.yaml`.
Run `abs-agent incident --help` to see every option.

## Development

```bash
pytest -m "not slow"
```

Tests marked `network` need a GitHub fixture repository and are skipped unless
`ABS_AGENT_TEST_REPO=<owner>/<repo>` is set. Tests marked `slow` need Docker.

## License

MIT. See `LICENSE` and `NOTICE`.
