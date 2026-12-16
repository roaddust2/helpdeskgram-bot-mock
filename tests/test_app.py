import io
import itertools
import json
import re
import types
import urllib.error

import pytest

import app as mock_app


FIELDS = {
    "project": {"id": "1"},
    "issuetype": {"id": "1"},
    "customfield_10108": "YOK-584",
    "summary": "Printer is broken",
    "description": "Nothing prints at all",
    "labels": ["category1", "Ivan", "+79990000000"]
}

ISO_PATTERN = r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}\+0000"


class FakeTimer:
    """Timer stand-in that only fires when a test asks it to"""

    def __init__(self, delay, callback, args=()):
        self.delay = delay
        self.callback = callback
        self.args = args
        self.started = False
        self.cancelled = False

    def start(self):
        self.started = True

    def cancel(self):
        self.cancelled = True

    def fire(self):
        if not self.cancelled:
            self.cancelled = True
            self.callback(*self.args)


@pytest.fixture
def service(monkeypatch):
    """Run the app against a clean in-memory state without real timers"""

    timers = []
    sent = []

    def timer_factory(delay, callback, args=()):
        timer = FakeTimer(delay, callback, args)
        timers.append(timer)
        return timer

    def fake_notify(key, payload):
        record = mock_app.ISSUES.get(key, {})
        sent.append({
            "key": key,
            "payload": payload,
            "status": record.get("status"),
            "comments": len(record.get("comments", []))
        })

    monkeypatch.setattr(mock_app, "threading", types.SimpleNamespace(Timer=timer_factory))
    monkeypatch.setattr(mock_app, "ISSUES", {})
    monkeypatch.setattr(mock_app, "SESSIONS", {})
    monkeypatch.setattr(mock_app, "COUNTER", itertools.count(1))
    monkeypatch.setattr(mock_app, "ISSUE_IDS", itertools.count(10001))
    monkeypatch.setattr(mock_app, "ATTACHMENT_IDS", itertools.count(20001))
    monkeypatch.setattr(mock_app, "COMMENT_IDS", itertools.count(30001))
    monkeypatch.setattr(mock_app, "CHANGELOG_IDS", itertools.count(1))
    monkeypatch.setattr(mock_app, "BOT_BASE_URL", "http://bot.test")
    monkeypatch.setattr(mock_app, "STRICT_AUTH", False)
    monkeypatch.setattr(mock_app, "ATTACHMENTS_TIMEOUT", 10.0)
    monkeypatch.setattr(mock_app, "FIRST_STEP_DELAY", 3.0)
    monkeypatch.setattr(mock_app, "STEP_DELAY", 4.0)
    monkeypatch.setattr(mock_app, "RETENTION_SECONDS", 600.0)
    monkeypatch.setattr(mock_app, "COMMENT_BODY", "Fixed {key}: {summary}")
    monkeypatch.setattr(mock_app, "notify_bot", fake_notify)

    client = mock_app.app.test_client()
    return types.SimpleNamespace(client=client, timers=timers, sent=sent)


def create_issue(client, fields=FIELDS):
    return client.post("/rest/api/2/issue", json={"fields": fields})


def upload_photo(client, key="DEMO-1", content=b"fake-image", filename="photo.jpg"):
    return client.post(
        f"/rest/api/2/issue/{key}/attachments",
        headers={"X-Atlassian-Token": "no-check"},
        data={"file": (io.BytesIO(content), filename)},
        content_type="multipart/form-data"
    )


# Auth


def test_auth_issues_session_cookie(service):
    response = service.client.post(
        "/rest/auth/1/session",
        json={"username": "bot", "password": "secret"}
    )

    assert response.status_code == 200
    session = response.get_json()["session"]
    assert session["name"] == "JSESSIONID"
    assert len(session["value"]) == 32


def test_strict_auth_requires_issued_cookie(service, monkeypatch):
    monkeypatch.setattr(mock_app, "STRICT_AUTH", True)

    assert create_issue(service.client).status_code == 401

    token = service.client.post(
        "/rest/auth/1/session",
        json={"username": "bot", "password": "secret"}
    ).get_json()["session"]["value"]

    service.client.set_cookie("JSESSIONID", token)
    assert create_issue(service.client).status_code == 201


# Issue creation


def test_create_issue_stores_issue_and_arms_fallback_timer(service):
    response = create_issue(service.client)

    assert response.status_code == 201
    data = response.get_json()
    assert data["key"] == "DEMO-1"
    assert data["id"] == "10001"
    assert data["self"].endswith("/rest/api/2/issue/DEMO-1")

    stored = mock_app.ISSUES["DEMO-1"]
    assert stored["status"] == "Open"
    assert stored["fields"]["summary"] == "Printer is broken"
    assert stored["walk_started"] is False

    timer, = service.timers
    assert timer.started
    assert timer.delay == mock_app.ATTACHMENTS_TIMEOUT
    assert timer.callback is mock_app.start_walk


def test_create_issue_requires_fields(service):
    response = service.client.post("/rest/api/2/issue", json={})

    assert response.status_code == 400
    assert mock_app.ISSUES == {}


def test_each_issue_has_its_own_key_and_timer(service):
    create_issue(service.client)
    create_issue(service.client)

    assert set(mock_app.ISSUES) == {"DEMO-1", "DEMO-2"}

    first_fallback = service.timers[0]
    first_fallback.fire()

    assert mock_app.ISSUES["DEMO-1"]["status"] == "Selected for Development"
    assert mock_app.ISSUES["DEMO-2"]["status"] == "Open"


# Attachments


def test_attachments_are_stored_and_start_the_walk(service):
    create_issue(service.client)
    fallback = service.timers[0]

    response = upload_photo(service.client)

    assert response.status_code == 200
    attachment = response.get_json()[0]
    assert attachment["filename"] == "photo.jpg"
    assert attachment["size"] == len(b"fake-image")
    assert re.fullmatch(ISO_PATTERN, attachment["created"])

    assert fallback.cancelled
    timer = service.timers[-1]
    assert timer.started
    assert timer.delay == mock_app.FIRST_STEP_DELAY
    assert timer.callback is mock_app.start_walk


def test_fallback_timeout_starts_walk_without_attachments(service):
    create_issue(service.client)

    service.timers[0].fire()

    record = mock_app.ISSUES["DEMO-1"]
    assert record["walk_started"] is True
    assert record["status"] == "Selected for Development"
    assert record["comments"] == []
    assert service.sent[0]["payload"]["changelog"]["items"][0]["toString"] == "Selected for Development"


def test_late_attachments_do_not_restart_the_walk(service):
    create_issue(service.client)
    service.timers[0].fire()

    pending = service.timers[-1]
    upload_photo(service.client)

    assert mock_app.ISSUES["DEMO-1"]["attachments"][0]["filename"] == "photo.jpg"
    assert service.timers[-1] is pending
    assert pending.cancelled is False


# Status walk


def test_full_walk_adds_comment_before_done_and_cleans_up(service):
    create_issue(service.client)
    upload_photo(service.client)

    service.timers[-1].fire()
    assert mock_app.ISSUES["DEMO-1"]["status"] == "Selected for Development"

    service.timers[-1].fire()
    assert mock_app.ISSUES["DEMO-1"]["status"] == "In Progress"

    service.timers[-1].fire()
    record = mock_app.ISSUES["DEMO-1"]
    assert record["status"] == "Done"

    statuses = [
        (item["payload"]["changelog"]["items"][0]["fromString"],
         item["payload"]["changelog"]["items"][0]["toString"])
        for item in service.sent
    ]
    assert statuses == [
        ("Open", "Selected for Development"),
        ("Selected for Development", "In Progress"),
        ("In Progress", "Done")
    ]

    # The comment must exist when the Done webhook is sent, the bot pulls it immediately
    assert [item["comments"] for item in service.sent] == [0, 0, 1]
    assert [item["status"] for item in service.sent] == [
        "Selected for Development", "In Progress", "Done"
    ]

    comments = service.client.get("/rest/api/2/issue/DEMO-1/comment").get_json()["comments"]
    assert len(comments) == 1
    assert comments[0]["body"] == "Fixed DEMO-1: Printer is broken"
    assert re.fullmatch(ISO_PATTERN, comments[0]["created"])

    cleanup = service.timers[-1]
    assert cleanup.started
    assert cleanup.delay == mock_app.RETENTION_SECONDS
    cleanup.fire()
    assert "DEMO-1" not in mock_app.ISSUES


def test_run_step_ignores_missing_and_finished_issues(service):
    mock_app.run_step("DEMO-404", 0)
    assert service.sent == []

    create_issue(service.client)
    mock_app.ISSUES["DEMO-1"]["status"] = "Done"
    mock_app.run_step("DEMO-1", 2)
    assert service.sent == []


# Comment template


def test_comment_template_falls_back_to_raw_text(service, monkeypatch):
    monkeypatch.setattr(mock_app, "COMMENT_BODY", "broken {unknown_placeholder")
    record = {"fields": {"summary": "x"}}

    assert mock_app.render_comment("DEMO-1", record) == "broken {unknown_placeholder"


# Webhook payload and delivery


def test_build_webhook_payload_matches_bot_contract(service):
    create_issue(service.client)
    record = mock_app.ISSUES["DEMO-1"]

    payload = mock_app.build_webhook_payload(record, "Open", "In Progress")

    assert payload["webhookEvent"] == "jira:issue_updated"
    assert payload["issue"]["key"] == "DEMO-1"
    assert payload["issue"]["fields"]["status"]["name"] == "In Progress"
    item = payload["changelog"]["items"][0]
    assert item["field"] == "status"
    assert item["fromString"] == "Open"
    assert item["toString"] == "In Progress"


class FakeResponse:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False


def test_notify_bot_posts_webhook(monkeypatch):
    requests = []

    def fake_urlopen(request_object, timeout):
        requests.append((request_object, timeout))
        return FakeResponse()

    monkeypatch.setattr(mock_app, "BOT_BASE_URL", "http://bot.test")
    monkeypatch.setattr(mock_app.urllib.request, "urlopen", fake_urlopen)

    payload = {"webhookEvent": "jira:issue_updated"}
    mock_app.notify_bot("DEMO-1", payload)

    request_object, timeout = requests[0]
    assert request_object.full_url == "http://bot.test/jira/DEMO-1"
    assert json.loads(request_object.data) == payload
    assert request_object.get_header("Content-type") == "application/json"
    assert timeout == 5


def test_notify_bot_logs_delivery_failure(monkeypatch):
    def failing_urlopen(request_object, timeout):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(mock_app, "BOT_BASE_URL", "http://bot.test")
    monkeypatch.setattr(mock_app.urllib.request, "urlopen", failing_urlopen)

    mock_app.notify_bot("DEMO-1", {"webhookEvent": "jira:issue_updated"})


def test_notify_bot_skips_without_base_url(monkeypatch):
    calls = []
    monkeypatch.setattr(mock_app, "BOT_BASE_URL", "")
    monkeypatch.setattr(
        mock_app.urllib.request, "urlopen",
        lambda *args, **kwargs: calls.append(args)
    )

    mock_app.notify_bot("DEMO-1", {"webhookEvent": "jira:issue_updated"})

    assert calls == []


# Service routes


def test_unknown_issue_returns_404(service):
    responses = [
        upload_photo(service.client, key="DEMO-404"),
        service.client.get("/rest/api/2/issue/DEMO-404/comment"),
        service.client.get("/rest/api/2/issue/DEMO-404"),
    ]

    assert [response.status_code for response in responses] == [404, 404, 404]


def test_index_lists_issues(service):
    create_issue(service.client)
    issue = service.client.get("/").get_json()["issues"][0]

    assert issue["key"] == "DEMO-1"
    assert issue["status"] == "Open"
    assert issue["summary"] == "Printer is broken"
    assert issue["walk_started"] is False
