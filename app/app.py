# Simple Site Rip - a web front-end for gallery-dl.
# Simple Site Rip - public domain (The Unlicense), see LICENSE in the program folder.
#
# Runs gallery-dl tasks (saved URL lists + options) on demand or on a schedule,
# with live logs, per-gallery progress, run reports and a portable Windows layout.
"""Entry point: builds the web app from the ssr package and starts the background jobs.

start.py does `from app import app` and serves it. The code itself lives in app/ssr/ (one module per
area, see docs/HOW-IT-WORKS.md).
"""
from ssr.web import app  # noqa: F401  (the Flask app start.py serves)
from ssr import routes_tasks, routes_quick, routes_config, routes_logins  # noqa: F401  (register the pages)
from ssr.startup import _startup

_startup()
