"""Builds the ADK agent around `SalesTools` and the run configuration for the
Live API. Model and backend come from the environment:

    GOOGLE_GENAI_USE_VERTEXAI=TRUE
    GOOGLE_CLOUD_PROJECT=<project id>
    GOOGLE_CLOUD_LOCATION=us-central1
    FINCOUNT_LIVE_MODEL=gemini-live-2.5-flash-native-audio
"""

import os

from google.adk.agents import LlmAgent
from google.adk.agents.run_config import RunConfig, StreamingMode
from google.genai import types

from fincount.agent.prompt import RUSH_MODE_INSTRUCTION
from fincount.tools.sales_tools import SalesTools

DEFAULT_LIVE_MODEL = "gemini-live-2.5-flash-native-audio"
INPUT_AUDIO_MIME_TYPE = "audio/pcm;rate=16000"
INPUT_SAMPLE_RATE = 16000
OUTPUT_SAMPLE_RATE = 24000


def live_model_name() -> str:
    return os.environ.get("FINCOUNT_LIVE_MODEL", DEFAULT_LIVE_MODEL)


def build_agent(tools: SalesTools, model: str | None = None) -> LlmAgent:
    return LlmAgent(
        name="fincount_rush_mode",
        description="Records wholesale fish sales by voice during the morning rush.",
        model=model or live_model_name(),
        instruction=RUSH_MODE_INSTRUCTION,
        tools=tools.agent_tool_functions(),
    )


def build_run_config(output_language_code: str | None = None) -> RunConfig:
    speech_config = None
    if output_language_code:
        speech_config = types.SpeechConfig(language_code=output_language_code)
    return RunConfig(
        streaming_mode=StreamingMode.BIDI,
        response_modalities=[types.Modality.AUDIO],
        speech_config=speech_config,
    )
