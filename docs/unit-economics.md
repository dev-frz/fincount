# Unit economics

Rates below are the published Live API audio rates as collected from third-party
pricing summaries in November 2026 (about $3 per million audio input tokens and
$12 per million audio output tokens, roughly $0.005 and $0.018 per minute).
Verify against the Google Cloud pricing page before quoting externally. Cloud
Run and Firestore are small and shared across traders, so they are treated as
fixed cost.

## Per entry, measured

| Item | Measured | Cost |
|---|---|---|
| Trader's speech | about 4.5 s audio in | $0.0004 |
| Read-back | about 5 s audio out | $0.0015 |
| Tool calls, transcripts, thinking | text tokens, small | under $0.0005 |
| Per entry | | about $0.0024, about 0.2 rupees |

## Per morning, 100 entries, two-hour rush

| Design | Audio streamed | Cost per morning | Per month (26 mornings) |
|---|---|---|---|
| Microphone open for the whole rush | 120 min in + 8 min out | about $0.75 | about $19.5, about 1,650 rupees |
| Hold to talk (what the page does) | 7.5 min in + 8 min out | about $0.19 | about $4.9, about 410 rupees |

Streaming silence for two hours costs four times the entries themselves. That is
why the trader page sends audio only while the button is held, and why a
hands-free version would need client-side voice activity detection rather than
an open microphone.

## Fixed

One warm Cloud Run instance (1 vCPU, 1 GiB, minimum instances 1) is roughly
$10 a month and serves many traders. Firestore at this volume is within the
free tier.

## What the trader pays

A wholesaler doing 100 entries a morning costs about 410 rupees a month to serve
on the Live API, plus a share of the fixed cost. At a subscription of 999 rupees
a month that is a gross margin around 55 percent with the hold-to-talk design,
and a loss with an always-open microphone. The alternative payer is the lender
or supplier who needs clean credit records, which is the route to a larger
market than the subscription alone.

## Assumptions to replace with field data

Entries per morning, share on credit, average read-back length in Tamil, and
whether traders accept hold-to-talk with wet hands or need a hands-free mode.
