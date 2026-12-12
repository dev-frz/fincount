"""FastAPI app: the trader page and its live WebSocket, the owner page and its
approval endpoints, and a JSON view of entries and the action log.

One process holds one store (in memory for the prototype), so the trader's
phone and the owner's phone see the same sales. Each WebSocket connection gets
its own ADK live session."""

import asyncio
import json
from pathlib import Path

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from google.adk.agents.live_request_queue import LiveRequestQueue
from google.adk.runners import InMemoryRunner
from google.genai import types
from pydantic import BaseModel

from fincount.agent.agent import INPUT_AUDIO_MIME_TYPE, build_agent, build_run_config, normalize_language
from fincount.agent.read_back_observer import ReadBackObserver
from fincount.api.live_bridge import TurnClock, translate
from fincount.domain.models import Buyer, EntryState, StockItem
from fincount.domain.rules import needs_explicit_confirmation
from fincount.domain.store import InMemoryStore
from fincount.tools.sales_tools import SalesTools

STATIC = Path(__file__).parent / "static"
APP_NAME = "fincount"
SILENCE_CONFIRM_SECONDS = 3.0


def seeded_store() -> InMemoryStore:
    store = InMemoryStore()
    store.save_buyer(Buyer(name="Selvi", credit_limit=5000, outstanding_dues=1000))
    store.save_buyer(Buyer(name="Kumar", credit_limit=2000, outstanding_dues=1900))
    store.save_buyer(Buyer(name="Raja", credit_limit=10000, outstanding_dues=0))
    store.save_stock_item(StockItem(fish_name="sankara", kilograms_available=100, opening_kilograms=100, base_rate=350, aliases=["sangara", "shankara", "sankra", "red snapper"]))
    store.save_stock_item(StockItem(fish_name="vanjaram", kilograms_available=40, opening_kilograms=40, base_rate=600, aliases=["seer fish", "vanjiram", "vanjram", "vancharam"]))
    store.save_stock_item(StockItem(fish_name="vaaval", kilograms_available=25, opening_kilograms=25, base_rate=400, aliases=["pomfret", "vavval", "voval", "vowal", "vaval"]))
    store.save_stock_item(StockItem(fish_name="nethili", kilograms_available=60, opening_kilograms=60, base_rate=100, aliases=["anchovy"]))
    return store


def seed_pending_approval(tools: SalesTools) -> dict:
    """Demo data: one sale already waiting for the owner, so the approval flow can be
    tried from the owner page before anyone has spoken. It goes through the same
    tools as a spoken sale (draft, read-back, confirm), and stays held, not committed:
    Raja's vaaval at 300 is below the base price of 400."""
    proposed = tools.propose_sale(
        buyer_name="Raja", fish_name="vaaval", kilograms=5, rate_per_kilogram=300, payment_mode="cash"
    )
    tools.record_read_back(proposed["entry_id"])
    return tools.confirm_sale(proposed["entry_id"], explicit=True)


CONFIRM_MODES = ("quick", "careful")  # quick: cash sales confirm on silence; careful: always say yes


def normalize_confirm_mode(mode: str | None) -> str:
    return mode if mode in CONFIRM_MODES else "quick"


class AppState:
    """One store shared by every connection; one agent and runner per trader language,
    built on first use, all writing to the same store."""

    def __init__(self, with_pending_approval: bool = True) -> None:
        self.store = seeded_store()
        self.tools = SalesTools(self.store)
        if with_pending_approval:
            seed_pending_approval(self.tools)
        self._tools_by_language: dict[str, SalesTools] = {"ta": self.tools}
        self._runners: dict[str, InMemoryRunner] = {}

    def tools_for(self, language: str) -> SalesTools:
        language = normalize_language(language)
        if language not in self._tools_by_language:
            self._tools_by_language[language] = SalesTools(self.store, language=language)
        return self._tools_by_language[language]

    def runner_for(self, language: str) -> InMemoryRunner:
        language = normalize_language(language)
        if language not in self._runners:
            agent = build_agent(self.tools_for(language), language=language)
            self._runners[language] = InMemoryRunner(agent=agent, app_name=APP_NAME)
        return self._runners[language]


state = AppState()
app = FastAPI(title="FinCount")


def reset_state(with_pending_approval: bool = True) -> None:
    """Used by the demo reset button, and by tests (which start without the seeded approval)."""
    global state
    state = AppState(with_pending_approval=with_pending_approval)


# ---- pages -------------------------------------------------------------------


@app.get("/")
def trader_page() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.get("/owner")
def owner_page() -> FileResponse:
    return FileResponse(STATIC / "owner.html")


@app.get("/api/health")
def health() -> dict:
    return {"ok": True}


# ---- json --------------------------------------------------------------------


@app.get("/api/entries")
def entries() -> list[dict]:
    return [_entry_view(entry) for entry in state.store.list_entries()]


@app.get("/api/actions")
def actions() -> list[dict]:
    return [line.model_dump(mode="json") for line in state.store.list_actions()]


@app.get("/api/approvals")
def pending_approvals() -> list[dict]:
    return [approval.model_dump(mode="json") for approval in state.store.list_pending_approvals()]


@app.get("/api/summary")
def summary() -> dict:
    return state.tools.generate_day_summary()


class ApprovalDecision(BaseModel):
    approved: bool


@app.post("/api/approvals/{approval_id}")
def resolve_approval(approval_id: str, decision: ApprovalDecision) -> dict:
    try:
        return state.tools.resolve_owner_approval(approval_id, decision.approved)
    except KeyError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


class BaseRate(BaseModel):
    base_rate: float | None


@app.post("/api/stock/{fish_name}/base-rate")
def set_base_rate(fish_name: str, body: BaseRate) -> dict:
    try:
        return state.tools.set_base_rate(fish_name, body.base_rate)
    except KeyError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@app.post("/api/reset")
def reset() -> dict:
    reset_state()
    return {"ok": True}


def _entry_view(entry) -> dict:
    view = entry.model_dump(mode="json")
    view["total_amount"] = entry.total_amount()
    view["missing_fields"] = entry.missing_fields()
    return view


# ---- live socket -------------------------------------------------------------


class SilenceConfirmer:
    """Cash sales confirm after a short silence following the read-back. Any new
    audio from the trader cancels the timer, so a correction always wins."""

    def __init__(self, tools: SalesTools, socket: WebSocket, enabled: bool = True) -> None:
        self._tools = tools
        self._socket = socket
        self._enabled = enabled
        self._task: asyncio.Task | None = None

    def arm(self, entry_id: str) -> None:
        self.disarm()
        entry = state.store.get_entry(entry_id)
        if not self._enabled or entry is None or needs_explicit_confirmation(entry):
            return
        self._task = asyncio.create_task(self._confirm_after_silence(entry_id))

    def disarm(self) -> None:
        if self._task is not None:
            self._task.cancel()
            self._task = None

    async def _confirm_after_silence(self, entry_id: str) -> None:
        await asyncio.sleep(SILENCE_CONFIRM_SECONDS)
        entry = state.store.get_entry(entry_id)
        if entry is None or entry.state != EntryState.READ_BACK:
            return
        result = self._tools.confirm_sale(entry_id, explicit=False)
        await self._socket.send_json({"type": "silence_confirmed", "result": result})
        await self._socket.send_json({"type": "entries", "entries": entries()})


@app.websocket("/ws/trader")
async def trader_socket(socket: WebSocket, lang: str = "ta", confirm: str = "quick") -> None:
    """Trader settings travel as query parameters: ?lang=ta|hi|en&confirm=quick|careful."""
    await socket.accept()
    language = normalize_language(lang)
    runner = state.runner_for(language)
    tools = state.tools_for(language)
    print(f"trader session: language={language} confirm={normalize_confirm_mode(confirm)}")
    session = await runner.session_service.create_session(app_name=APP_NAME, user_id="trader")
    queue = LiveRequestQueue()
    silence = SilenceConfirmer(tools, socket, enabled=normalize_confirm_mode(confirm) == "quick")
    events = runner.run_live(
        user_id="trader",
        session_id=session.id,
        live_request_queue=queue,
        run_config=build_run_config(language=language),
    )
    clock = TurnClock()
    client_task = asyncio.create_task(_pump_client(socket, queue, silence, clock))
    model_task = asyncio.create_task(_pump_model(socket, events, silence, tools, clock))
    done, pending = await asyncio.wait({client_task, model_task}, return_when=asyncio.FIRST_COMPLETED)
    for task in pending:
        task.cancel()
    silence.disarm()
    queue.close()
    for task in done:
        _log_task_error(task)


async def _pump_client(socket: WebSocket, queue: LiveRequestQueue, silence: SilenceConfirmer, clock: TurnClock) -> None:
    try:
        while True:
            message = await socket.receive()
            if message.get("type") == "websocket.disconnect":
                return
            if message.get("bytes"):
                silence.disarm()
                queue.send_realtime(types.Blob(data=message["bytes"], mime_type=INPUT_AUDIO_MIME_TYPE))
                continue
            if message.get("text"):
                _handle_text_message(json.loads(message["text"]), queue, clock)
    except WebSocketDisconnect:
        return


def _handle_text_message(payload: dict, queue: LiveRequestQueue, clock: TurnClock) -> None:
    """`end` is the button release, `text` a tapped or typed message. Both are the
    moment the trader finished, which is where reply latency starts counting."""
    kind = payload.get("type")
    if kind == "end":
        clock.speech_ended()
        queue.send_audio_stream_end()
    if kind == "text" and payload.get("text"):
        clock.speech_ended()
        queue.send_content(types.Content(role="user", parts=[types.Part(text=payload["text"])]))


async def _pump_model(socket: WebSocket, events, silence: SilenceConfirmer, tools: SalesTools, clock: TurnClock) -> None:
    observer = ReadBackObserver(tools)
    async for event in events:
        if event.error_code or event.error_message:
            print(f"live error: {event.error_code} {event.error_message}")
        for message in translate(event, clock):
            _log_message(message)
            await _send(socket, message)
        recorded = observer.observe(event)
        if recorded:
            await socket.send_json({"type": "read_back_recorded", "entry_id": recorded})
            silence.arm(recorded)
        if event.get_function_responses():
            await socket.send_json({"type": "entries", "entries": entries()})


def _log_message(message: dict | bytes) -> None:
    """One line per transcript or tool event, so a phone session can be read in Cloud Run logs."""
    if isinstance(message, bytes):
        return
    kind = message.get("type")
    if kind in ("heard", "said"):
        print(f"{kind}: {message['text']!r}")
    elif kind == "tool_call":
        print(f"tool_call: {message['name']} {message['args']}")
    elif kind == "turn_complete":
        print(f"turn_complete: latency_ms={message.get('latency_ms')}")


async def _send(socket: WebSocket, message: dict | bytes) -> None:
    if isinstance(message, bytes):
        await socket.send_bytes(message)
        return
    await socket.send_json(message)


def _log_task_error(task: asyncio.Task) -> None:
    if task.cancelled():
        return
    error = task.exception()
    if error is not None:
        print(f"live socket ended with {type(error).__name__}: {error}")
