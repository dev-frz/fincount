# FinCount

[![tests](https://github.com/dev-frz/fincount/actions/workflows/tests.yml/badge.svg)](https://github.com/dev-frz/fincount/actions/workflows/tests.yml)

Voice sales capture for wholesale fish traders. This package holds the parts that
need no microphone and no credits: the entry lifecycle, business rules, the agent's
tools and their tests. The ADK agent, the FastAPI server and the Next.js PWA plug
in around it.

## Run the tests

```bash
pip install -e ".[dev]"
pytest
```

## The commit gate

Every sale goes through this lifecycle:

```
DRAFTED -> READ_BACK -> CONFIRMED -> COMMITTED
               |-> (illa / correction) -> DRAFTED
               |-> (credit over limit)  -> HELD_FOR_APPROVAL -> COMMITTED or CANCELLED
               |-> (missing details)    -> FLAGGED_INCOMPLETE -> follow-up mode
```

Stock and dues are written in exactly one place, `SalesTools._commit`, and it
refuses unless the entry is CONFIRMED with a read-back timestamp. The model
cannot mark its own read-back as spoken: `record_read_back` is not in the tool
list, the runtime calls it once the audio for that turn has gone out.

Confirmation policy: cash sales confirm on silence or the next entry, credit sales
need a spoken "sari", and anything over the buyer's limit waits for the owner.

## Layout

```
fincount/domain/models.py      data: SaleEntry, Buyer, StockItem, OwnerApproval, ActionLogLine
fincount/domain/rules.py       pure rules: credit decision, duplicates, aliases, read-back phrase
fincount/domain/lifecycle.py   allowed transitions and the commit gate
fincount/domain/store.py       store contract and the in-memory implementation
fincount/tools/sales_tools.py  the functions the agent calls, each logged with its duration
tests/                         30 tests, run in well under a second
```

## Next

1. `fincount/agent/`: ADK agent with `tools.agent_tool_functions()`, a system prompt
   that speaks `read_back` word for word, and an after-model callback that calls
   `record_read_back`.
2. `fincount/store/firestore_store.py`: same methods as `InMemoryStore`.
3. `fincount/api/`: FastAPI app on Cloud Run with the WebSocket for the PWA and the
   owner approval endpoint.
4. `harness/`: play recorded WAVs with market noise into the Live session, report
   p50 and p95 latency and field accuracy.
