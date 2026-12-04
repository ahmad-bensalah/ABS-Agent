#!/usr/bin/env bash
# End-to-end ABS-agent demo: no cluster and no LLM API key needed.
#
# - mock Prometheus on the Docker bridge IP, mock kubectl with canned cluster state
# - a throwaway local GitOps repo with the checkout manifests
# - a scripted (replay) agent run; pass MODEL=<name> to use a real model instead
#
# Usage: examples/demo/run_demo.sh            (from the repository root)
#        MODEL=claude-sonnet-5-5 examples/demo/run_demo.sh
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
DEMO="$ROOT/examples/demo"
WORK="${WORK:-$(mktemp -d -t abs-agent-demo-XXXX)}"
PORT="${PORT:-9099}"
# The Docker bridge gateway is reachable from the host and from the sandbox container.
HOST_IP="${HOST_IP:-$(docker network inspect bridge -f '{{(index .IPAM.Config 0).Gateway}}')}"
MODEL="${MODEL:-replay}"

echo "Demo workspace: $WORK"

# 1. GitOps repo (must be a clean git repo)
rm -rf "$WORK/gitops-demo"
cp -r "$DEMO/gitops" "$WORK/gitops-demo"
git -C "$WORK/gitops-demo" init -q
git -C "$WORK/gitops-demo" add -A
git -C "$WORK/gitops-demo" -c user.email=demo@example.com -c user.name=demo commit -qm "checkout manifests"

# 2. Mock Prometheus
python3 "$DEMO/mock_prometheus.py" --host "$HOST_IP" --port "$PORT" &
PROM_PID=$!
trap 'kill $PROM_PID 2>/dev/null || true' EXIT
sleep 1

# 3. Scripted agent steps
python3 "$DEMO/make_replay.py" > "$WORK/replay.jsonl"
model_args=(--agent.model.name "$MODEL")
if [[ "$MODEL" == "replay" ]]; then
  model_args+=(--agent.model.replay_path "$WORK/replay.jsonl")
fi

# 4. Investigate
cd "$ROOT"
abs-agent incident \
  --config config/incident.yaml --config "$DEMO/demo.yaml" \
  --alert_file "$DEMO/alert.json" \
  "${model_args[@]}" \
  --context.prometheus_url "http://$HOST_IP:$PORT" \
  --context.kubectl "$DEMO/mock_cluster/bin/kubectl" \
  --context.kubeconfig "$DEMO/mock_cluster/kubeconfig.yaml" \
  --env.repo.path "$WORK/gitops-demo" \
  --gitops.enabled true --gitops.github_repo acme/gitops-demo --gitops.dry_run true \
  --output_dir "$WORK/out" "$@"

echo
echo "RCA: $(find "$WORK/out" -name rca.md | head -1)"
