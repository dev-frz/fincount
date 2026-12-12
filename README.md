# FinCount

[![tests](https://github.com/dev-frz/fincount/actions/workflows/tests.yml/badge.svg)](https://github.com/dev-frz/fincount/actions/workflows/tests.yml)

Voice sales capture for wholesale fish traders. This package holds the parts that
need no microphone and no credits: the entry lifecycle, business rules, the agent's
tools and their tests. The ADK agent, the FastAPI server and the Next.js PWA plug
in around it.

## Docs

- [Architecture](docs/architecture.md): components and regions, the per-entry sequence, the commit gate, data model, tool contracts, latency budget
- [Latency and noise results](docs/latency-and-noise.md): real Tamil clips under real market noise at 20, 10 and 0 dB
- [Submission brief](docs/submission.md): the problem, the solution and the build journey
- [Unit economics](docs/unit-economics.md): per-entry and per-morning cost, why hold-to-talk, margin at 999 rupees a month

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
fincount/harness/              noise mixing and field-accuracy scoring for recorded clips
tests/                         73 tests, run in about two seconds
```

## First live test

```bash
pip install -e ".[agent,dev]"
cp .env.example .env   # fill in your project id
set -a; source .env; set +a
gcloud auth application-default login
ffmpeg -i my_recording.m4a -ac 1 -ar 16000 -sample_fmt s16 recordings/selvi_sankara.wav
python scripts/stream_wav.py recordings/selvi_sankara.wav --then-say sari --save-reply reply.wav
```

The script streams the recording into the live agent, prints what the model heard,
every tool call and result, what it said back, and the latency from end of audio
to first reply audio. `fincount/agent/read_back_observer.py` watches the event
stream and records the read-back only after the model actually produced output.

## Run the web app locally

```bash
set -a; source .env; set +a
uvicorn fincount.api.app:app --reload --port 8080
```

Open http://localhost:8080 on the trader side (hold the button and speak) and
http://localhost:8080/owner on the owner side. On first visit the trader page
asks for the stall language (Tamil, Hindi or English) and the confirmation
style (quick: cash sales confirm on silence; careful: every sale needs a spoken
yes). The choice is stored on the phone and sent as `?lang=&confirm=` on the
WebSocket; the server picks the voice, the prompt and the read-back wording from
it. Change it any time from the settings button. The microphone needs `localhost`
or HTTPS, so on a phone use the Cloud Run URL.

## Deploy to Cloud Run

```bash
scripts/setup_gcp.sh <project-id>   # once: APIs, credentials, Firestore, .env
python scripts/check_gcp.py          # proves credentials, the model and its region
scripts/deploy.sh                    # builds from source, prints the URLs
```

Two regions, on purpose. The app and Firestore run in `CLOUD_RUN_REGION`
(asia-south1, Mumbai) so the trader's phone has a short hop. The Live
native-audio model is only served from US and EU regions, so
`GOOGLE_CLOUD_LOCATION` stays us-central1 and Cloud Run reaches it over
Google's backbone. The deploy script sets session affinity and one minimum
instance so a WebSocket stays on one warm instance for a whole rush. The
prototype keeps sales in memory per instance; Firestore is the next step.

## Latency and noise harness

No microphone needed, runs against the deployed server, repeatable.

1. Record each entry as a clean clip on your phone, and separately a minute of
   market noise. Convert to 16 kHz mono WAV:
   `ffmpeg -i clip.m4a -ac 1 -ar 16000 -sample_fmt s16 recordings/clean/01_selvi_sankara.wav`
2. Describe what each clip says in `recordings/clean/entries.json`
   (see `entries.example.json`).
3. Mix: `python scripts/mix_noise.py --noise recordings/noise/market.wav --snr 20 10 0`
4. Run per condition: `python scripts/run_latency.py recordings/mixed/clean`,
   then `10db`, then `0db`. Each prints a markdown row with p50 and p95
   latency (end of audio to first reply byte, at the client) and per-field
   accuracy for buyer, fish, kilograms, rate and payment mode.

## Next

1. `fincount/store/firestore_store.py`: same methods as `InMemoryStore`, so
   sales survive an instance restart.
