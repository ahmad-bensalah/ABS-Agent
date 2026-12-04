import json
from pathlib import Path

import pytest

SAMPLE_ALERT = {
    "version": "4",
    "groupKey": '{}:{alertname="KubePodCrashLooping", namespace="shop"}',
    "status": "firing",
    "receiver": "abs-agent",
    "groupLabels": {"alertname": "KubePodCrashLooping"},
    "commonLabels": {
        "alertname": "KubePodCrashLooping",
        "namespace": "shop",
        "pod": "checkout-7d9f8b6c4-x2x9k",
        "container": "checkout",
        "severity": "critical",
    },
    "commonAnnotations": {
        "summary": "Pod is crash looping.",
        "description": "Pod shop/checkout-7d9f8b6c4-x2x9k (checkout) is restarting 2.5 times / 10 minutes.",
    },
    "externalURL": "http://alertmanager.monitoring:9093",
    "alerts": [
        {
            "status": "firing",
            "labels": {
                "alertname": "KubePodCrashLooping",
                "namespace": "shop",
                "pod": "checkout-7d9f8b6c4-x2x9k",
                "container": "checkout",
                "severity": "critical",
            },
            "annotations": {"summary": "Pod is crash looping."},
            "startsAt": "2026-12-04T09:00:00Z",
            "endsAt": "0001-01-01T00:00:00Z",
            "generatorURL": "http://prometheus.monitoring:9090/graph?g0.expr=...",
            "fingerprint": "a1b2c3d4e5f6",
        }
    ],
}

VALID_RCA = {
    "summary": "checkout is OOMKilled on startup, causing CrashLoopBackOff.",
    "root_cause": "Memory limit of 256Mi is below the JVM heap of 384Mi set in JAVA_OPTS.",
    "confidence": "high",
    "evidence": [
        {
            "source": "k8s_describe pod checkout-7d9f8b6c4-x2x9k --namespace shop",
            "excerpt": "Last State: Terminated\n  Reason: OOMKilled",
        },
    ],
    "affected_resources": ["shop/deployment/checkout"],
    "remediation": [
        {"action": "Raise memory limit to 512Mi", "risk": "low", "rollback": "Revert the commit", "gitops_change": True}
    ],
}


@pytest.fixture
def alert_payload() -> dict:
    return json.loads(json.dumps(SAMPLE_ALERT))


@pytest.fixture
def alert_file(tmp_path: Path, alert_payload) -> Path:
    p = tmp_path / "alert.json"
    p.write_text(json.dumps(alert_payload))
    return p


@pytest.fixture
def valid_rca() -> dict:
    return json.loads(json.dumps(VALID_RCA))
