#!/usr/bin/env python3
"""Write the scripted agent run used by the demo (`--agent.model.name replay`).

The replay model plays these tool calls back in order, so the demo needs no LLM API key.
With a real model (e.g. `--agent.model.name claude-sonnet-5-5`) the agent decides the
steps itself.

    python3 examples/demo/make_replay.py > replay.jsonl
"""

import json

REPO = "/gitops-demo"
POD = "checkout-7d9f8b6c4-x2x9k"

RCA = {
    "summary": "checkout pods are OOMKilled during cache warm-up and crash loop; checkout is down for all 3 replicas.",
    "root_cause": (
        "Revision 7 raised the JVM heap to -Xmx384m (JAVA_OPTS) but the container memory limit stayed at 256Mi. "
        "During price-cache warm-up the JVM grows past the cgroup limit and the kernel OOM-kills it (exit 137)."
    ),
    "confidence": "high",
    "evidence": [
        {
            "source": f"k8s_describe pod {POD} --namespace shop",
            "excerpt": "Last State: Terminated  Reason: OOMKilled  Exit Code: 137\nLimits: memory: 256Mi\nJAVA_OPTS: -Xms256m -Xmx384m",
        },
        {
            "source": f"log_signatures {POD} --namespace shop --previous true",
            "excerpt": "2x ERROR Application run failed: java.lang.OutOfMemoryError: Java heap space",
        },
        {
            "source": 'prom_range container_memory_working_set_bytes{namespace="shop",container="checkout"} 30',
            "excerpt": "max=2.684e+08 (256Mi limit) in every 5-minute restart cycle",
        },
        {
            "source": "k8s_rollout_history deployment/checkout --namespace shop",
            "excerpt": "7  perf: raise JVM heap to -Xmx384m for larger price cache (PR #482)",
        },
    ],
    "affected_resources": ["shop/deployment/checkout"],
    "remediation": [
        {
            "action": "Raise the checkout memory limit from 256Mi to 512Mi (and request to 384Mi) so the 384m heap plus JVM overhead fits.",
            "risk": "low",
            "rollback": "Revert this commit; Argo CD restores the previous limits.",
            "gitops_change": True,
        },
        {
            "action": "Add a JVM option such as -XX:MaxRAMPercentage instead of a fixed -Xmx so heap follows the container limit.",
            "risk": "medium",
            "rollback": "Remove the JVM option.",
            "gitops_change": False,
        },
        {
            "action": "Add a CI policy check that the container memory limit is at least 1.3x -Xmx.",
            "risk": "low",
            "rollback": "Disable the policy.",
            "gitops_change": False,
        },
    ],
}


def call(i: int, thought: str, tool: str, args: dict) -> dict:
    return {
        "message": thought,
        "tool_calls": [
            {"type": "function", "id": f"call_{i}", "function": {"name": tool, "arguments": json.dumps(args)}}
        ],
    }


STEPS = [
    (
        "The alert says checkout is crash looping. Hypotheses: (1) OOM, (2) failing dependency, (3) bad config from a recent rollout. Start with the pod state.",
        "k8s_describe",
        {"resource": "pod", "name": POD, "namespace": "shop"},
    ),
    (
        "Last state is OOMKilled with exit 137, and JAVA_OPTS sets -Xmx384m while the limit is 256Mi. Check the crashed container's logs.",
        "log_signatures",
        {"source": POD, "namespace": "shop", "previous": "true"},
    ),
    (
        "The JVM dies with OutOfMemoryError during cache warm-up. Confirm memory reaches the limit in Prometheus.",
        "prom_range",
        {
            "query": 'max by (pod) (container_memory_working_set_bytes{namespace="shop",container="checkout"})',
            "minutes": 30,
        },
    ),
    (
        "Memory peaks at the 256Mi limit in every cycle. Look for the change that introduced this.",
        "k8s_rollout_history",
        {"target": "deployment/checkout", "namespace": "shop"},
    ),
    (
        "Revision 7 raised the heap without raising the limit. Find the manifest in the GitOps repo.",
        "bash",
        {"command": f"grep -rn -e 'Xmx' -e 'memory:' {REPO}/apps/checkout"},
    ),
    (
        "Raise the limit to 512Mi so heap plus JVM overhead fits.",
        "str_replace_editor",
        {
            "command": "str_replace",
            "path": f"{REPO}/apps/checkout/deployment.yaml",
            "old_str": '              cpu: "1"\n              memory: 256Mi',
            "new_str": '              cpu: "1"\n              memory: 512Mi',
        },
    ),
    (
        "Keep the request realistic for the scheduler as well.",
        "str_replace_editor",
        {
            "command": "str_replace",
            "path": f"{REPO}/apps/checkout/deployment.yaml",
            "old_str": "              memory: 192Mi",
            "new_str": "              memory: 384Mi",
        },
    ),
    (
        "Write the root-cause analysis with the evidence collected.",
        "str_replace_editor",
        {"command": "create", "path": "/root/rca.json", "file_text": json.dumps(RCA, indent=2)},
    ),
    ("Submit the RCA and the manifest change for human review.", "submit_rca", {}),
]

if __name__ == "__main__":
    actions = [call(i, t, n, a) for i, (t, n, a) in enumerate(STEPS, 1)]
    print(json.dumps({"demo": actions}))
