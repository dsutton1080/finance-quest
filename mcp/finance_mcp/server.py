"""Finance Quest MCP server (stdio, read-only) for opencode.

The tools themselves live in tools.py so the web chat can share them.
"""
from __future__ import annotations

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from . import tools

RO = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)

mcp = MCPServer(
    name="finance",
    instructions=(
        "Read-only access to the household's finances (User 1's and User 2's Plaid-linked bank and card "
        "accounts plus an email-notification ledger). Every tool takes an optional `person` "
        "(\"User 1\" or \"User 2\"; omit for both). Existing tools default to personal books, excluding business. "
        "Pass books=business only for business questions; the one shared business ignores person. "
        "Use business_profit_and_loss for business income, expenses, profit and owner movements. Always state the `data_freshness` dates when quoting "
        "numbers, and repeat any warnings. Never invent figures that a tool did not return. "
        "For purchase questions call affordability_check."
        + (f"\n\nFacts the household has confirmed about their finances:\n{tools.CFG.notes()}" if tools.CFG.notes() else "")
    ),
)

for _fn in tools.TOOLS:
    mcp.tool(annotations=RO)(_fn)


def main() -> None:
    mcp.run("stdio")


if __name__ == "__main__":
    main()
