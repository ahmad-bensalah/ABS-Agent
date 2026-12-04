from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from absagent.agent.problem_statement import IncidentProblemStatement
from absagent.environment.repo import GithubRepoConfig
from absagent.run.hooks import incident as incident_hooks
from absagent.run.hooks.incident import GitOpsPRHook, RcaSaveHook
from absagent.run.serve_alerts import AlertDispatcher, ServeAlertsConfig, create_app
from absagent.sre.alerts import AlertGroup
from absagent.sre.gitops import APPROVAL_LABEL, GitOpsPRConfig, ask_cli_approval, open_gitops_pr
from absagent.sre.rca import RootCauseAnalysis
from absagent.types import AgentRunResult


@pytest.fixture
def rca(valid_rca):
    return RootCauseAnalysis.model_validate(valid_rca)


def test_cli_approval_defaults_to_no_without_tty(rca, capsys):
    assert not ask_cli_approval(rca=rca, diff="+x", interactive=False)
    assert ask_cli_approval(rca=rca, diff="+x", interactive=True, input_fn=lambda _: "y")
    assert not ask_cli_approval(rca=rca, diff="+x", interactive=True, input_fn=lambda _: "")


def test_open_gitops_pr_is_draft_and_labelled():
    env, api = MagicMock(), MagicMock()
    api.pulls.create.return_value = SimpleNamespace(number=7, html_url="https://github.com/o/r/pull/7")
    cfg = GitOpsPRConfig(enabled=True, base_branch="main", reviewers=["oncall-lead"])
    url = open_gitops_pr(
        env=env,
        repo_dir="/o__r",
        owner="o",
        repo="r",
        incident_id="inc-1",
        title="Crash",
        body="b",
        config=cfg,
        token="t",
        logger=MagicMock(),
        api=api,
    )
    assert url.endswith("/pull/7")
    assert api.pulls.create.call_args.kwargs["draft"] is True
    assert api.pulls.create.call_args.kwargs["head"] == "abs-agent/incident-inc-1"
    assert APPROVAL_LABEL in api.issues.add_labels.call_args.kwargs["labels"]
    api.pulls.request_reviewers.assert_called_once()
    assert not hasattr(api.pulls, "merge") or not api.pulls.merge.called


def test_open_gitops_pr_dry_run_does_not_push():
    env, api = MagicMock(), MagicMock()
    out = open_gitops_pr(
        env=env,
        repo_dir="/o__r",
        owner="o",
        repo="r",
        incident_id="inc-1",
        title="t",
        body="b",
        config=GitOpsPRConfig(dry_run=True),
        token="",
        logger=MagicMock(),
        api=api,
    )
    assert out is None
    assert all("git push" not in c.kwargs["input"] for c in env.communicate.call_args_list)
    api.pulls.create.assert_not_called()


def _hook(monkeypatch, rca, alert_payload, approval, answer):
    env = MagicMock()
    env.repo = GithubRepoConfig(github_url="https://github.com/o/gitops")
    ps = IncidentProblemStatement(alert=AlertGroup.model_validate(alert_payload))
    run = SimpleNamespace(env=env, problem_statement=ps, output_dir=None)
    rca_hook = RcaSaveHook()
    rca_hook.rca = rca
    hook = GitOpsPRHook(GitOpsPRConfig(enabled=True, approval=approval), rca_hook)
    hook.on_init(run=run)
    opened = MagicMock(return_value="https://github.com/o/gitops/pull/1")
    monkeypatch.setattr(incident_hooks, "open_gitops_pr", opened)
    monkeypatch.setattr(incident_hooks, "ask_cli_approval", lambda **_: answer)
    return hook, opened


def test_hook_needs_approval_before_pr(monkeypatch, rca, alert_payload):
    hook, opened = _hook(monkeypatch, rca, alert_payload, "cli", answer=False)
    hook.on_instance_completed(result=AgentRunResult(info={"submission": "diff --git a b"}, trajectory=[]))
    opened.assert_not_called()

    hook, opened = _hook(monkeypatch, rca, alert_payload, "cli", answer=True)
    hook.on_instance_completed(result=AgentRunResult(info={"submission": "diff --git a b"}, trajectory=[]))
    opened.assert_called_once()
    assert opened.call_args.kwargs["owner"] == "o" and opened.call_args.kwargs["repo"] == "gitops"


def test_hook_skips_without_diff(monkeypatch, rca, alert_payload):
    hook, opened = _hook(monkeypatch, rca, alert_payload, "pr-only", answer=True)
    hook.on_instance_completed(result=AgentRunResult(info={"submission": ""}, trajectory=[]))
    opened.assert_not_called()


class _RecordingDispatcher(AlertDispatcher):
    def __init__(self, config):
        super().__init__(config)
        self.ran = []

    def _run(self, group):
        self.ran.append(group.incident_id)


@pytest.fixture
def client():
    cfg = ServeAlertsConfig.model_construct(max_workers=1, dedupe_minutes=60, auth_token="s3cret")
    dispatcher = _RecordingDispatcher(cfg)
    app = create_app(dispatcher)
    return app.test_client(), dispatcher


def test_webhook_queues_dedupes_and_authenticates(client, alert_payload):
    c, dispatcher = client
    assert c.post("/alerts", json=alert_payload).status_code == 401
    headers = {"Authorization": "Bearer s3cret"}
    r = c.post("/alerts", json=alert_payload, headers=headers)
    assert r.status_code == 202 and r.get_json()["status"] == "queued"
    r = c.post("/alerts", json=alert_payload, headers=headers)
    assert r.get_json()["status"] == "duplicate"
    alert_payload["status"] = "resolved"
    alert_payload["groupKey"] = "other"
    assert c.post("/alerts", json=alert_payload, headers=headers).get_json()["status"] == "ignored"
    assert c.post("/alerts", data="nope", headers=headers).status_code == 400
    dispatcher._pool.shutdown(wait=True)
    assert len(dispatcher.ran) == 1


@pytest.mark.parametrize(
    "value", ["acme/gitops-demo", "https://github.com/acme/gitops-demo", "github.com/acme/gitops-demo.git"]
)
def test_hook_accepts_owner_name_or_url(value):
    hook = GitOpsPRHook(GitOpsPRConfig(enabled=True, github_repo=value), RcaSaveHook())
    hook._env = MagicMock()
    assert hook._target_repo() == ("acme", "gitops-demo")
