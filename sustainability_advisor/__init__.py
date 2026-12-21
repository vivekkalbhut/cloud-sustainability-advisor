"""GreenShift Cloud Sustainability Advisor — ADK-Python Multi-Agent Package.

Evaluates on-premises data center carbon & energy footprints against Google Cloud
(GCP) regions and generates boardroom-ready executive sustainability reports.
"""

__version__ = "0.1.0"

try:
    from sustainability_advisor import agent as agent
except ImportError:  # pragma: no cover - allows offline submodule imports without google-adk
    agent = None  # type: ignore[assignment]

__all__ = ["__version__", "agent"]
