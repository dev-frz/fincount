from google.adk.agents.run_config import StreamingMode

from fincount.agent.agent import build_agent, build_run_config
from fincount.agent.prompt import RUSH_MODE_INSTRUCTION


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


def test_run_config_language_is_optional():
    assert build_run_config().speech_config is None
    assert build_run_config("ta-IN").speech_config.language_code == "ta-IN"
