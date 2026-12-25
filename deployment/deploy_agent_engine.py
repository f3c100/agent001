"""Vertex AI Agent Engine deployment helper (parameterized via environment variables)."""

from __future__ import annotations

import os
import sys


def main() -> None:
    project = os.getenv("GOOGLE_CLOUD_PROJECT")
    location = os.getenv("GOOGLE_CLOUD_LOCATION", "us-central1")
    staging_bucket = os.getenv("AGENT_ENGINE_STAGING_BUCKET")

    if not project or not staging_bucket:
        print(
            "Missing required environment variables: GOOGLE_CLOUD_PROJECT and "
            "AGENT_ENGINE_STAGING_BUCKET (e.g., gs://your-staging-bucket).",
            file=sys.stderr,
        )
        sys.exit(1)

    try:
        import vertexai
        from vertexai.preview import reasoning_engines
    except ImportError as exc:
        print(
            "Install optional Vertex AI deployment dependencies first: "
            "pip install 'google-cloud-aiplatform[adk,agent_engines]'",
            file=sys.stderr,
        )
        raise SystemExit(1) from exc

    from travel_concierge.agent import app

    vertexai.init(project=project, location=location, staging_bucket=staging_bucket)
    adk_app = reasoning_engines.AdkApp(app=app, enable_tracing=True)

    remote_agent = reasoning_engines.ReasoningEngine.create(
        adk_app,
        display_name="smart-travel-budget-concierge",
        description="Synthetic multi-agent Smart Travel & Budget Concierge built with Google ADK.",
        requirements=[
            "google-adk>=2.17.0,<3.0.0",
            "pydantic>=2.10.0,<3.0.0",
            "opentelemetry-sdk>=1.39.0,<2.0.0",
            "mcp>=2.0.0,<3.0.0",
        ],
    )
    print(f"Deployed Agent Engine resource: {remote_agent.resource_name}")


if __name__ == "__main__":
    main()
