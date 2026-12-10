"""Holds the running dash unit so the web app can reach it. None when not running."""
from typing import Optional

dashboard: Optional["object"] = None  # a dashboard.Dashboard once dash.py has started
