# Architecture

## Components and regions

| Component | Where | Why |
|---|---|---|
| Trader page and owner page, plain HTML served by FastAPI | Cloud Run, asia-south1 (Mumbai) | short hop from the trader's phone; one service, no build step |
| ADK agent, one live session per trader connection | same Cloud Run service | tool registry, session state, bidirectional streaming loop |
| Gemini Live API, gemini-3.8-live, audio in and audio out | Vertex AI, us-central1 | the native-audio Live model is served from US and EU regions only; Cloud Run reaches it over Google's backbone |
| Business rules and tools, `fincount/domain` and `fincount/tools` | in the service | pure Python, unit tested without a microphone |
| Store | in memory for the prototype, Firestore next | same method set, swap is one class |

## Sequence for one entry

```mermaid
sequenceDiagram
    participant T as Trader's phone
    participant S as Cloud Run (FastAPI + ADK)
    participant G as Gemini Live (Vertex AI)
    participant D as Store
    T->>S: PCM audio over WebSocket (hold to talk), then 1 s silence + end
    S->>G: audio stream
    G-->>S: input transcription ("heard")
    G->>S: function call propose_sale(buyer, fish, kg, rate, mode)
    S->>D: write entry, state DRAFTED (no stock, no credit touched)
    S-->>T: tool call + entries (action log)
    S->>G: function response {entry_id, read_back, missing_fields}
    G-->>S: audio of the read-back, word for word
    S-->>T: reply audio + "said" transcript + latency
    Note over S: turn complete after audio: record_read_back(entry) -> READ_BACK
    alt trader says "sari" (or 3 s silence on a cash sale)
        G->>S: confirm_sale(entry_id, explicit)
        S->>D: CONFIRMED -> commit: stock -kg, dues +amount -> COMMITTED
    else trader says "illa, 12 kilo"
        G->>S: correct_sale(entry_id, kilograms=12)
        S->>D: back to DRAFTED, read-back stamp cleared
        G-->>T: new read-back
    else credit over limit, or rate below the fish's base price
        S->>D: HELD_FOR_APPROVAL + approval record with reasons
        Note over T: owner approves or rejects on /owner
    else fields missing
        S->>D: FLAGGED_INCOMPLETE, asked after the rush
    end
```

## Entry lifecycle and the gate

```
DRAFTED -> READ_BACK -> CONFIRMED -> COMMITTED
               |-> (illa / correction) -> DRAFTED
               |-> (credit over limit)  -> HELD_FOR_APPROVAL -> COMMITTED or CANCELLED
               |-> (missing details)    -> FLAGGED_INCOMPLETE -> follow-up mode
```

Stock and dues are written in exactly one function, `SalesTools._commit`, which
calls `assert_commit_gate_open`: state must be CONFIRMED, with a read-back
timestamp, a confirmation timestamp and no missing fields. The model cannot set
the read-back timestamp: `record_read_back` is not in its tool list. The runtime
sets it after the model has actually produced output for that entry and the turn
completed (`fincount/agent/read_back_observer.py`). Every transition is checked
against an allow-list (`fincount/domain/lifecycle.py`), so a prompt injection or
a confused model cannot jump from draft to committed.

Confirmation is tiered by risk: cash sales confirm after three seconds of
silence following the read-back; credit sales need a spoken "sari"; anything
that would push a buyer over their credit limit waits for the owner.

## Data model

| Collection | Fields | Notes |
|---|---|---|
| buyers | name, credit_limit, outstanding_dues | headroom = limit - dues |
| stock | fish_name, opening_kilograms, kilograms_available, base_rate, aliases | aliases map spoken names (sangara, voval, pomfret) to one canonical fish; base_rate is the owner's floor price |
| entries | entry_id, created_at, buyer_name, fish_name, kilograms, rate_per_kilogram, payment_mode, state, read_back_spoken_at, confirmed_at, committed_at, approval_id | the system of record |
| approvals | approval_id, entry_id, buyer_name, amount, reasons, projected_dues, credit_limit, rate_per_kilogram, base_rate, status, requested_at, resolved_at | one per held sale; reasons are credit_over_limit, below_base_rate, or both |
| payments | payment_id, buyer_name, amount, status, read_back_spoken_at, settled_at, dues_before, dues_after | a payment against dues; settled only after its read-back was spoken and the trader confirmed |
| action_log | at, action, entry_id, details, duration_milliseconds | every tool call, shown live on the trader page |

## Tool contracts

Exposed to the model (`SalesTools.agent_tool_functions`):

| Tool | Precondition | Effect |
|---|---|---|
| propose_sale(buyer, fish, kg, rate, mode) | none | new DRAFTED entry; returns read_back, missing_fields, possible_duplicate, needs_explicit_confirmation, below_base_rate |
| confirm_sale(entry_id, explicit) | entry READ_BACK; credit needs explicit=true | commit, or hold for owner (credit over limit, rate below base), or flag incomplete; returns a reason instead of raising |
| correct_sale(entry_id, changed fields) | entry exists | back to DRAFTED with the patch; must be read back again |
| check_stock(fish) | none | kilograms left, alias resolved |
| check_buyer_credit(buyer, amount) | none | within_limit, projected_dues, headroom |
| flag_incomplete_entry(entry_id) | entry READ_BACK | FLAGGED_INCOMPLETE |
| cancel_last_entry() | an entry exists | CANCELLED; reverses stock and dues if it was committed |
| record_payment(buyer, amount) | buyer exists | PENDING payment; returns read_back with the balance after |
| confirm_payment(payment_id) | payment read back | SETTLED; dues reduced, may go negative for an advance |
| list_incomplete_entries() | none | flagged entries, for follow-up mode after the rush |
| reopen_entry(entry_id) | entry FLAGGED_INCOMPLETE | back to DRAFTED; must be read back again |
| generate_day_summary() | none | counts, cash and credit totals, payments received, pending approvals, stock opening/sold/left with base rate, dues |

Not exposed to the model: `record_read_back` and `record_payment_read_back` (runtime
observer only), `resolve_owner_approval` (owner's HTTP endpoint), `set_base_rate`
(owner page). Every call is logged with its duration.

## Latency budget, measured

End of speech to first reply audio byte at the client: median 1.7 s, p95 2.3 s
on real Tamil clips (see latency-and-noise.md). Rough split: server-side
end-of-speech detection about 0.5 to 1 s, model plus tool round trip about
0.7 s, network India to Mumbai to us-central1 and back about 0.3 s. The Live
session is opened once when the page loads, not per entry, so session setup
(about 2 s) is paid once per rush.

## Cost controls built into the design

The microphone only streams while the button is held. See unit-economics.md.
