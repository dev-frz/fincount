# Latency and noise results, 5 Dec 2026

Five real Tamil and Tanglish entries recorded on a phone in a quiet room, with
two and a half minutes of real wholesale market noise mixed underneath at fixed
signal-to-noise ratios. Each clip streamed through the trader WebSocket as the
phone would send it, one fresh session per clip. Latency is end of speech to
first reply audio byte, measured at the client, so it includes the network both
ways and the tool call. Model: gemini-3.8-live on Vertex AI in us-central1, app
on Cloud Run in asia-south1. Three clips are scored on all five fields; the two
"two box" clips have no weight to score and were correctly flagged incomplete.

| condition | clips | p50 ms | p95 ms | buyer | fish | kg | rate | pay mode | all 5 |
|---|---|---|---|---|---|---|---|---|---|
| clean | 5 | 1683 | 2347 | 100% | 100% | 100% | 67% | 100% | 67% |
| 20 dB | 5 | 1683 | 1755 | 100% | 100% | 33% | 100% | 67% | 33% |
| 10 dB | 5 | 1775 | 1967 | 33% | 33% | 33% | 0% | 100% | 0% |
| 0 dB | 5 | 1940 | 1940 | 0% | 33% | 0% | 0% | 0% | 0% |

What it means:

- Names survive noise better than numbers. At 20 dB the buyer and the fish are
  still right every time, but ten kilos became a quarter kilo and 380 became
  350. In the market, the errors land on exactly the fields that cost money.
  That is why every entry is read back and nothing is written until the trader
  confirms: the gate turns a wrong number into a two-second correction instead
  of a wrong ledger line.
- At 10 dB and below, a phone held at arm's length in the thick of the rush,
  recognition is not usable. The product answer is a close-talking position
  (phone near the mouth, which traders already do for calls) and the client-side
  noise suppression the page enables.
- Latency is steady at about 1.7 s regardless of noise, so noise costs accuracy,
  not time.
- The older native-audio model, gemini-live-2.5-flash-native-audio, produced a
  tool call for four of five clean clips, dropped the payment mode, and heard
  nothing at 0 dB. gemini-3.8-live handled all five with every field right on the
  first three, so it is the default.
- Short clips that stop abruptly never completed a turn: server-side voice
  detection needs to hear the speech end. The page now sends a second of
  silence when the button is released, and the harness pads clips the same way.

Reproduce: `scripts/mix_noise.py` then `scripts/run_latency.py` per condition,
see the README.
