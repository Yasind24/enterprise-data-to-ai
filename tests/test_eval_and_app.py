import json
import subprocess
import sys
import threading
import urllib.request
from http.server import ThreadingHTTPServer

import yaml

from edai import ROOT
from edai.answer import Assistant
from edai.bigquery import commands
from edai.semantic import ReviewState
from edai.server import make_handler

sys.path.insert(0, str(ROOT / "scripts"))
from evaluate import assistant_for, grade  # noqa: E402


def test_main_question_set_passes_with_rules():
    cases = yaml.safe_load((ROOT / "evaluation" / "questions.yaml").read_text())["cases"]
    asts = {}
    for c in cases:
        a = asts.setdefault(c["state"], assistant_for(c["state"]))
        assert grade(a.ask(c["q"]).to_dict(), c["expect"]) == [], c["id"]


def test_every_acceptance_check_is_covered():
    cases = yaml.safe_load((ROOT / "evaluation" / "questions.yaml").read_text())["cases"]
    assert {c["check"] for c in cases} == {"deterministic_counts", "ambiguous_question", "definition_approval",
                                           "lineage", "missing_data", "domain_scope", "agent_integration"}


def test_bigquery_commands_are_only_printed():
    cmds = commands("p", "d")
    assert cmds[0].startswith("bq ") and len(cmds) == 5


def test_cli_compare():
    out = subprocess.run([sys.executable, "-m", "edai", "compare"], cwd=ROOT, capture_output=True, text=True,
                         check=True).stdout
    assert " 4 " in out and " 3 " in out and " 2 " in out


def test_http_api_roundtrip():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(Assistant(ReviewState()), False, ["rules"]))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"

    def post(path, body):
        req = urllib.request.Request(base + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    try:
        with urllib.request.urlopen(base + "/api/state") as r:
            assert json.loads(r.read())["reviews"]["approved"] == {}
        assert post("/api/ask", {"question": "How many active customers?"})[1]["status"] == "clarify"
        assert post("/api/ask", {"question": "x", "interpreter": "claude-code"})[0] == 400  # not enabled
        assert post("/api/review", {"action": "approve", "term": "active_customer",
                                    "metric": "active_accounts", "reviewer": ""})[0] == 400
        code, s = post("/api/review", {"action": "approve", "term": "active_customer", "metric": "active_accounts",
                                       "reviewer": "R"})
        assert code == 200 and s["reviews"]["approved"] == {"active_customer": "active_accounts"}
        assert post("/api/ask", {"question": "How many active customers?"})[1]["value"] == 3
    finally:
        httpd.shutdown()
