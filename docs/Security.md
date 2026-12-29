# Security & SQL Safety Model

This document outlines the safety measures implemented in `AI_SQL_Analyst` to prevent SQL injections, write access, and unauthorized executions.

```mermaid
graph TD
    Query[NL User Query] --> SQLGen[SQL Generator Agent]
    SQLGen --> SQLValidate[Validator Agent]
    
    SQLValidate -- "Detects writes / schema mismatch" --> Blocked[Canceled and Repaired]
    SQLValidate -- "SELECT only" --> Postgres["PostgreSQL: wrapped, row-capped, never committed"]
```

## 1. Static AST Parsing (sqlglot)

The platform enforces strict rules before executing any generated SQL against the database using `sqlglot` to parse the Abstract Syntax Tree (AST):
- **Read-Only Verification**: The query must compile to a single, isolated `SELECT` AST node. Other statement types, such as `INSERT`, `UPDATE`, `DELETE` or `DROP`, and server-access functions are blocked.
- **Hallucination Detection**: The AST parser inspects all projected columns and referenced tables to cross-reference them with the active dataset's actual Postgres metadata schema. If a query tries to fetch a non-existent column or table, the validator blocks execution and forwards context back to the `repair_agent` to fix the hallucination.

## 2. PostgreSQL Connection Safety

To complement the static validation layer:
- The database user credentials (e.g. `sql_analyst`) should be configured with read-only permissions (`GRANT SELECT ON ALL TABLES IN SCHEMA public TO...`) on production environments.
- Each query runs inside a wrapping subquery, capped at `MAX_RESULT_ROWS` rows (1,000 by default) with a 5 second statement timeout, and the transaction is never committed.
