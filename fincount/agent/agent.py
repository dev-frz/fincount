"""Builds the ADK agent around `SalesTools` and the run configuration for the
Live API, per trader language. Model and backend come from the environment:

    GOOGLE_GENAI_USE_VERTEXAI=TRUE
    GOOGLE_CLOUD_PROJECT=<project id>
    GOOGLE_CLOUD_LOCATION=us-central1
    FINCOUNT_LIVE_MODEL=gemini-3.8-live
"""

import os

from google.adk.agents import LlmAgent
from google.adk.agents.run_config import RunConfig, StreamingMode
from google.genai import types

from fincount.agent.prompt import rush_mode_instruction
from fincount.tools.sales_tools import SalesTools

DEFAULT_LIVE_MODEL = "gemini-3.8-live"
DEFAULT_LANGUAGE = "ta"
LANGUAGE_CODES = {"ta": "ta-IN", "hi": "hi-IN", "en": "en-IN"}  # pins the voice; without it the voice guesses
DEFAULT_VOICE = "Aoede"
INPUT_AUDIO_MIME_TYPE = "audio/pcm;rate=16000"
INPUT_SAMPLE_RATE = 16000
OUTPUT_SAMPLE_RATE = 24000


def live_model_name() -> str:
    return os.environ.get("FINCOUNT_LIVE_MODEL", DEFAULT_LIVE_MODEL)


def normalize_language(language: str | None) -> str:
    return language if language in LANGUAGE_CODES else DEFAULT_LANGUAGE


def build_agent(tools: SalesTools, model: str | None = None, language: str = DEFAULT_LANGUAGE) -> LlmAgent:
    language = normalize_language(language)
    return LlmAgent(
        name=f"fincount_rush_mode_{language}",
        description="Records wholesale fish sales by voice during the morning rush.",
        model=model or live_model_name(),
        instruction=rush_mode_instruction(language),
        tools=tools.agent_tool_functions(),
    )


def build_run_config(language_code: str | None = None, language: str = DEFAULT_LANGUAGE) -> RunConfig:
    code = language_code or os.environ.get("FINCOUNT_OUTPUT_LANGUAGE_" + language.upper()) or LANGUAGE_CODES[normalize_language(language)]
    speech_config = types.SpeechConfig(
        language_code=code,
        voice_config=types.VoiceConfig(
            prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=os.environ.get("FINCOUNT_VOICE", DEFAULT_VOICE))
        ),
    )
    return RunConfig(
        streaming_mode=StreamingMode.BIDI,
        response_modalities=[types.Modality.AUDIO],
        speech_config=speech_config,
    )
