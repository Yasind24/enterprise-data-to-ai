"""MCP server: lets Claude Desktop, Claude Code or any MCP client use the semantic layer as its business context.

    pip install -e ".[mcp]"
    claude mcp add edai -- python -m edai.mcp_server

The tools return definitions, review status, lineage and SQL-computed counts. The client model can explain and
converse; it cannot change a number, and it cannot approve a definition (approval stays a human step in the app
or CLI). Review state is read from semantic/reviews.json.
"""
from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from .answer import Assistant
from .compiler import lineage as _lineage
from .semantic import ReviewState

server = MCPServer(
    name="edai",
    instructions=("Semantic layer for a fictional electric and gas utility. Use list_definitions first. Report "
                  "counts only from count_metric or answer_question, say whether the definition is approved or a "
                  "proposal, and ask the user to choose when a business term is unresolved."),
)


def _a() -> Assistant:
    return Assistant(ReviewState.load())  # re-read so approvals made in the app or CLI show up


@server.tool()
def list_definitions() -> dict:
    """Business terms, candidate metrics (with source and review status), dimensions and data that is unavailable."""
    a = _a()
    return {"catalog": a.model.catalog(), "compare": a.compare()}


@server.tool()
def count_metric(metric: str, domain: str | None = None) -> dict:
    """Count one metric (active_accounts, active_service_points, active_non_test_accounts), optionally for one
    domain (electric or gas). Returns the value, the SQL that produced it and the rows counted."""
    a = _a()
    value, evidence, sql = a.count(metric, domain)
    m = a.model.metric(metric)
    return {"metric": metric, "status": m["status"], "description": m["description"], "domain": domain,
            "value": value, "sql": sql, "counted": evidence}


@server.tool()
def get_lineage(metric: str, domain: str | None = None) -> list:
    """Lineage from the source artifact to the executed query."""
    a = _a()
    return _lineage(a.model.metric(metric), {"domain": domain} if domain else None, a.model.dataset)


@server.tool()
def answer_question(question: str) -> dict:
    """Run the full pipeline (rules interpreter, review rules, domain routing) on a question."""
    return _a().ask(question).to_dict()


if __name__ == "__main__":
    server.run()
