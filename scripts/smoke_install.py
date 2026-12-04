"""Check an installed gateway's HTTP routes with a temporary SQLite database."""

from __future__ import annotations

import argparse
import os
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from sysconfig import get_path
from tempfile import TemporaryDirectory


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--expect-wheel",
        action="store_true",
        help="Require the app module to be imported from this venv's site-packages.",
    )
    args = parser.parse_args()

    with TemporaryDirectory(prefix="free-agents-smoke-") as tmp:
        db = str(Path(tmp) / "gateway.sqlite3")
        os.environ.update(
            AGENT_TOOLBOX_DISABLE_DOTENV="1",
            AGENT_PRESET="summarizer",
            PROVIDER="stub",
            DATABASE_URL="",
            SUPABASE_DATABASE_URL="",
            DB_PATH=db,
            SESSION_DB_PATH=db,
            AUTH_TOKEN="",
            CLERK_JWKS_URL="",
            CLERK_JWT_KEY="",
        )

        from fastapi.testclient import TestClient

        from app import main as gateway

        origin = Path(gateway.__file__).resolve()
        print(f"Gateway imported from {origin}", flush=True)
        if args.expect_wheel and not origin.is_relative_to(Path(get_path("purelib")).resolve()):
            raise RuntimeError(f"Expected a wheel install, imported {origin}")

        for package in ("fastapi", "starlette", "opentelemetry-api"):
            try:
                package_version = version(package)
            except PackageNotFoundError:
                package_version = "not installed"
            print(f"{package}=={package_version}")

        with TestClient(gateway.app, raise_server_exceptions=False) as client:
            def get(path: str) -> dict:
                response = client.get(path)
                if response.status_code != 200:
                    raise RuntimeError(f"GET {path}: HTTP {response.status_code}: {response.text[:500]}")
                print(f"GET {path}: HTTP {response.status_code}", flush=True)
                return response.json()

            if get("/health")["status"] != "ok":
                raise RuntimeError("Gateway did not report healthy")

            tools = get("/catalog/tools")
            tool_ids = {tool["tool_id"] for category in tools["categories"] for tool in category["tools"]}
            if "github_repo_read" not in tool_ids:
                raise RuntimeError("Tools catalog is missing github_repo_read")

            bundles = get("/catalog/bundles")
            if "repo_to_agent" not in {bundle["bundle_id"] for bundle in bundles["bundles"]}:
                raise RuntimeError("Bundles catalog is missing repo_to_agent")


if __name__ == "__main__":
    main()
