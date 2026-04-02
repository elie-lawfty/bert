"""
scheduler.py — Background cron jobs for Virtual TPM.

Runs morning and evening brief generation on a daily schedule using the
`schedule` library. Launched in a daemon thread by main.py on startup.

Schedule times are read from environment variables:
  MORNING_BRIEF_HOUR    (default 8)
  MORNING_BRIEF_MINUTE  (default 30)
  EVENING_BRIEF_HOUR    (default 17)
  EVENING_BRIEF_MINUTE  (default 30)
"""

import logging
import os
import threading
import time

import schedule

import orchestrator

logger = logging.getLogger(__name__)


def run_scheduler() -> None:
    """
    Register scheduled jobs and run the schedule loop forever.

    Called in a background daemon thread — runs until the process exits.
    The loop checks for pending jobs every 30 seconds.
    """
    morning_hour = int(os.getenv("MORNING_BRIEF_HOUR", "8"))
    morning_minute = int(os.getenv("MORNING_BRIEF_MINUTE", "30"))
    evening_hour = int(os.getenv("EVENING_BRIEF_HOUR", "17"))
    evening_minute = int(os.getenv("EVENING_BRIEF_MINUTE", "30"))

    morning_time = f"{morning_hour:02d}:{morning_minute:02d}"
    evening_time = f"{evening_hour:02d}:{evening_minute:02d}"

    schedule.every().day.at(morning_time).do(_run_morning_brief)
    schedule.every().day.at(evening_time).do(_run_evening_brief)

    logger.info("Scheduler started — morning brief at %s, evening brief at %s",
                morning_time, evening_time)

    while True:
        schedule.run_pending()
        time.sleep(30)


def _run_morning_brief() -> None:
    """Wrapper that calls orchestrator.generate_morning_brief() and logs errors."""
    try:
        orchestrator.generate_morning_brief()
        logger.info("Scheduled morning brief generated successfully.")
    except Exception as exc:
        logger.error("Scheduled morning brief failed: %s", exc)


def _run_evening_brief() -> None:
    """Wrapper that calls orchestrator.generate_evening_brief() and logs errors."""
    try:
        orchestrator.generate_evening_brief()
        logger.info("Scheduled evening brief generated successfully.")
    except Exception as exc:
        logger.error("Scheduled evening brief failed: %s", exc)


def start_scheduler() -> None:
    """
    Start the scheduler in a background daemon thread.

    The thread is daemon=True so it exits automatically when the main process
    exits — no cleanup needed.
    """
    thread = threading.Thread(target=run_scheduler, daemon=True, name="vtpm-scheduler")
    thread.start()
    logger.info("Scheduler thread started.")
