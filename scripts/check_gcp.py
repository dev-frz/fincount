"""Prove the Google Cloud setup works before touching audio.

Checks, in order: environment variables, credentials, which Live models the
project can see, and finally opens a real Live session to FINCOUNT_LIVE_MODEL in GOOGLE_CLOUD_LOCATION and closes it.
That last check is the one that matters: it proves the model is served from the
configured region. Each failure prints what to fix.
Run after `set -a; source .env; set +a`.
"""

import asyncio
import os
import sys

REQUIRED = ("GOOGLE_GENAI_USE_VERTEXAI", "GOOGLE_CLOUD_PROJECT", "GOOGLE_CLOUD_LOCATION")


def check_environment() -> None:
    missing = [name for name in REQUIRED if not os.environ.get(name)]
    if missing:
        sys.exit(f"missing {missing}. Run: set -a; source .env; set +a")
    app_region = os.environ.get("CLOUD_RUN_REGION", "asia-south1")
    print(
        f"ok  env: project={os.environ['GOOGLE_CLOUD_PROJECT']} "
        f"model location={os.environ['GOOGLE_CLOUD_LOCATION']} app region={app_region}"
    )


def check_credentials() -> None:
    try:
        import google.auth

        credentials, project = google.auth.default()
    except Exception as error:  # noqa: BLE001 - we want the raw reason on screen
        sys.exit(f"no credentials: {error}\nRun: gcloud auth application-default login")
    print(f"ok  credentials: {type(credentials).__name__} (quota project {project})")


def make_client():
    from google.genai import Client

    return Client()


def list_live_models(client) -> None:
    wanted = os.environ.get("FINCOUNT_LIVE_MODEL", "")
    try:
        names = [model.name.split("/")[-1] for model in client.models.list()]
    except Exception as error:  # noqa: BLE001
        sys.exit(
            f"listing models failed: {error}\n"
            "Usually one of: Vertex AI API not enabled, billing not linked, or wrong region."
        )
    live = sorted(name for name in names if "live" in name.lower() or "audio" in name.lower())
    print("ok  live or audio models visible to this project:")
    for name in live:
        marker = "<- FINCOUNT_LIVE_MODEL" if name == wanted else ""
        print(f"      {name} {marker}")
    if wanted and wanted not in names:
        print(f"!!  {wanted} is not in the list. Set FINCOUNT_LIVE_MODEL in .env to one of the above.")


async def check_live_session(client) -> None:
    """Open a Live session to the configured model and close it straight away."""
    from google.genai import types

    model = os.environ.get("FINCOUNT_LIVE_MODEL", "")
    location = os.environ["GOOGLE_CLOUD_LOCATION"]
    config = types.LiveConnectConfig(response_modalities=[types.Modality.AUDIO])
    try:
        async with client.aio.live.connect(model=model, config=config):
            pass
    except Exception as error:  # noqa: BLE001
        sys.exit(
            f"live session to {model} in {location} failed: {error}\n"
            "The native-audio Live model is served from US and EU regions only. "
            "Keep GOOGLE_CLOUD_LOCATION=us-central1, or pick a model from the list above."
        )
    print(f"ok  live session: {model} is served from {location}")


if __name__ == "__main__":
    check_environment()
    check_credentials()
    client = make_client()
    list_live_models(client)
    asyncio.run(check_live_session(client))
    print("done. Next: scripts/deploy.sh")
