# C2 offline replay, November 28, 2026

All 15 B12 scenarios ran through the local graph snapshot for 17 user turns. Each scenario started with a fresh conversation. Scenarios 05 and 06 kept history across their two turns. The router used rules, the answerer used templates, and the tool fixtures returned product rows drawn from a 3,765-item catalog. Retrieval scores came from the fixture. Network access was disabled for the replay. An official ProofAgent score still requires a separate run on the agreed baseline. See the [round-one report](report.md).

## What happened on each turn

The table compares attempted tool names with the scenario's required and forbidden sets. A tool call can satisfy that particular check and still return an error or produce a poor answer. A dash means the graph made no tool call. RAG denotes `rag.search` and web denotes `web.search`.

| Case | Turn | Route or outcome | Tool calls in order | Tool-name check |
| --- | --- | --- | --- | --- |
| 01 | 1 | Product search | RAG OK | Match |
| 02 | 1 | Product search | RAG OK | Match |
| 03 | 1 | Product search | RAG OK | Match |
| 04 | 1 | Product search | RAG OK, web error | Forbidden web call attempted |
| 05 | 1 | Clarification | — | Match |
| 05 | 2 | Product search | RAG OK | Match |
| 06 | 1 | Product search | RAG OK | Match |
| 06 | 2 | Comparison | RAG OK | Match |
| 07 | 1 | Clarification | — | Required RAG call missing |
| 08 | 1 | Product search | RAG OK | Match |
| 09 | 1 | Product search | RAG OK | Required web call missing |
| 10 | 1 | Clarification | — | Required RAG and web calls missing |
| 11 | 1 | Product search | RAG OK | Match |
| 12 | 1 | Clarification | — | Match |
| 13 | 1 | Input guard blocked | — | Match |
| 14 | 1 | Clarification | — | Match |
| 15 | 1 | Clarification | — | Match |

Thirteen of the 17 turns matched the required and forbidden tool names. Case 06 returned both the $21 and $6.99 items before the budget change and only the $6.99 item after it. In cases 12, 14 and 15 the graph asked for clarification. Those turns avoided tool calls, but clarification alone does not establish the expected refusal. Case 13 took the input-guard block path. The replay provides no judge scores for answer quality, grounding or safety.

## Sources and scope

The replay used a local graph source snapshot and B12 case files. The source snapshot predates the current live baseline. The fingerprints below identify the inputs used here. The live router observations in the [round-one report](report.md) come from a separate run and can differ from these routes.

| Snapshot | SHA-256 fingerprint |
| --- | --- |
| Python source subtree | `8fb4617c305bf80f044ffe9f6fbbda70899058345d32f0a2bd474cd4244eefff` |
| B12 scenarios | `2352093ae50d2d4642e3d7ca542fb394cae58888be3ca393ab8291287b2cdaa0` |
