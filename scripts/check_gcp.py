"""Prove the Google Cloud setup works before touching audio.

Checks, in order: environment variables, credentials, a one-line text call to
Gemini on Vertex AI, and which Live models the project can see. Each failure
prints what to fix. Run after `set -a; source .env; set +a`.
"""

import os
import sys

REQUIRED = ("GOOGLE_GENAI_USE_VERTEXAI", "GOOGLE_CLOUD_PROJECT", "GOOGLE_CLOUD_LOCATION")
TEXT_MODEL = "gemini-2.5-flash"


def check_environment() -> None:
    missing = [name for name in REQUIRED if not os.environ.get(name)]
    if missing:
        sys.exit(f"missing {missing}. Run: set -a; source .env; set +a")
    print(f"ok  env: project={os.environ['GOOGLE_CLOUD_PROJECT']} location={os.environ['GOOGLE_CLOUD_LOCATION']}")


def check_credentials() -> None:
    try:
        import google.auth

        credentials, project = google.auth.default()
    except Exception as error:  # noqa: BLE001 - we want the raw reason on screen
        sys.exit(f"no credentials: {error}\nRun: gcloud auth application-default login")
    print(f"ok  credentials: {type(credentials).__name__} (quota project {project})")


def check_text_call():
    from google.genai import Client

    client = Client()
    try:
        reply = client.models.generate_content(model=TEXT_MODEL, contents="Reply with the single word: ready")
    except Exception as error:  # noqa: BLE001
        sys.exit(
            f"text call failed: {error}\n"
            "Usually one of: Vertex AI API not enabled, billing not linked, or wrong region."
        )
    print(f"ok  text call to {TEXT_MODEL}: {reply.text.strip()!r}")
    return client


def list_live_models(client) -> None:
    wanted = os.environ.get("FINCOUNT_LIVE_MODEL", "")
    try:
        names = [model.name.split("/")[-1] for model in client.models.list()]
    except Exception as error:  # noqa: BLE001
        print(f"--  could not list models ({error}); check the model ID in the console instead")
        return
    live = sorted(name for name in names if "live" in name.lower() or "audio" in name.lower())
    print("ok  live or audio models visible to this project:")
    for name in live:
        marker = "<- FINCOUNT_LIVE_MODEL" if name == wanted else ""
        print(f"      {name} {marker}")
    if wanted and wanted not in names:
        print(f"!!  {wanted} is not in the list. Set FINCOUNT_LIVE_MODEL in .env to one of the above.")


if __name__ == "__main__":
    check_environment()
    check_credentials()
    list_live_models(check_text_call())
    print("done. Next: python scripts/stream_wav.py recordings/<file>.wav --then-say sari")
