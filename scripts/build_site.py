"""Build the static GitHub Pages snapshot (docs/index.html) from the same code the local app runs.

The page embeds the state and precomputed answers for the suggested and evaluation questions under every
review state, so a visitor can approve a definition and replay answers without a server. Free-text questions
need the local app (python -m edai serve).
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from edai import ROOT  # noqa: E402
from edai.answer import Assistant  # noqa: E402
from edai.semantic import ReviewState  # noqa: E402
from edai.server import state_payload  # noqa: E402
from edai.lookml import view as lookml_view  # noqa: E402

WEB = ROOT / "web" / "index.html"
OUT = ROOT / "docs" / "index.html"


def norm(q: str) -> str:  # must match norm() in web/index.html
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", q.lower())).strip()


def main():
    html = WEB.read_text()
    chips = json.loads("[" + re.search(r"const CHIPS = \[(.*?)\];", html, re.S)[1].rstrip().rstrip(",") + "]")
    qs = list(dict.fromkeys(chips + [c["q"] for f in ("questions", "heldout")
                                     for c in yaml.safe_load((ROOT / "evaluation" / f"{f}.yaml").read_text())["cases"]]))
    base = Assistant(ReviewState())
    answers, lookml = {}, {}
    for state in ["none", *base.model.glossary["active_customer"]["candidates"]]:
        a = Assistant(ReviewState())
        if state != "none":
            a.model.approve("active_customer", state, "a reviewer", "")
        answers[state] = {norm(q): a.ask(q).to_dict() for q in qs}
        lookml[state] = lookml_view(a.model)
    snap = {"base": state_payload(base, "static"), "answers": answers, "lookml": lookml}
    blob = json.dumps(snap, default=str).replace("</", "<\\/")
    OUT.parent.mkdir(exist_ok=True)
    marker = '<script>\n"use strict";'
    assert marker in html
    OUT.write_text(html.replace(marker, f'<script type="application/json" id="snapshot">{blob}</script>\n{marker}', 1))
    print(f"wrote {OUT} ({OUT.stat().st_size // 1024} KB, {len(qs)} questions x {len(answers)} review states)")


if __name__ == "__main__":
    main()
