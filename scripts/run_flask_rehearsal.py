"""Run the pinned Flask demo locally: python -m scripts.run_flask_rehearsal."""

import argparse
import json
import logging
import os
from pathlib import Path
import subprocess
import tempfile
import time

from dotenv import dotenv_values
from jsonschema import Draft7Validator

FLASK_SHA = "2c1b30d0503cfb064f1cb252e6614a06915a362a"
TASK = (
    "Explain how to expose GET /ping returning pong from a Flask create_app factory "
    "in demo.py. Give the Flask CLI command to list the route, and cite the pinned "
    "pallets/flask source for the app and CLI entry points."
)
REPO_ROOT = Path(__file__).resolve().parents[1]


def task_input(schema, override):
    validator = Draft7Validator(schema)
    if override is not None:
        validator.validate(override)
        return override

    properties = schema.get("properties", {})
    for name in ("question", "query", "task", "text", "prompt", "request", *properties):
        if properties and name not in properties:
            continue
        candidate = {name: TASK}
        if validator.is_valid(candidate):
            return candidate
    raise ValueError("The generated input schema needs an explicit --input-json payload.")


def require_success(response):
    if response.status_code != 200:
        error = response.json().get("error", {})
        raise RuntimeError(
            f"{response.request.url.path} returned HTTP {response.status_code}: "
            f"{error.get('code', '')} {error.get('message', '')}"
        )
    return response.json()


def rehearse(directory, override):
    from fastapi.testclient import TestClient

    from app.main import app
    from app.repo_to_agent.models import RepoToAgentResult
    from app.repo_to_agent.persistence import prepare_repo_to_agent_persistence_payload
    from app.repo_to_agent.validation import validate_repo_to_agent_result

    report = {
        "free_agents_sha": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, text=True
        ).strip(),
        "flask_sha": FLASK_SHA,
        "generation_model": os.environ["REPO_TO_AGENT_OPENAI_MODEL"],
        "invocation_model": "gpt-4o-mini",
        "task": TASK,
    }
    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            started = time.monotonic()
            run = require_success(client.post("/repo-to-agent/", json={
                "owner": "pallets", "repo": "flask", "ref": FLASK_SHA, "execution_backend": "openai",
            }))
            while True:
                response = client.get(f"/runs/{run['run_id']}/result")
                if response.status_code != 202:
                    break
                if time.monotonic() - started > 960:
                    raise RuntimeError("Repo-to-agent did not finish within 16 minutes.")
                time.sleep(2)
            result = RepoToAgentResult.model_validate(require_success(response)["output"])
            report["generation_seconds"] = round(time.monotonic() - started, 2)
            report["generation"] = result.model_dump()

            validation = validate_repo_to_agent_result(result, owner="pallets", repo="flask")
            report["spec_validation"] = validation.status
            if validation.status == "fail":
                raise RuntimeError("The generated spec failed validation. See the generation evidence.")

            payload = prepare_repo_to_agent_persistence_payload(result)
            spec = payload["normalized_draft_agent_spec"]
            registration = require_success(client.post("/agents/register", json={"spec": spec}))
            started = time.monotonic()
            report["invocation_input"] = task_input(spec["input_schema"], override)
            report["invocation"] = require_success(client.post(
                f"/agents/{registration['agent_id']}/invoke",
                params={"version": registration["version"]},
                json={"input": report["invocation_input"]},
            ))
            report["invocation_seconds"] = round(time.monotonic() - started, 2)
            report["verdict"] = "manual_source_and_task_review_required"
            return 0
    except Exception as exc:
        report["verdict"] = "blocked"
        report["error"] = f"{type(exc).__name__}: {exc}"
        return 1
    finally:
        output = json.dumps(report, indent=2)
        for name in ("OPENAI_API_KEY", "GITHUB_TOKEN"):
            secret = os.environ.get(name)
            if secret:
                output = output.replace(secret, "[REDACTED]")
        (directory / "rehearsal.json").write_text(output + "\n", encoding="utf-8")
        print(f"{report['verdict']}: {directory / 'rehearsal.json'}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-json", type=json.loads, help="Override the generated agent's task input.")
    args = parser.parse_args()

    local = dotenv_values(REPO_ROOT / ".env", interpolate=False)
    key = (os.getenv("OPENAI_API_TEST_KEY") or local.get("OPENAI_API_TEST_KEY") or "").strip()
    if not key or key == "sk-proj-":
        parser.exit(2, "Set OPENAI_API_TEST_KEY in the local .env or runner secret environment.\n")

    directory = Path(tempfile.mkdtemp(prefix="free-agents-flask-"))
    github_token = os.getenv("FREE_AGENTS_TEST_GITHUB_TOKEN") or local.get("FREE_AGENTS_TEST_GITHUB_TOKEN") or ""
    for name in (
        "DATABASE_URL", "SUPABASE_DATABASE_URL", "AUTH_TOKEN", "CLERK_JWT_KEY", "CLERK_JWKS_URL",
        "OPENAI_BASE_URL", "OPENAI_CUSTOM_HEADERS", "FREE_AGENTS_LOG_PATH",
    ):
        os.environ.pop(name, None)
    db = str(directory / "rehearsal.sqlite3")
    os.environ.update(
        AGENT_TOOLBOX_DISABLE_DOTENV="1",
        DB_PATH=db,
        SESSION_DB_PATH=db,
        GITHUB_TOKEN=github_token,
        OPENAI_API_KEY=key,
        OPENAI_AGENTS_DISABLE_TRACING="1",
        PROVIDER="openai",
        REPO_TO_AGENT_OPENAI_MODEL="gpt-4.1",
    )
    logging.disable(logging.CRITICAL)
    return rehearse(directory, args.input_json)


if __name__ == "__main__":
    raise SystemExit(main())
