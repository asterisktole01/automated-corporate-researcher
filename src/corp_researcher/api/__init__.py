"""FastAPI application package."""

from corp_researcher.api.app import app, create_app
from corp_researcher.api.service import AnalysisService

__all__ = ["AnalysisService", "app", "create_app"]
