# Enterprise Data to AI

### Making fragmented enterprise data understandable and usable through AI.

Enterprise data can be large in volume and difficult to interpret. Business definitions live across dashboards, warehouse views, and domain-specific sources. An AI interface needs reliable business meaning behind its answers.

This portfolio explores the journey from scattered data and logic to semantic models and conversational experiences, drawing on patterns from Energy & Utilities.

**Status:** The public demonstration runs locally and as a static page. Platform connectors (BigQuery) are written but not executed; source artifacts are simulated. See [what is real](#what-is-real-simulated-or-planned).

## Explore

| Pattern | What it covers | Status |
| --- | --- | --- |
| [Cross-domain conversational data](case-studies/databricks-enterprise-data.md) | Domain-specific data workspaces, supervisor orchestration, and a conversational UI | Architecture pattern |
| [Business logic to semantic models](case-studies/looker-semantic-layer.md) | Turning dashboard and warehouse logic into a semantic layer that agents can use | Architecture pattern |
| [Public demonstration](demo/README.md) | A fictional utility with conflicting definitions of active customers | **Built**: runnable app, semantic model, review workflow, evals |

## The journey

```mermaid
flowchart LR
    A[Source data and dashboard logic] --> B[Business definitions and conflicts]
    B --> C[Reviewed semantic model]
    C --> D[Domain agents and orchestration]
    D --> E[Answers with evidence]
```

This diagram describes the public demonstration's intended journey.

## What this portfolio makes visible

- **Domain judgment:** identifying grain, filters, business exceptions, and differences between accounts and service points.
- **Semantic modelling:** making definitions explicit and tracing them to source logic.
- **Agent architecture:** choosing domain boundaries and coordinating questions across them.
- **Hands-on delivery:** building a usable interface and measuring its behaviour.

## The demonstration

One question: **“How many active customers do we have?”** Three reports at a fictional utility all call their
number *Active Customers*. They return 3, 4 and 2, and each is right about something.

| | Source (simulated) | Definition | Count |
| --- | --- | --- | --- |
| A | Tableau calculated field | Distinct accounts with an active service point | 3 |
| B | Power BI measure | Active service points | 4 |
| C | Warehouse view | Distinct accounts with an active service point, excluding test accounts | 2 |

What the demo does:

1. **Extracts** each source's logic into a proposed metric (`sources/` → `semantic/metrics.yaml`), keeping a pointer back to the expression it came from.
2. **Compares** the proposals side by side over all six rows of data, so every count can be checked by hand.
3. **Requires review.** “Active customer” stays unresolved until a named person approves one definition. Until then, the assistant asks which meaning you intend and shows what each gives.
4. **Answers from the approved meaning**, with the rows counted, lineage from source artifact to SQL, and a trace of how the supervisor routed the question to the electric and gas agents.
5. **Refuses honestly** when the data isn't there (billing, consumption, history) instead of improvising.

The cross-domain trap it makes visible: the electric agent counts 2 customers and the gas agent counts 1, but the
answer is 2, not 3, because account A001 has both. The supervisor computes cross-domain totals once through the
semantic layer instead of adding up its agents' answers.

```mermaid
flowchart LR
    S[Source artifacts<br/>Tableau · Power BI · SQL view] -->|extract| P[Proposed metrics]
    P -->|human review| R[Approved definition]
    Q[Question] -->|interpreter: rules, Claude or local model<br/>intent only, never numbers| SUP[Supervisor]
    R --> SUP
    SUP --> E[Electric agent]
    SUP --> G[Gas agent]
    SUP -->|cross-domain total| SQL[SQL compiled from<br/>the semantic model<br/>SQLite · DuckDB]
    R -->|export| L[LookML<br/>approved = visible]
    E --> SQL
    G --> SQL
    SQL --> A[Answer + evidence + lineage]
```

### Run it

```bash
pip install -e ".[dev]"          # needs Python 3.10+, depends only on PyYAML
python -m edai compare           # milestone 1: 4 / 3 / 2, with the rows each one counts
python -m edai ask "How many active customers do we have?"
python -m edai serve             # web app on http://127.0.0.1:8765
python -m edai compare --engine duckdb   # same definitions on a second engine
python -m edai lookml --reviews semantic/reviews.example.json   # Looker export
python -m pytest                 # 42 tests
python scripts/evaluate.py       # evaluation, rules interpreter (free, offline)
```

Optional, all free to run:

- **Claude as the interpreter** through Claude Code on a Claude subscription: `python -m edai ask "..." --interpreter claude-code`, or `python -m edai serve --interpreter claude-code`. Any API key in the environment is dropped so the call cannot bill the API.
- **A local open model** through [Ollama](https://ollama.com): `--interpreter ollama --model qwen2.5:7b`.
- **Claude Desktop or Claude Code as the chat front end**: `pip install -e ".[mcp]"`, then `claude mcp add edai -- python -m edai.mcp_server`. The tools expose definitions, review status, lineage and SQL-computed counts; approval stays a human step.

A model only ever turns the question into a validated intent. It cannot supply or alter a number.

### Results

See [evaluation/RESULTS.md](evaluation/RESULTS.md). The rules interpreter passes all 27 specified cases, which
shows the pipeline behaves as designed. On 10 held-out paraphrases, written afterwards and run once without
tuning, it passes **4**. It misses phrasing like “who owes us money?” and follow-ups like “and for natural gas?”,
and it reads “billing accounts” as a billing question. Worse, it answers “dual-fuel customers” with the total
customer count. That gap is the case for a model-backed interpreter. Claude Code (Sonnet), run once with no tuning,
passes **8/10** held-out and **26/27** specified cases. Its misses are refusals, not wrong numbers: it declines
“and for natural gas?” without context, and treats “meters” and “premises” as undefined rather than as service points.

### From reviewed definition to Looker

Once someone approves a meaning, `python -m edai lookml` writes a LookML view in which that metric is the visible
**Active customers** measure and every unapproved proposal is hidden, so the governance decision travels with the
model. [`lookml/`](lookml/) shows the output for an example approval of definition C. The same export is shown live
in step 2 of the app. The tests parse it with an independent LookML parser, rebuild each measure's SQL the way
Looker would, and check the counts on DuckDB, so the export can't drift from the semantic layer.

### What is real, simulated or planned

| Part | Status |
| --- | --- |
| Synthetic data, extraction, semantic model, review workflow, SQL, lineage, domain routing | Implemented, runs locally |
| Query engines: SQLite (default) and DuckDB | Implemented; tests check both give identical counts and evidence for every metric, domain and evaluation question |
| LookML export (`lookml/`) | Generated from the review state: the approved metric is the visible “Active customers” measure, proposals are `hidden: yes`. Parsed with an independent LookML parser and checked against DuckDB in tests; **not validated in a Looker instance** |
| Web app (`edai serve`) and static snapshot (`docs/`) | Implemented |
| Rules interpreter and evaluation | Implemented and run |
| Claude Code interpreter | Implemented and evaluated (Sonnet, see results) |
| Ollama interpreter, MCP server | Implemented, not yet evaluated |
| Tableau, Power BI and warehouse artifacts | Simulated: hand-written files in the formats' style, not exports |
| Supervisor and domain agents | Deterministic routing code, not LLM agents |
| BigQuery | SQL and `bq` commands generated (`python -m edai.bigquery`); **not executed** |
| Effective dates, history, billing | Not modelled; questions about them get an explicit limitation |

## About the patterns

The patterns are generalised architecture approaches, not accounts of any specific organisation. The demonstration is an independent implementation using fictional data and original assets. No client names, datasets, code, dashboard exports, or internal architecture documents are included. Platform integrations are labelled as implemented, simulated, or planned in the table above.

[My profile](https://github.com/Yasind24) · [LinkedIn](https://linkedin.com/in/yasin-d)
