"""sheet2sql: turn messy spreadsheets into a normalized, reconciled SQL database."""

from .analyze import Analysis, analyze
from .loader import migrate
from .normalize import Plan, build_plan

__all__ = ["Analysis", "Plan", "analyze", "build_plan", "migrate"]
__version__ = "0.1.0"
