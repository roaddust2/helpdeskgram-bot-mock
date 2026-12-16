"""Flask mock of the Jira Server REST API for helpdeskgram-bot demos.

The service imitates the small subset of Jira that the bot uses: session cookie
authentication, issue creation, attachment upload and issue comments. Every
created issue is walked through the statuses the bot understands
("Selected for Development" -> "In Progress" -> "Done"), the final comment is
added before the last transition and every transition is delivered to the bot
as a Jira-like webhook.
"""

import itertools
import json
import logging
import os
import random
import threading
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone

from dotenv import load_dotenv
from flask import Flask, jsonify, request


load_dotenv()

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger("jira-mock")


def _env_float(name: str, default: float) -> float:
    """Read a numeric setting from the environment with a fallback"""

    try:
        return float(os.getenv(name, default))
    except ValueError:
        logger.warning(f"Invalid {name} value, using {default}")
        return default


ISSUE_PREFIX = os.getenv("ISSUE_PREFIX", "DEMO")
BOT_BASE_URL = os.getenv("BOT_BASE_URL", "").rstrip("/")
ATTACHMENTS_TIMEOUT = _env_float("ATTACHMENTS_TIMEOUT", 10.0)
FIRST_STEP_DELAY = _env_float("FIRST_STEP_DELAY", 3.0)
STEP_DELAY = _env_float("STEP_DELAY", 4.0)
RETENTION_SECONDS = _env_float("RETENTION_SECONDS", 600.0)
STRICT_AUTH = os.getenv("STRICT_AUTH", "false").lower() in ("true", "1", "yes")
COMMENT_BODY = os.getenv(
    "COMMENT_BODY",
    "Diagnostics complete: the reported problem has been fixed. Closing the request."
)

# Statuses the bot reacts to (settings.JiraStatuses in helpdeskgram-bot),
# the issue gets a comment right before it moves to "Done"
STEPS = (
    ("Selected for Development", False),
    ("In Progress", False),
    ("Done", True),
)

ISSUES = {}
SESSIONS = {}
LOCK = threading.Lock()
COUNTER = itertools.count(random.randint(1000, 9999))
ISSUE_IDS = itertools.count(random.randint(1000, 9999))
ATTACHMENT_IDS = itertools.count(random.randint(1000, 9999))
COMMENT_IDS = itertools.count(random.randint(1000, 9999))
CHANGELOG_IDS = itertools.count(1)

app = Flask(__name__)


def now_iso() -> str:
    """Current UTC time in a fixed-width format (bot compares comments as strings)"""

    now = datetime.now(timezone.utc)
    return f"{now.strftime('%Y-%m-%dT%H:%M:%S')}.{now.microsecond // 1000:03d}+0000"


# Auth helpers


def _auth_error():
    """Return a 401 response when strict auth is enabled and the cookie is unknown"""

    if not STRICT_AUTH:
        return None

    value = request.cookies.get("JSESSIONID")
    with LOCK:
        known = value in SESSIONS
    if known:
        return None
    return jsonify({"errorMessages": ["Session cookie is missing or unknown"]}), 401


def _not_found(issue_key: str):
    return jsonify({
        "errorMessages": [
            f"Issue '{issue_key}' does not exist or you do not have permission to see it."
        ]
    }), 404


# Timers and status walk


def _create_timer(key: str, delay: float, callback, *args) -> threading.Timer | None:
    """Create a daemon timer for the issue, replacing a pending one (LOCK must be held)"""

    record = ISSUES.get(key)
    if record is None:
        return None

    if record["timer"] is not None:
        record["timer"].cancel()

    timer = threading.Timer(delay, callback, args=(key, *args))
    timer.daemon = True
    record["timer"] = timer
    return timer


def arm(key: str, delay: float, callback, *args) -> None:
    """Start a timer for the issue"""

    with LOCK:
        timer = _create_timer(key, delay, callback, *args)
    if timer is not None:
        timer.start()


def render_comment(key: str, record: dict) -> str:
    """Render COMMENT_BODY for the issue, falling back to the raw template on bad placeholders"""

    fields = record["fields"] or {}
    values = {
        "key": key,
        "summary": fields.get("summary", ""),
        "description": fields.get("description", ""),
    }
    try:
        return COMMENT_BODY.format(**values)
    except (KeyError, IndexError, ValueError):
        return COMMENT_BODY


def _make_comment(key: str, record: dict) -> dict:
    created = now_iso()
    return {
        "id": str(next(COMMENT_IDS)),
        "author": {"name": "jira-mock", "displayName": "Jira Mock"},
        "body": render_comment(key, record),
        "created": created,
        "updated": created,
    }


def build_webhook_payload(record: dict, previous: str, status: str) -> dict:
    """Build a Jira-like issue_updated webhook payload the bot understands"""

    return {
        "timestamp": int(time.time() * 1000),
        "webhookEvent": "jira:issue_updated",
        "issue": {
            "id": record["id"],
            "key": record["key"],
            "fields": {"status": {"name": status}},
        },
        "changelog": {
            "id": str(next(CHANGELOG_IDS)),
            "items": [{
                "field": "status",
                "fieldtype": "jira",
                "fromString": previous,
                "toString": status,
            }],
        },
    }


def notify_bot(key: str, payload: dict) -> None:
    """Deliver the webhook to the bot; delivery problems are only logged"""

    if not BOT_BASE_URL:
        logger.info(f"{key}: BOT_BASE_URL is not set, webhook skipped")
        return

    request_object = urllib.request.Request(
        f"{BOT_BASE_URL}/jira/{key}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST"
    )
    try:
        with urllib.request.urlopen(request_object, timeout=5) as response:
            logger.info(f"{key}: webhook delivered ({response.status})")
    except (urllib.error.URLError, OSError) as err:
        logger.error(f"{key}: webhook failed: {err}")


def run_step(key: str, index: int) -> None:
    """Apply STEPS[index] to the issue, notify the bot and arm the next step"""

    status, with_comment = STEPS[index]

    with LOCK:
        record = ISSUES.get(key)
        if record is None or record["status"] == "Done":
            return

        previous = record["status"]
        if with_comment:
            record["comments"].append(_make_comment(key, record))
        record["status"] = status
        record["transitions"].append({"from": previous, "to": status, "at": now_iso()})
        record["timer"] = None
        payload = build_webhook_payload(record, previous, status)

    logger.info(f"{key}: status {previous} -> {status}")
    notify_bot(key, payload)

    if index + 1 < len(STEPS):
        arm(key, STEP_DELAY, run_step, index + 1)
    else:
        arm(key, RETENTION_SECONDS, cleanup)


def start_walk(key: str) -> None:
    """Start the status walk once, either after attachments or by timeout"""

    with LOCK:
        record = ISSUES.get(key)
        if record is None or record["walk_started"]:
            return
        record["walk_started"] = True
        if record["timer"] is not None:
            record["timer"].cancel()
            record["timer"] = None

    run_step(key, 0)


def cleanup(key: str) -> None:
    """Forget a finished issue after the retention period"""

    with LOCK:
        record = ISSUES.pop(key, None)
        if record is not None and record["timer"] is not None:
            record["timer"].cancel()
    if record is not None:
        logger.info(f"{key}: removed from memory")


def _public_issue(record: dict) -> dict:
    """Copy an issue for API responses (LOCK must be held)"""

    return {
        "id": record["id"],
        "key": record["key"],
        "fields": record["fields"],
        "status": record["status"],
        "attachments": list(record["attachments"]),
        "comments": list(record["comments"]),
        "transitions": list(record["transitions"]),
    }


# Auth routes


@app.post("/rest/auth/1/session")
def create_session():
    """Imitate Jira cookie based authentication"""

    token = uuid.uuid4().hex
    now = time.monotonic()
    with LOCK:
        expired = [
            value for value, created in SESSIONS.items()
            if created < now - RETENTION_SECONDS
        ]
        for value in expired:
            SESSIONS.pop(value, None)
        SESSIONS[token] = now

    logger.info("Session cookie issued")
    return jsonify({
        "session": {"name": "JSESSIONID", "value": token},
        "loginInfo": {"loginCount": 1, "previousLoginTime": "never"},
    })


# Jira REST routes


@app.post("/rest/api/2/issue")
def create_issue():
    """Store an issue sent by the bot and arm the status walk"""

    auth_error = _auth_error()
    if auth_error is not None:
        return auth_error

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not isinstance(payload.get("fields"), dict):
        return jsonify({"errorMessages": ["Field 'fields' is required"]}), 400

    fields = payload["fields"]
    with LOCK:
        number = next(COUNTER)
        key = f"{ISSUE_PREFIX}-{number}"
        record = {
            "id": str(next(ISSUE_IDS)),
            "key": key,
            "fields": fields,
            "status": "Open",
            "attachments": [],
            "comments": [],
            "transitions": [],
            "walk_started": False,
            "timer": None,
            "created": now_iso(),
        }
        ISSUES[key] = record
        timer = _create_timer(key, ATTACHMENTS_TIMEOUT, start_walk)
    if timer is not None:
        timer.start()

    logger.info(f"{key}: issue created ({fields.get('summary', '')!r})")
    return jsonify({
        "id": record["id"],
        "key": key,
        "self": request.url_root.rstrip("/") + f"/rest/api/2/issue/{key}",
    }), 201


@app.post("/rest/api/2/issue/<issue_key>/attachments")
def add_attachments(issue_key: str):
    """Accept attachment uploads from the bot, metadata only is stored"""

    auth_error = _auth_error()
    if auth_error is not None:
        return auth_error

    uploads = request.files.getlist("file")
    added = []
    timer = None
    with LOCK:
        record = ISSUES.get(issue_key)
        if record is None:
            return _not_found(issue_key)

        for upload in uploads:
            stream = upload.stream
            stream.seek(0, os.SEEK_END)
            size = stream.tell()
            stream.seek(0)
            metadata = {
                "id": str(next(ATTACHMENT_IDS)),
                "filename": upload.filename,
                "size": size,
                "mimeType": upload.mimetype,
                "created": now_iso(),
            }
            record["attachments"].append(metadata)
            added.append(metadata)

        # The bot uploads all attachments in one request and writes the issue
        # into its database right after, so receiving them is the signal that
        # the status walk may start
        if uploads and not record["walk_started"]:
            timer = _create_timer(issue_key, FIRST_STEP_DELAY, start_walk)
    if timer is not None:
        timer.start()

    logger.info(f"{issue_key}: {len(added)} attachment(s) uploaded")
    return jsonify(added)


@app.get("/rest/api/2/issue/<issue_key>")
def get_issue(issue_key: str):
    """Return a stored issue"""

    auth_error = _auth_error()
    if auth_error is not None:
        return auth_error

    with LOCK:
        record = ISSUES.get(issue_key)
        if record is None:
            return _not_found(issue_key)
        issue = _public_issue(record)
    return jsonify(issue)


@app.get("/rest/api/2/issue/<issue_key>/comment")
def get_comments(issue_key: str):
    """Return issue comments sorted by creation time"""

    auth_error = _auth_error()
    if auth_error is not None:
        return auth_error

    with LOCK:
        record = ISSUES.get(issue_key)
        if record is None:
            return _not_found(issue_key)
        comments = sorted(record["comments"], key=lambda item: item["created"])

    return jsonify({
        "startAt": 0,
        "maxResults": len(comments),
        "total": len(comments),
        "comments": comments,
    })


# Service routes


@app.get("/")
def index():
    """Debug view of everything the mock keeps in memory"""

    with LOCK:
        issues = [
            {
                "key": record["key"],
                "status": record["status"],
                "summary": (record["fields"] or {}).get("summary"),
                "attachments": len(record["attachments"]),
                "comments": len(record["comments"]),
                "walk_started": record["walk_started"],
                "transitions": list(record["transitions"]),
            }
            for record in ISSUES.values()
        ]
    return jsonify({"issues": issues})


if __name__ == "__main__":
    app.run(
        host=os.getenv("HOST", "0.0.0.0"),
        port=int(_env_float("PORT", 5000))
    )
