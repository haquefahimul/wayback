#!/usr/bin/env python3
"""
RuSource.org Wayback Machine Auto-Submitter
============================================
Submits all 57 rusource.org pages to the Wayback Machine once daily (configurable).
Runs as a background daemon thread — designed to be imported by app.py.
"""

import threading
import time
import logging
import json
import os
from datetime import datetime, timezone

import requests

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
SUBMIT_INTERVAL_HOURS = int(os.environ.get("SUBMIT_INTERVAL_HOURS", 24))  # default: once/day; set to 4 for aggressive
SUBMIT_DELAY_SECONDS = 5          # pause between each URL to avoid rate-limit (5s is safe)
REQUEST_TIMEOUT = 20              # seconds per HTTP request
MAX_RETRIES = 3                   # retries per URL on failure (handles 429 rate-limits)
WAYBACK_SAVE_PREFIX = "https://web.archive.org/save/"
LOG_DIR = "/app/logs" if os.path.exists("/app") else os.path.join(os.path.dirname(__file__), "logs")
LOG_FILE = os.path.join(LOG_DIR, "wayback_submissions.json")

# ---------------------------------------------------------------------------
# All 55 rusource.org pages + 2 asset URLs
# ---------------------------------------------------------------------------
ALL_URLS = [
    # ── Main pages ──
    "https://rusource.org/",
    "https://rusource.org/browse",
    "https://rusource.org/categories",
    "https://rusource.org/roadmap",
    "https://rusource.org/about",
    "https://rusource.org/maruf",
    "https://rusource.org/credits",
    "https://rusource.org/faq",
    "https://rusource.org/glossary",
    "https://rusource.org/daily",
    "https://rusource.org/favorites",
    # ── CEFR level pages ──
    "https://rusource.org/levels/A1",
    "https://rusource.org/levels/A2",
    "https://rusource.org/levels/B1",
    "https://rusource.org/levels/B2",
    "https://rusource.org/levels/C1",
    "https://rusource.org/levels/C2",
    # ── Learning pages ──
    "https://rusource.org/learn/free",
    "https://rusource.org/learn/podcasts",
    "https://rusource.org/learn/apps",
    "https://rusource.org/learn/beginners",
    "https://rusource.org/learn/grammar",
    "https://rusource.org/learn/online",
    # ── Category pages ──
    "https://rusource.org/category/getting-started",
    "https://rusource.org/category/alphabet-and-phonetics",
    "https://rusource.org/category/pronunciation-and-speaking",
    "https://rusource.org/category/grammar",
    "https://rusource.org/category/courses-and-moocs",
    "https://rusource.org/category/reading-practice-and-books",
    "https://rusource.org/category/vocabulary-and-phrases",
    "https://rusource.org/category/flashcards-and-srs",
    "https://rusource.org/category/podcasts-and-audio",
    "https://rusource.org/category/youtube-and-video",
    "https://rusource.org/category/movies-and-tv",
    "https://rusource.org/category/music-and-songs",
    "https://rusource.org/category/radio-and-streaming",
    "https://rusource.org/category/apps-and-gamified-learning",
    "https://rusource.org/category/games-and-quizzes",
    "https://rusource.org/category/language-exchange-and-communities",
    "https://rusource.org/category/dictionaries-and-translation",
    "https://rusource.org/category/writing-and-grammar-tools",
    "https://rusource.org/category/keyboards-and-input",
    "https://rusource.org/category/handwriting-and-cursive",
    "https://rusource.org/category/proficiency-tests-and-certification",
    "https://rusource.org/category/browser-extensions-and-tools",
    "https://rusource.org/category/fonts-and-typography",
    "https://rusource.org/category/culture-and-history",
    "https://rusource.org/category/news-and-media",
    "https://rusource.org/category/linguistics-and-etymology",
    "https://rusource.org/category/github-repositories-and-nlp",
    "https://rusource.org/category/tts-and-speech-tools",
    "https://rusource.org/category/russian-for-kids",
    "https://rusource.org/category/specialized-russian",
    "https://rusource.org/category/blogs-and-learning-guides",
    "https://rusource.org/category/editors-picks-top-10-must-have-resources",
    # ── Asset files ──
    "https://rusource.org/sitemap.xml",
    "https://rusource.org/robots.txt",
]

# ---------------------------------------------------------------------------
# Logging setup
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("wayback_submitter")

# ---------------------------------------------------------------------------
# Core submission logic
# ---------------------------------------------------------------------------

def submit_one(url: str) -> dict:
    """Submit a single URL to the Wayback Machine. Returns a result dict."""
    save_url = WAYBACK_SAVE_PREFIX + url
    for attempt in range(1, MAX_RETRIES + 2):          # 1 … MAX_RETRIES+1
        try:
            resp = requests.get(save_url, timeout=REQUEST_TIMEOUT, allow_redirects=False)
            code = resp.status_code
            if code in (200, 302):
                return {"url": url, "status": "ok", "http_code": code, "attempts": attempt}
            # 429 = rate-limited → wait longer and retry
            if code == 429:
                wait = 30 * attempt       # 30s, 60s, 90s on retries
                logger.warning("Rate-limited on %s (attempt %d), waiting %ds", url, attempt, wait)
                time.sleep(wait)
                continue
            # Other non-fatal codes → retry
            logger.warning("Non-ideal HTTP %d for %s (attempt %d)", code, url, attempt)
            if attempt <= MAX_RETRIES:
                time.sleep(5)
                continue
            return {"url": url, "status": "fail", "http_code": code, "attempts": attempt}
        except requests.RequestException as exc:
            logger.warning("Request error for %s (attempt %d): %s", url, attempt, exc)
            if attempt <= MAX_RETRIES:
                time.sleep(5)
                continue
            return {"url": url, "status": "error", "error": str(exc), "attempts": attempt}
    return {"url": url, "status": "fail", "http_code": None, "attempts": MAX_RETRIES + 1}


def submit_all() -> dict:
    """Submit every URL. Returns a summary dict."""
    logger.info("===== Starting Wayback submission run (%d URLs) =====", len(ALL_URLS))
    results = []
    ok = fail = 0
    for i, url in enumerate(ALL_URLS, 1):
        logger.info("[%d/%d] Submitting: %s", i, len(ALL_URLS), url)
        result = submit_one(url)
        results.append(result)
        if result["status"] == "ok":
            ok += 1
            logger.info("  -> OK  (HTTP %s)", result.get("http_code"))
        else:
            fail += 1
            logger.info("  -> FAIL (%s)", result.get("error") or result.get("http_code"))
        # Throttle between requests
        if i < len(ALL_URLS):
            time.sleep(SUBMIT_DELAY_SECONDS)

    summary = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "total": len(ALL_URLS),
        "ok": ok,
        "fail": fail,
        "results": results,
    }
    _save_log(summary)
    logger.info("===== Run complete: %d ok / %d fail / %d total =====", ok, fail, len(ALL_URLS))
    return summary


def _save_log(summary: dict):
    """Append the run summary to the JSON log file."""
    os.makedirs(LOG_DIR, exist_ok=True)
    # Keep a rotating log: append new entry
    history = []
    if os.path.exists(LOG_FILE):
        try:
            with open(LOG_FILE, "r") as f:
                history = json.load(f)
        except (json.JSONDecodeError, OSError):
            history = []
    history.append(summary)
    # Keep only last 50 runs to avoid unbounded growth
    if len(history) > 50:
        history = history[-50:]
    with open(LOG_FILE, "w") as f:
        json.dump(history, f, indent=2)


# ---------------------------------------------------------------------------
# Auto-scheduler (runs in a daemon thread)
# ---------------------------------------------------------------------------

_scheduler_stop = threading.Event()


def start_scheduler(interval_hours: int = SUBMIT_INTERVAL_HOURS):
    """Start the background scheduler that submits every N hours."""

    def _loop():
        # Run once immediately on start
        try:
            submit_all()
        except Exception as exc:
            logger.error("Initial run crashed: %s", exc)

        # Then every interval_hours
        while not _scheduler_stop.is_set():
            # Wait in small increments so we can react to stop signal
            waited = 0
            target = interval_hours * 3600
            while waited < target and not _scheduler_stop.is_set():
                time.sleep(min(30, target - waited))
                waited += 30
            if _scheduler_stop.is_set():
                break
            try:
                submit_all()
            except Exception as exc:
                logger.error("Scheduled run crashed: %s", exc)

    t = threading.Thread(target=_loop, daemon=True, name="wayback-scheduler")
    t.start()
    logger.info("Scheduler started — runs every %d hours", interval_hours)


def stop_scheduler():
    """Signal the scheduler to stop."""
    _scheduler_stop.set()


# ---------------------------------------------------------------------------
# Manual entry point (run once when executed directly)
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    submit_all()
