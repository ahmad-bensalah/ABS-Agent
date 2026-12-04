from absagent.agent.problem_statement import IncidentProblemStatement
from absagent.sre.alerts import AlertGroup


def test_parse_alertmanager_payload(alert_file):
    group = AlertGroup.from_file(alert_file)
    assert group.status == "firing"
    assert len(group.firing) == 1
    assert group.scope() == {"namespace": "shop", "pod": "checkout-7d9f8b6c4-x2x9k", "container": "checkout"}
    assert group.title == "KubePodCrashLooping (shop/checkout-7d9f8b6c4-x2x9k)"
    assert "crash looping" in group.summary()


def test_incident_id_is_stable_and_group_scoped(alert_payload):
    a = AlertGroup.model_validate(alert_payload)
    b = AlertGroup.model_validate(alert_payload)
    assert a.incident_id == b.incident_id
    alert_payload["groupKey"] = "other"
    assert AlertGroup.model_validate(alert_payload).incident_id != a.incident_id


def test_incident_problem_statement(alert_payload):
    ps = IncidentProblemStatement(alert=AlertGroup.model_validate(alert_payload), context="## Pods\nall bad")
    assert ps.id.startswith("inc-")
    assert "Pre-gathered context" in ps.get_problem_statement()
    fields = ps.get_extra_fields()
    assert fields["namespace"] == "shop"
    assert fields["pod"] == "checkout-7d9f8b6c4-x2x9k"
    assert fields["incident_context"].startswith("## Pods")
    # round-trips through the problem statement union used by configs and replays
    again = IncidentProblemStatement.model_validate_json(ps.model_dump_json())
    assert again.id == ps.id
