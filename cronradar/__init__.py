"""
CronRadar Python SDK

Dead-simple cron job monitoring with auto-registration support.
Two main functions: ping() for execution confirmation, sync_monitor() for registration.
"""

import os
import sys
import base64
import json
import traceback
import functools
from typing import Optional, Callable, Any
from contextlib import contextmanager
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError
from urllib.parse import quote
from uuid import uuid4

from .constants import (
    BASE_URL,
    DEFAULT_TIMEOUT_SECONDS,
    DEFAULT_GRACE_PERIOD_SECONDS,
    API_KEY_ENV_VAR,
    is_valid_monitor_key,
    utf16_length,
)


__version__ = "0.1.4"
_USER_AGENT = f"CronRadar-Python/{__version__} (+https://cronradar.com)"


def monitor(monitor_key: str, schedule: Optional[str] = None) -> None:
    """
    Monitor a job execution by recording it in CronRadar.
    Optionally provide schedule for self-healing (auto-registration on 404).

    Args:
        monitor_key: The monitor key identifying your job
        schedule: Optional cron schedule for auto-registration if monitor doesn't exist

    Returns:
        None

    Raises:
        Never throws - all errors are suppressed to protect job execution
    """
    try:
        if not is_valid_monitor_key(monitor_key):
            return

        api_key = os.environ.get(API_KEY_ENV_VAR, '')
        if not api_key:
            print(f"[CronRadar] Warning: CRONRADAR_API_KEY environment variable not set. Monitor '{monitor_key}' will not be tracked.", file=sys.stderr)
            return

        # Try to ping
        status_code = _send_ping_internal(monitor_key, api_key)

        # Self-healing: if monitor doesn't exist and schedule provided, create it
        if status_code == 404 and schedule:
            print(f"[CronRadar] Monitor '{monitor_key}' not found. Auto-registering with schedule '{schedule}'...", file=sys.stderr)

            source = _detect_source()
            sync_monitor(monitor_key, schedule, source=source)

            # Retry ping
            _send_ping_internal(monitor_key, api_key)
    except Exception as e:
        # Never throw - protect user's job execution
        # Optionally log for debugging
        print(f"[CronRadar] Error during monitor: {e}", file=sys.stderr)


def start_job(
    monitor_key: str, schedule: Optional[str] = None, *,
    run_id: Optional[str] = None, attempt: Optional[int] = None
) -> None:
    """
    Signal that a job has started executing.
    Used for lifecycle tracking to detect hung jobs and measure execution duration.

    Args:
        monitor_key: The monitor key identifying your job
        schedule: Optional cron schedule for auto-registration if monitor doesn't exist
        run_id: Opaque execution ID shared with the completion or failure report
        attempt: Zero-based retry attempt for that run

    Returns:
        None

    Raises:
        Never throws - all errors are suppressed to protect job execution
    """
    try:
        if not is_valid_monitor_key(monitor_key):
            return

        api_key = os.environ.get(API_KEY_ENV_VAR, '')
        if not api_key:
            return

        _send_lifecycle_ping(monitor_key, 'start', api_key, schedule, run_id=run_id, attempt=attempt)
    except Exception as e:
        print(f"[CronRadar] Error during start_job: {e}", file=sys.stderr)


def complete_job(
    monitor_key: str, *, run_id: Optional[str] = None, attempt: Optional[int] = None
) -> None:
    """
    Signal that a job has completed successfully.
    Used for lifecycle tracking to record completion time and calculate duration.

    Args:
        monitor_key: The monitor key identifying your job
        run_id: Same execution ID as the start report
        attempt: Same zero-based attempt as the start report

    Returns:
        None

    Raises:
        Never throws - all errors are suppressed to protect job execution
    """
    try:
        if not is_valid_monitor_key(monitor_key):
            return

        api_key = os.environ.get(API_KEY_ENV_VAR, '')
        if not api_key:
            return

        _send_lifecycle_ping(monitor_key, 'complete', api_key, run_id=run_id, attempt=attempt)
    except Exception as e:
        print(f"[CronRadar] Error during complete_job: {e}", file=sys.stderr)


def fail_job(
    monitor_key: str, message: Optional[str] = None, *,
    run_id: Optional[str] = None, attempt: Optional[int] = None
) -> None:
    """
    Signal that a job has failed.
    Triggers immediate alerts without waiting for grace period.

    Args:
        monitor_key: The monitor key identifying your job
        message: Optional failure message for debugging
        run_id: Same execution ID as the start report
        attempt: Same zero-based attempt as the start report

    Returns:
        None

    Raises:
        Never throws - all errors are suppressed to protect job execution
    """
    try:
        if not is_valid_monitor_key(monitor_key):
            return

        api_key = os.environ.get(API_KEY_ENV_VAR, '')
        if not api_key:
            return

        _send_lifecycle_ping(monitor_key, 'fail', api_key, message=message, run_id=run_id, attempt=attempt)
    except Exception as e:
        print(f"[CronRadar] Error during fail_job: {e}", file=sys.stderr)


@contextmanager
def job(monitor_key: str, schedule: Optional[str] = None):
    """
    Context manager for monitoring code blocks with lifecycle tracking.
    A fresh run ID links each block's start to its completion or failure.

    Example:
        with cronradar.job('backup-job', schedule='0 2 * * *'):
            run_backup()

    Args:
        monitor_key: The monitor key identifying your job
        schedule: Optional cron schedule for auto-registration

    Yields:
        None
    """
    try:
        run_id = uuid4().hex
    except Exception:
        run_id = None
    start_job(monitor_key, schedule, run_id=run_id)
    try:
        yield
    except Exception as e:
        try:
            message = str(e)
        except Exception:
            message = 'Job failed'
        fail_job(monitor_key, message, run_id=run_id)
        raise
    else:
        complete_job(monitor_key, run_id=run_id)


def sync_monitor(
    monitor_key: str,
    schedule: str,
    source: Optional[str] = None,
    name: Optional[str] = None,
    day_matching: Optional[str] = None
) -> None:
    """
    Register a monitor with CronRadar, setting up expectations for when it should run.
    Used by extensions to sync discovered jobs.

    Args:
        monitor_key: The unique identifier for this monitor
        schedule: Cron expression defining when the job runs
        source: Source framework (e.g., "celery", "airflow"). Auto-detected if None.
        name: Human-readable name. Generated from key if None.
        day_matching: "either" or "both": how a schedule restricting both day-of-month and
            day-of-week is evaluated. Defaults to "both" when the source is APScheduler, else omitted.

    Returns:
        None

    Raises:
        Never throws - all errors are suppressed to protect job execution
    """
    try:
        if not is_valid_monitor_key(monitor_key):
            return

        api_key = os.environ.get(API_KEY_ENV_VAR, '')
        if not api_key:
            print(f"[CronRadar] Warning: CRONRADAR_API_KEY environment variable not set. Monitor '{monitor_key}' will not be synced.", file=sys.stderr)
            return

        source = source or _detect_source()
        name = name or _generate_readable_name(monitor_key)

        monitor_entry = {
            'key': monitor_key,
            'name': name,
            'schedule': schedule,
            'gracePeriod': DEFAULT_GRACE_PERIOD_SECONDS
        }
        resolved_day_matching = _resolve_day_matching(day_matching, source)
        if resolved_day_matching:
            monitor_entry['dayMatching'] = resolved_day_matching

        sync_request = {
            'source': source,
            'monitors': [monitor_entry]
        }

        url = f"{BASE_URL}/api/v1/sync"

        # Prepare request
        data = json.dumps(sync_request).encode('utf-8')
        auth_string = f"{api_key}:".encode('utf-8')
        auth_header = base64.b64encode(auth_string).decode('ascii')

        request = Request(url, data=data, method='POST', headers={'User-Agent': _USER_AGENT})
        request.add_header('Content-Type', 'application/json')
        request.add_header('Authorization', f'Basic {auth_header}')

        # Send request with timeout
        response = urlopen(request, timeout=DEFAULT_TIMEOUT_SECONDS)

        if 200 <= response.status < 300:
            print(f"[CronRadar] Monitor '{monitor_key}' synced successfully.", file=sys.stderr)
        else:
            print(f"[CronRadar] Failed to sync monitor '{monitor_key}': HTTP {response.status}", file=sys.stderr)

    except Exception as e:
        print(f"[CronRadar] Error syncing monitor '{monitor_key}': {e}", file=sys.stderr)
        # Never throw - protect user's job execution


def sync_monitors(
    monitors,
    source: Optional[str] = None,
    version: Optional[str] = None,
) -> None:
    """
    Reconcile the complete set of monitors for a source in a single request.
    Extensions call this on startup and periodically to declare every discovered
    job (the authoritative set), so dead-man coverage exists before a job ever runs.

    Args:
        monitors: Iterable of dicts, each with 'key' and 'schedule' (required) and
                  optional 'name', 'grace_period' and 'day_matching' ("either" or "both";
                  "both" by default when the source is APScheduler, else omitted).
        source: Source framework (e.g., "celery"). Auto-detected if None.
        version: Extension version reported to the server. Defaults to this SDK version.

    Raises:
        Never throws - all errors are suppressed to protect the application.
    """
    try:
        source = source or _detect_source()
        payload_monitors = []
        for m in (monitors or []):
            key = m.get('key')
            schedule = m.get('schedule')
            if not key or not schedule or not is_valid_monitor_key(key):
                continue
            payload_monitor = {
                'key': key,
                'name': m.get('name') or _generate_readable_name(key),
                'schedule': schedule,
                'gracePeriod': m.get('grace_period', m.get('gracePeriod', DEFAULT_GRACE_PERIOD_SECONDS)),
            }
            day_matching = _resolve_day_matching(m.get('day_matching', m.get('dayMatching')), source)
            if day_matching:
                payload_monitor['dayMatching'] = day_matching
            payload_monitors.append(payload_monitor)

        api_key = os.environ.get(API_KEY_ENV_VAR, '')
        if not api_key:
            print(f"[CronRadar] Warning: CRONRADAR_API_KEY environment variable not set. {len(payload_monitors)} monitor(s) will not be synced.", file=sys.stderr)
            return

        sync_request = {
            'source': source,
            'version': version or __version__,
            'mode': 'reconcile',
            'monitors': payload_monitors,
        }

        url = f"{BASE_URL}/api/v1/sync"
        data = json.dumps(sync_request).encode('utf-8')
        auth_string = f"{api_key}:".encode('utf-8')
        auth_header = base64.b64encode(auth_string).decode('ascii')

        request = Request(url, data=data, method='POST', headers={'User-Agent': _USER_AGENT})
        request.add_header('Content-Type', 'application/json')
        request.add_header('Authorization', f'Basic {auth_header}')

        response = urlopen(request, timeout=DEFAULT_TIMEOUT_SECONDS)

        if 200 <= response.status < 300:
            print(f"[CronRadar] Reconciled {len(payload_monitors)} monitor(s) for source '{source}'.", file=sys.stderr)
        else:
            print(f"[CronRadar] Failed to reconcile monitors for source '{source}': HTTP {response.status}", file=sys.stderr)

    except Exception as e:
        print(f"[CronRadar] Error reconciling monitors: {e}", file=sys.stderr)
        # Never throw - protect user's application


def _send_ping_internal(monitor_key: str, api_key: str) -> Optional[int]:
    """Send ping internally and return status code."""
    try:
        # URL-based auth: /api/v1/ping/{monitor_key}/{api_key}
        url = f"{BASE_URL}/api/v1/ping/{quote(monitor_key, safe='')}/{quote(api_key, safe='')}"

        request = Request(url, method='GET', headers={'User-Agent': _USER_AGENT})

        # Send request with timeout
        response = urlopen(request, timeout=DEFAULT_TIMEOUT_SECONDS)
        return response.status

    except HTTPError as e:
        return e.code
    except Exception:
        return None


def _send_lifecycle_ping(
    monitor_key: str,
    endpoint: str,
    api_key: str,
    schedule: Optional[str] = None,
    message: Optional[str] = None,
    run_id: Optional[str] = None,
    attempt: Optional[int] = None
) -> None:
    """Send lifecycle ping (start/complete/fail) internally."""
    try:
        # URL-based auth: /api/v1/ping/{monitor_key}/{api_key}/{endpoint}
        url = f"{BASE_URL}/api/v1/ping/{quote(monitor_key, safe='')}/{quote(api_key, safe='')}/{endpoint}"

        # Add query parameters
        params = []
        if schedule:
            params.append(f"schedule={quote(schedule)}")
            day_matching = _resolve_day_matching(None, _detect_source())
            if day_matching:
                params.append(f"dayMatching={day_matching}")
        if message:
            params.append(f"message={quote(message)}")
        identifier = run_id.strip() if isinstance(run_id, str) else ''
        if identifier and utf16_length(identifier) <= 128:
            try:
                encoded = quote(identifier, safe='')
            except UnicodeEncodeError:
                encoded = None
        else:
            encoded = None
        if encoded:
            params.append(f"run_id={encoded}")
            if type(attempt) is int and 0 <= attempt <= 2147483647:
                params.append(f"attempt={attempt}")

        if params:
            url += "?" + "&".join(params)

        request = Request(url, method='POST', headers={'User-Agent': _USER_AGENT})

        # Send request with timeout
        urlopen(request, timeout=DEFAULT_TIMEOUT_SECONDS)

    except Exception:
        # Silently fail to protect job execution
        pass


def _resolve_day_matching(day_matching: Optional[str], source: Optional[str]) -> Optional[str]:
    """
    The day-matching rule to send, or None to let the server derive it from the source.
    APScheduler's CronTrigger requires both day fields to match, so it sends "both".
    """
    if day_matching in ('either', 'both'):
        return day_matching
    if source == 'apscheduler':
        return 'both'
    return None


def _detect_source() -> str:
    """
    Detect the calling source/framework based on stack trace and imported modules.

    Returns:
        Source identifier string
    """
    try:
        # Check for Celery
        if 'celery' in sys.modules:
            return 'celery'

        # Check for Airflow
        if 'airflow' in sys.modules:
            return 'airflow'

        # Check for APScheduler
        if 'apscheduler' in sys.modules:
            return 'apscheduler'

        # Check stack trace
        stack = traceback.extract_stack()
        for frame in stack:
            filename = frame.filename.lower()
            if 'celery' in filename:
                return 'celery-direct'
            if 'airflow' in filename:
                return 'airflow-direct'
            if 'django' in filename:
                return 'django-direct'
            if 'flask' in filename:
                return 'flask-direct'

    except Exception:
        pass

    return 'manual'


def _generate_readable_name(monitor_key: str) -> str:
    """
    Generate a human-readable name from a monitor key.
    Converts kebab-case or snake_case to Title Case.

    Args:
        monitor_key: The monitor key

    Returns:
        Human-readable name
    """
    if not monitor_key:
        return monitor_key

    # Handle kebab-case: "check-overdue-pings" -> "Check Overdue Pings"
    if '-' in monitor_key:
        return ' '.join(word.capitalize() for word in monitor_key.split('-'))

    # Handle snake_case: "check_overdue_pings" -> "Check Overdue Pings"
    if '_' in monitor_key:
        return ' '.join(word.capitalize() for word in monitor_key.split('_'))

    # Handle PascalCase: "CheckOverduePings" -> "Check Overdue Pings"
    if monitor_key and monitor_key[0].isupper():
        import re
        # Insert space before capital letters
        result = re.sub(r'(?<!^)([A-Z])', r' \1', monitor_key)
        return result

    # Default: just capitalize first letter
    return monitor_key.capitalize()


# Export public API
__all__ = [
    'monitor',  # Simple monitoring function
    'start_job',
    'complete_job',
    'fail_job',
    'job',  # Context manager for automatic lifecycle
    'sync_monitor',
    'sync_monitors',
    '__version__'
]
