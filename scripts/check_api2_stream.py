"""Send one fixed, non-personal Responses stream probe to the configured api2 Luna."""

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-file", type=Path, required=True)
    parser.add_argument("--live-api2", action="store_true", required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
    from app import ai_config, ai_provider

    try:
        ai_config.LOCAL_API = args.api_file.resolve(strict=True)
        registry = ai_config.local_registry()
    except (OSError, ValueError):
        parser.error("The local model file is unavailable or invalid.")
    provider = next((p for p in registry.providers if p.id == "local-api2"), None)
    model = next(
        (m for m in registry.models if m.provider_id == "local-api2" and m.model_id == "gpt-6-luna"), None
    )
    if (
        not model
        or not provider
        or not provider.enabled
        or provider.protocol != "openai_responses"
        or provider.credential_ref != "local:api2"
    ):
        parser.error("Expected the designated api2 Luna Responses profile.")
    profile = {**model.model_dump(), "provider": provider.model_dump()}
    row = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "provider": provider.id,
        "model": model.model_id,
        "protocol": provider.protocol,
    }
    try:
        result, info = ai_provider.generate(
            profile, {"system_prompt": "", "examples": []}, {}, probe="stream_close"
        )
    except ai_provider.ProviderError as error:
        print(json.dumps({**row, "status": "unconfirmed", "error_code": error.code}))
        return 1
    print(
        json.dumps(
            {
                **row,
                "status": "observed",
                **result,
                "latency_ms": info["latency_ms"],
                "reported_tokens": info["tokens"],
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
