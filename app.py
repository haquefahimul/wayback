#!/usr/bin/env python3
"""
RuSource.org Wayback Keeper
============================
1. Serves "Hello World" on port 7860 (keeps free-tier alive)
2. Starts the auto-scheduler (submits to Wayback once daily by default)
3. Runs a BACKUP APScheduler cron daily in case the thread dies
4. Exposes /trigger endpoint for manual runs
5. Exposes /status endpoint for health checks

Works on Render.com and Hugging Face Spaces.
"""

import os
import threading
import time
import logging
from datetime import datetime, timezone

from flask import Flask, jsonify
from apscheduler.schedulers.background import BackgroundScheduler

from wayback_submitter import submit_all, start_scheduler, stop_scheduler, ALL_URLS, LOG_FILE

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
PORT = int(os.environ.get("PORT", 7860))
CRON_INTERVAL_HOURS = int(os.environ.get("CRON_INTERVAL_HOURS", 24))  # default: once/day; set to 4 for aggressive

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("app")

# ---------------------------------------------------------------------------
# Flask app
# ---------------------------------------------------------------------------
app = Flask(__name__)

# Shared state for the latest run result
_latest_run = {"status": "waiting", "timestamp": None, "summary": None}
_run_lock = threading.Lock()

# Flag to ensure schedulers start exactly once (even with gunicorn)
_schedulers_started = False


def _ensure_schedulers_started():
    """Start the auto-scheduler and backup cron exactly once."""
    global _schedulers_started
    if _schedulers_started:
        return
    _schedulers_started = True

    logger.info("Starting auto-scheduler — runs every %d hours", CRON_INTERVAL_HOURS)
    start_scheduler(interval_hours=CRON_INTERVAL_HOURS)

    scheduler.start()
    logger.info("Backup APScheduler started")


def _do_run():
    """Run a submission and store the result."""
    with _run_lock:
        _latest_run["status"] = "running"
        _latest_run["timestamp"] = datetime.now(timezone.utc).isoformat()
    try:
        summary = submit_all()
        with _run_lock:
            _latest_run["status"] = "done"
            _latest_run["summary"] = {
                "ok": summary["ok"],
                "fail": summary["fail"],
                "total": summary["total"],
            }
    except Exception as exc:
        logger.error("Run failed: %s", exc)
        with _run_lock:
            _latest_run["status"] = "error"
            _latest_run["summary"] = {"error": str(exc)}


# ── Routes ──────────────────────────────────────────────────────────────────

@app.route("/")
def hello():
    """Root route — keeps the service alive on free tiers."""
    _ensure_schedulers_started()
    return "Hello World", 200


@app.route("/health")
def health():
    """Health check endpoint."""
    return jsonify({"status": "alive", "port": PORT}), 200


@app.route("/status")
def status():
    """Show the latest submission run status."""
    with _run_lock:
        return jsonify(_latest_run), 200


@app.route("/trigger", methods=["POST", "GET"])
def trigger():
    """Manually trigger a submission run right now."""
    _ensure_schedulers_started()
    # Prevent overlapping runs
    with _run_lock:
        if _latest_run["status"] == "running":
            return jsonify({"message": "A run is already in progress"}), 409

    t = threading.Thread(target=_do_run, daemon=True)
    t.start()
    return jsonify({"message": "Submission run triggered"}), 202


@app.route("/urls")
def urls():
    """List all URLs being archived."""
    return jsonify({"count": len(ALL_URLS), "urls": ALL_URLS}), 200


# ---------------------------------------------------------------------------
# Backup APScheduler cron — fires every CRON_INTERVAL_HOURS
# ---------------------------------------------------------------------------
scheduler = BackgroundScheduler(daemon=True)


def _cron_job():
    """Backup cron: only runs if the auto-scheduler thread seems stuck."""
    with _run_lock:
        current = _latest_run["status"]
    logger.info("[CRON] Backup tick — latest run status: %s", current)
    if current != "running":
        _do_run()
    else:
        logger.info("[CRON] Auto-scheduler seems active; skipping backup run.")


scheduler.add_job(
    _cron_job,
    "interval",
    hours=CRON_INTERVAL_HOURS,
    id="wayback-backup-cron",
    name="Backup Wayback submission every %d hours" % CRON_INTERVAL_HOURS,
    max_instances=1,
)

# ---------------------------------------------------------------------------
# Main — used when running `python app.py` directly
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    logger.info("Starting RuSource Wayback Keeper on port %d", PORT)
    logger.info("Auto-scheduler interval: every %d hours", CRON_INTERVAL_HOURS)
    logger.info("Monitoring %d URLs", len(ALL_URLS))

    # Start schedulers immediately
    _ensure_schedulers_started()

    # Start Flask dev server (blocks here)
    try:
        app.run(host="0.0.0.0", port=PORT, debug=False, threaded=True)
    except (KeyboardInterrupt, SystemExit):
        logger.info("Shutting down…")
        stop_scheduler()
        scheduler.shutdown(wait=False)
