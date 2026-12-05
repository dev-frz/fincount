# Submission text

## Prototype brief

FinCount is a voice agent that keeps the books for a wholesale fish trader while
the trader is selling. Sales at a wholesale fish stall happen between 5 and 7 am,
with wet hands, in heavy noise, and far too fast to write anything down. The
accounts get reconstructed from memory around 11 am, and by then weights, rates
and who took credit are half guesses. Credit disputes and lost dues follow.

The trader holds a button on the phone and says the sale the way they already
say it: "Selvi akka-ku sankara 10 kilo, 380 rate, kadan." The agent, built on
the Gemini Live API with native audio, understands Tamil, Tanglish, Hindi or
English, extracts buyer, fish, weight, rate and payment mode, drafts the entry,
and reads it back in one short phrase in the trader's language. Nothing is
written to stock or credit until that read-back has been spoken and the trader
has confirmed, a rule enforced in code, not in the prompt. A credit sale that
would push a buyer over their limit waits for the owner's approval on the
owner's phone. An entry with a missing detail is parked, and after the rush the
agent asks about it in follow-up mode. Payments against dues go through the same
read-back and confirmation. Spoken corrections, cancel last entry, a spoken day
summary, a live action log and a latency counter are on screen.

Measured on real Tamil recordings with real market noise: median 1.7 seconds
from end of speech to the first reply byte, all five fields right on the clean
clips except one mis-heard rate, with names surviving noise better than numbers,
which is exactly what the read-back gate exists to catch. Hold-to-talk keeps the
Live API cost at about 410 rupees per trader per month at 100 entries a morning.

Who it helps: wholesale fish, vegetable, flower and meat traders who extend
credit and have no records, and the lenders and suppliers who need those records
to exist. Stack: Gemini Live API (gemini-3.8-live) on Vertex AI, a Python agent
on the Agent Development Kit with FastAPI on Cloud Run, a mobile web app,
unit-tested business rules, Firestore-shaped store.

## Build journey

The idea came from standing at a stall at 6 am and then watching the same trader
write up the morning at 11 am from memory. The gap between selling and recording
was the product.

The reviewers' feedback changed the design before a line of voice code existed.
They asked for confirmation gates before any credit or stock write. My first
draft had the agent "decide per entry", which a careful reader could see meant a
wrong credit line at 6 am with nobody noticing. I moved the gate into code: an
entry passes through drafted, read back, confirmed and committed, and the one
function that writes stock or dues refuses unless the read-back timestamp and
the confirmation exist. The model cannot set that timestamp; the runtime sets it
only after the model has actually produced the read-back audio.

Testing then changed three more things. Short entries never completed at all
until I understood that server-side voice detection needs to hear the speech
stop, so the phone now sends a second of faint room noise when the button is
released. Noise tests showed that at 20 dB the buyer and fish were still right
every time while ten kilos became a quarter kilo, which turned the gate from a
safety feature into the core of the product story. And the trader's own test
found the bug that mattered most: "Selvi akka" never matched the buyer "Selvi",
so her credit sales had never touched her dues. Spoken names now resolve to the
ledger name, honorifics and all.

Two honest lessons. The native-audio Live model is not served from India, so the
app runs in Mumbai and reaches the model in Iowa, and the latency budget shows
it. And a planned Next.js app became two plain HTML pages served by the agent's
own FastAPI process, because a solo builder with nine days needs one service, not
three.
