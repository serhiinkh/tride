# Gemini CLI Instructions

## Agent rules — see MANDATORY AGENTS.md
@AGENTS.md is the single source of truth for backend/frontend conventions (layered architecture, workspace layout, data models, Python import/nesting rules). It is shared across Claude, Gemini, Cursor, Copilot, Windsurf — update it there, not here.

## Operational Mandates
1. **Prioritize Project-Specific Tools (Dogfooding)**
   - This project implements a Model Context Protocol (MCP) server for project-level RAG. When asked about the project's architecture, domain, or specific document contents:
   - **Always consider using `mcp_tride_query` or `mcp_tride_search` first**, even if a `README.md` is available.
   - These tools provide semantically richer and potentially more up-to-date information than static documentation.
