import importlib.machinery
import importlib.util
import sys
from pathlib import Path

from absagent import TOOLS_DIR
from absagent.sre import log_analysis

LINES = [
    "2026-12-04T09:00:01Z INFO starting checkout v1.4.2 on 10.0.0.12:8080",
    "2026-12-04T09:00:02Z ERROR connection refused to postgres-0.db:5432 after 3000ms",
    "2026-12-04T09:00:03Z ERROR connection refused to postgres-0.db:5432 after 3001ms",
    "2026-12-04T09:00:04Z WARN retrying request 7f9c2a1e-1111-2222-3333-444455556666",
    "2026-12-04T09:00:05Z ERROR connection refused to postgres-0.db:5432 after 2999ms",
    "java.lang.OutOfMemoryError: Java heap space",
    "",
]


def _load_tool():
    path = TOOLS_DIR / "logs" / "bin" / "log_signatures"
    loader = importlib.machinery.SourceFileLoader("log_signatures_tool", str(path))
    spec = importlib.util.spec_from_loader("log_signatures_tool", loader)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["log_signatures_tool"] = mod
    loader.exec_module(mod)
    return mod


def test_cluster_groups_and_ranks():
    sigs = log_analysis.cluster(LINES)
    top = sigs[0]
    assert top.level == "ERROR"
    assert top.count == 3
    assert "<N>" in top.pattern and "<TS>" in top.pattern
    assert sum(s.count for s in sigs) == len([line for line in LINES if line])


def test_render_hides_info_by_default():
    out = log_analysis.render(log_analysis.cluster(LINES))
    assert "3x" in out
    assert "starting checkout" not in out
    assert "OutOfMemoryError" in out


def test_sandbox_tool_matches_host_module():
    tool = _load_tool()
    host = [(s.pattern, s.level, s.count) for s in log_analysis.cluster(LINES)]
    sandbox = [(s.pattern, s.level, s.count) for s in tool.cluster(LINES)]
    assert host == sandbox
    assert Path(log_analysis.__file__).exists()
