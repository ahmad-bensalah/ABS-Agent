from absagent.sre.alerts import AlertGroup
from absagent.sre.context import ContextConfig, ContextGatherer, redact


def test_redact_masks_secrets():
    text = "DB_PASSWORD=hunter2\napi_key: abc123\nreplicas: 3"
    out = redact(text)
    assert "hunter2" not in out and "abc123" not in out
    assert "replicas: 3" in out


def test_default_queries_scope_to_pod():
    g = ContextGatherer(ContextConfig(prometheus_url=""))
    qs = g.default_queries("shop", "checkout-abc", "")
    assert all('namespace="shop",pod="checkout-abc"' in q for q in qs)
    assert g.default_queries("", "", "") == []


def test_gather_survives_missing_tools(alert_payload):
    cfg = ContextConfig(prometheus_url="", kubectl="definitely-not-kubectl", loki_url="")
    out = ContextGatherer(cfg).gather(AlertGroup.model_validate(alert_payload))
    assert "kubectl not found" in out
    assert "## Pods" in out
    assert "Could not read logs: kubectl not found" in out
    assert "lines analysed" not in out


def test_gather_disabled(alert_payload):
    assert ContextGatherer(ContextConfig(enabled=False)).gather(AlertGroup.model_validate(alert_payload)) == ""
