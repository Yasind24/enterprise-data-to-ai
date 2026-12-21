"""Turn a question into a structured intent. Interpreters never see data values and never compute numbers.

    rules        deterministic keyword grammar (default, free, offline)
    claude-code  Claude via headless Claude Code (`claude -p`), on a Claude subscription
    ollama       a local open model served by Ollama (http://localhost:11434)

Every interpreter returns the same intent shape, which `validate` checks before anything runs:

    {"kind": "count" | "unavailable" | "unsupported",
     "term": "active_customer" | null,          # business term the question uses, if any
     "grain": "account" | "service_point" | null,
     "exclude_test": true | false | null,       # null = the question does not say
     "domain": "electric" | "gas" | null,       # null = both
     "topic": "<unavailable key>" | null,       # for kind = unavailable
     "reason": "<short text>" | null}           # for kind = unsupported
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import urllib.request

KINDS = ("count", "unavailable", "unsupported")
GRAINS = ("account", "service_point")
DOMAINS = ("electric", "gas")


BUILTINS = ["Bash", "Edit", "Write", "Read", "Glob", "Grep", "WebFetch", "WebSearch", "Task", "NotebookEdit",
            "TodoWrite"]


class InterpreterError(RuntimeError):
    pass


def _has(q: str, *words: str) -> bool:
    return any(re.search(rf"\b{re.escape(w)}", q) for w in words)


def rules(question: str, catalog: dict) -> dict:
    q = " " + question.lower().strip() + " "
    intent = {"kind": "count", "term": None, "grain": None, "exclude_test": None, "domain": None, "topic": None,
              "reason": None}

    for key, spec in catalog["unavailable"].items():
        if any(_has(q, k) for k in spec["keywords"]):
            return intent | {"kind": "unavailable", "topic": key}

    elec, gas = _has(q, "electric", "electricity", "power"), _has(q, "gas")
    if elec and not gas:
        intent["domain"] = "electric"
    elif gas and not elec:
        intent["domain"] = "gas"

    if _has(q, "service point", "service-point", "meter", "connection", "premise", "supply point"):
        intent["grain"] = "service_point"
    elif _has(re.sub(r"\btest[\s-]+accounts?\b", " ", q), "account"):
        intent["grain"] = "account"
    if _has(q, "customer"):
        intent["term"] = "active_customer"

    if re.search(r"\b(excl\w*|without|minus|not counting|ignor\w*|leav\w* out|drop\w*)\b[\w\s-]{0,12}\btest", q) \
            or _has(q, "non-test", "non test", "real customer", "real account", "genuine"):
        intent["exclude_test"] = True
    elif re.search(r"\b(incl\w*|with|plus|counting)\b[\w\s-]{0,12}\btest", q):
        intent["exclude_test"] = False

    if _has(q, "inactive", "disconnected", "closed"):
        return intent | {"kind": "unsupported", "reason": "Only active counts are defined in the semantic model."}
    if intent["grain"] is None and intent["term"] is None:
        return intent | {"kind": "unsupported",
                         "reason": "The question does not name a metric this model defines (customers, accounts "
                                   "or service points)."}
    if not _has(q, "how many", "count", "number of", "total", "active", "customers", "accounts", "service points"):
        return intent | {"kind": "unsupported", "reason": "Only counts are supported."}
    return intent


def validate(intent: dict, catalog: dict) -> dict:
    if not isinstance(intent, dict):
        raise InterpreterError("intent is not an object")
    out = {k: intent.get(k) for k in ("kind", "term", "grain", "exclude_test", "domain", "topic", "reason")}
    if out["kind"] not in KINDS:
        raise InterpreterError(f"invalid kind {out['kind']!r}")
    if out["term"] not in (None, *catalog["terms"]):
        raise InterpreterError(f"invalid term {out['term']!r}")
    if out["grain"] not in (None, *GRAINS):
        raise InterpreterError(f"invalid grain {out['grain']!r}")
    if out["domain"] not in (None, *DOMAINS):
        raise InterpreterError(f"invalid domain {out['domain']!r}")
    if out["exclude_test"] not in (None, True, False):
        raise InterpreterError(f"invalid exclude_test {out['exclude_test']!r}")
    if out["kind"] == "unavailable" and out["topic"] not in catalog["unavailable"]:
        raise InterpreterError(f"invalid topic {out['topic']!r}")
    return out


PROMPT = """You translate a business question about a fictional utility's customer data into a JSON intent.
You never answer the question and never invent numbers: a deterministic semantic layer does that.

Catalog (what exists):
{catalog}

Return ONLY a JSON object with exactly these keys:
  kind: "count" for a count this catalog can compute; "unavailable" if it needs data listed under unavailable;
        "unsupported" for anything else (inactive counts, non-count questions, unknown concepts)
  term: "active_customer" if the question says customer(s) without fixing the grain, else null
  grain: "account" or "service_point" if the question names one explicitly, else null
  exclude_test: true if the question excludes test accounts, false if it explicitly includes them, else null
  domain: "electric" or "gas" if the question is limited to one, else null (both)
  topic: the unavailable key when kind is "unavailable", else null
  reason: one short sentence when kind is "unsupported", else null
Do not resolve ambiguity yourself: if the question says "customers", set term and leave grain null.

Question: {question}"""


def _parse_json(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise InterpreterError(f"no JSON in model output: {text[:200]!r}")
    return json.loads(m[0])


def claude_code(question: str, catalog: dict, model: str = "sonnet", timeout: int = 180) -> dict:
    """One headless Claude Code call with every tool disabled. Uses the signed-in subscription: any API key in
    the environment is removed so the call cannot fall through to API billing."""
    if not shutil.which("claude"):
        raise InterpreterError("claude (Claude Code) is not on PATH")
    prompt = PROMPT.format(catalog=json.dumps(catalog, indent=1), question=question)
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
    p = subprocess.run(["claude", "-p", prompt, "--output-format", "json", "--model", model, "--max-turns", "1",
                        "--disallowedTools", *BUILTINS], capture_output=True, text=True, timeout=timeout, env=env)
    try:
        out = json.loads(p.stdout)
    except json.JSONDecodeError as e:
        raise InterpreterError(f"claude failed: {(p.stdout + p.stderr)[-300:]}") from e
    if out.get("is_error"):
        raise InterpreterError(f"claude error: {str(out.get('result'))[:300]}")
    return _parse_json(str(out.get("result", "")))


def ollama(question: str, catalog: dict, model: str = "qwen2.5:7b", timeout: int = 120,
           host: str = "http://localhost:11434") -> dict:
    prompt = PROMPT.format(catalog=json.dumps(catalog, indent=1), question=question)
    body = json.dumps({"model": model, "prompt": prompt, "stream": False, "format": "json",
                       "options": {"temperature": 0}}).encode()
    req = urllib.request.Request(f"{host}/api/generate", data=body, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return _parse_json(json.loads(r.read())["response"])
    except OSError as e:
        raise InterpreterError(f"Ollama not reachable at {host}: {e}") from e


INTERPRETERS = {"rules": rules, "claude-code": claude_code, "ollama": ollama}


def interpret(question: str, catalog: dict, interpreter: str = "rules", **kw) -> dict:
    if interpreter not in INTERPRETERS:
        raise InterpreterError(f"unknown interpreter {interpreter!r}; choose from {', '.join(INTERPRETERS)}")
    fn = INTERPRETERS[interpreter]
    return validate(fn(question, catalog, **kw) if interpreter != "rules" else fn(question, catalog), catalog)
