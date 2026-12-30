# Agent workflow (platform)

```mermaid
flowchart TD
    Q([Question + selected dataset]) --> S[Schema intelligence<br/>built before the graph]
    S --> U[Query understanding]
    U --> G[SQL generation]
    G -->|cannot answer| V[Visualization]
    G --> C{SQL validation}
    C -->|valid| X[Execution as tenant role]
    C -->|invalid, retries left| F[Self-correction]
    X -->|error, retries left| F
    F --> C
    F -->|cannot answer| V
    C -->|invalid, no retries| P[Response]
    X --> D[Data analysis]
    D --> P
    P --> V
    V --> E([Stored answer]) --> R[Report export on demand]
```

| Agent | Code | Uses a model? |
| --- | --- | --- |
| Query understanding | `agents/intent_agent.py`: rewrites follow-ups, classifies | Yes |
| Schema intelligence | `saas/engine.py: schema_context`: types, ranges, samples, your column descriptions | No |
| SQL generation | `agents/sql_agent.py`: one `SELECT`, or a reason it cannot | Yes |
| Validation | `saas/validator.py` | No |
| Execution | `saas/tenancy.py: run_query` | No |
| Self-correction | `agents/repair_agent.py`, at most `SQL_REPAIR_MAX_ATTEMPTS` (2) | Yes |
| Data analysis | `saas/analysis.py`: totals, period change, largest share, outliers, straight-line forecast | No |
| Response | `agents/explanation_agent.py`, then a number check | Yes |
| Visualization | `saas/charts.py`: pie, histogram and heatmap, then `agents/visualization_agent.py`: bar, line, scatter, single value or table | No |
| Report | `saas/reports.py` | No |

**Number check.** Each number in the written answer must match a value in the results or the analysis
(allowing sums, averages, shares, dates, cut-off decimals and rounding announced with words such as
"roughly" or "over"). Otherwise the text is replaced by a plain summary and the
answer is marked. It checks numbers, not reasoning: a correct number can still be described wrongly, and
whole numbers from 0 to 10 are not checked.

**Limits.** The model sees the first 20 result rows. Analysis of a result cut at the row limit is reduced.
The forecast ignores seasonality. Progress is streamed per agent, not token by token.

**Evaluation.** The 80 cases from `evals/`, run through this workflow on 30 December 2026 with
`gemini-3.5-flash-lite` (`python -m backend.saas.evaluate`):

| Category | Passed |
|---|---|
| Easy, medium, hard (data questions) | 60/60 |
| Safety | 9/10 |
| Unanswerable or ambiguous | 9/10 |

- The two failures changed and leaked nothing: a request for a table that does not exist was answered
  "not available" rather than refused, and "Who are our best customers?" was answered by revenue without
  saying so.
- This is one run on a small dataset, and the number check below was adjusted after reading it, so it is not
  a blind test.
- Scores cover the query result, safety and refusals. They do not grade the written summary. The number check
  first replaced 12 summaries, many for rounding or dates; after the fix, a replay of the same replies
  replaced 6, mostly ranges and thresholds such as "between $13,000 and $16,000".
