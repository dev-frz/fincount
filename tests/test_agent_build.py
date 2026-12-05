from google.adk.agents.run_config import StreamingMode

from fincount.agent.agent import build_agent, build_run_config, normalize_language
from fincount.agent.prompt import RUSH_MODE_INSTRUCTION, rush_mode_instruction


def test_agent_exposes_only_the_rush_tools(tools):
    agent = build_agent(tools, model="any-model")
    names = {getattr(tool, "__name__", getattr(tool, "name", "")) for tool in agent.tools}
    assert "propose_sale" in names
    assert "record_read_back" not in names
    assert agent.instruction == RUSH_MODE_INSTRUCTION


def test_run_config_is_bidirectional_audio():
    config = build_run_config()
    assert config.streaming_mode == StreamingMode.BIDI
    assert [modality.value for modality in config.response_modalities] == ["AUDIO"]
    assert config.input_audio_transcription is not None
    assert config.output_audio_transcription is not None


def test_run_config_pins_the_voice_to_tamil_by_default():
    assert build_run_config().speech_config.language_code == "ta-IN"
    assert build_run_config("hi-IN").speech_config.language_code == "hi-IN"
    assert build_run_config().speech_config.voice_config.prebuilt_voice_config.voice_name


def test_prompt_and_voice_follow_the_trader_language(tools):
    assert "Hindi" in rush_mode_instruction("hi") and "Tamil" not in rush_mode_instruction("hi").split("Fish names")[0]
    assert "propose_sale" in rush_mode_instruction("en")
    assert build_agent(tools, model="m", language="hi").instruction == rush_mode_instruction("hi")
    assert build_run_config(language="hi").speech_config.language_code == "hi-IN"
    assert build_run_config(language="en").speech_config.language_code == "en-IN"
    assert normalize_language("fr") == "ta" and normalize_language(None) == "ta"


def test_instructions_contain_no_template_placeholders():
    """ADK reads {name} in an instruction as a session-state variable and raises if it is
    missing, which kills the live session. Braces must never appear in the prompt."""
    import re
    for language in ("ta", "hi", "en"):
        assert not re.search(r"[{}]", rush_mode_instruction(language)), language
