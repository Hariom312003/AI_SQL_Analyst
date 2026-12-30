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
| Visualization | `agents/visualization_agent.py`: bar, line, scatter, single value or table | No |
| Report | `saas/reports.py` | No |

**Number check.** Each number in the written answer must match a value in the results or the analysis
(allowing rounding, sums, averages and shares). Otherwise the text is replaced by a plain summary and the
answer is marked. It checks numbers, not reasoning: a correct number can still be described wrongly, and
whole numbers from 0 to 10 are not checked.

**Limits.** The model sees the first 20 result rows. Analysis of a result cut at the row limit is reduced.
The forecast ignores seasonality. Progress is streamed per agent, not token by token.

**Quality is not measured for this workflow.** The platform was tested with the offline rule-based provider
only. The 80-case evaluation scores the original workflow, not this one.
