"""`just observe-alerts`: the two alerts of the telemetry viewer (D15).

    a question failed      any ERROR line, checked every five minutes
    the day's budget       spending passed 80% of the daily cap, or all of it

Both watch the log, where one line already says each thing. Rerun it after
changing anything here or the webhook: what exists is replaced, never doubled.
Needs ASKRAG_ALERT_WEBHOOK_URL in deploy/.env, an address that takes the JSON
`{"text": "..."}` (a Slack incoming webhook, or anything that speaks it).

This cannot say the host is down, because it runs on the host. Something
elsewhere has to ask for the site's home page now and then.
"""

import base64
import json
import os
import sys
import urllib.error
import urllib.request
from typing import Any

_USER = "viewer@askrag.local"
_NAME = "askrag"
_STREAM = "default"
_ALERTS_PATH = "/api/v2/default/alerts"

# Slack's default is to push only mentions and direct messages to a phone. It
# still holds everything back outside the reader's own notification hours.
_NOTIFY = "<!channel> "

# `rows` in the message are the log lines' own fixed sentences. A visitor's
# question is never in one, so none is ever sent to the webhook.
_MESSAGE = '{"text": "' + _NOTIFY + 'askRAG: {alert_description}\\n{rows}"}'

# name -> what it means, and the log lines that mean it. Only columns every log
# line has: naming one that no line has had yet is refused.
ALERTS = {
    "question_failed": (
        "something failed in the last five minutes. If it was a question, its trace says where.",
        "severity = 'ERROR' OR severity = 'CRITICAL'",
    ),
    "budget_mark": (
        "spending passed a mark. At 100% visitors see recorded answers until tomorrow, UTC.",
        "logger = 'askrag.agent.budgets' AND severity = 'WARNING'",
    ),
}


class Viewer:
    def __init__(self, port: str, password: str) -> None:
        self._base = f"http://127.0.0.1:{port}"
        login = base64.b64encode(f"{_USER}:{password}".encode()).decode()
        self._headers = {
            "authorization": f"Basic {login}",
            "content-type": "application/json",
        }
        # Loopback only, so never through a proxy the shell may have set.
        self._open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open

    def call(self, method: str, path: str, body: Any = None) -> Any:
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(
            self._base + path, data, self._headers, method=method
        )
        try:
            with self._open(request, timeout=15) as response:
                return json.loads(response.read() or b"null")
        except urllib.error.HTTPError as error:
            sys.exit(
                f"{method} {path} was refused ({error.code}): {error.read().decode()[:300]}"
            )
        except urllib.error.URLError as error:
            sys.exit(f"the viewer is not answering on {self._base}: {error.reason}")

    def put(self, path: str, body: dict[str, Any]) -> None:
        """Create it, or replace the one with its name."""
        if any(item["name"] == body["name"] for item in self.call("GET", path)):
            self.call("PUT", f"{path}/{body['name']}", body)
        else:
            self.call("POST", path, body)


def provision(viewer: Viewer, webhook: str) -> None:
    viewer.put(
        "/api/default/alerts/templates",
        {"name": _NAME, "type": "http", "title": "", "body": _MESSAGE},
    )
    viewer.put(
        "/api/default/alerts/destinations",
        {
            "name": _NAME,
            "type": "http",
            "method": "post",
            "url": webhook,
            "template": _NAME,
        },
    )
    existing = {
        a["name"]: a["alert_id"] for a in viewer.call("GET", _ALERTS_PATH)["list"]
    }
    for name, (meaning, where) in ALERTS.items():
        alert = {
            "name": name,
            "description": meaning,
            "enabled": True,
            "is_real_time": False,
            "stream_type": "logs",
            "stream_name": _STREAM,
            "destinations": [_NAME],
            "row_template": "{body}",
            "query_condition": {
                "type": "sql",
                "sql": f'SELECT body FROM "{_STREAM}" WHERE {where}',
            },
            # Looks at the last five minutes every five minutes, then keeps
            # quiet for an hour: a dead provider key fails every question.
            "trigger_condition": {
                "period": 5,
                "frequency": 5,
                "frequency_type": "minutes",
                "operator": ">=",
                "threshold": 1,
                "silence": 60,
            },
        }
        if name in existing:
            viewer.call("PUT", f"{_ALERTS_PATH}/{existing[name]}", alert)
        else:
            viewer.call("POST", _ALERTS_PATH, alert)


def say_hello(webhook: str) -> None:
    """Straight to the webhook: the viewer's own test message is in a shape
    Slack refuses."""
    body = json.dumps(
        {"text": f"{_NOTIFY}askRAG: alerts are set up. This is a test."}
    ).encode()
    request = urllib.request.Request(
        webhook, body, {"content-type": "application/json"}
    )
    try:
        urllib.request.urlopen(request, timeout=15).close()
    except urllib.error.URLError as error:
        sys.exit(f"the alerts are set, but the webhook refused a test message: {error}")


def main() -> None:
    webhook = os.environ.get("ASKRAG_ALERT_WEBHOOK_URL", "")
    password = os.environ.get("ASKRAG_OBSERVE_PASSWORD", "")
    if not webhook or not password:
        sys.exit(
            "set ASKRAG_ALERT_WEBHOOK_URL and ASKRAG_OBSERVE_PASSWORD in deploy/.env first"
        )
    viewer = Viewer(os.environ.get("ASKRAG_OBSERVE_PORT", "5080"), password)
    provision(viewer, webhook)
    say_hello(webhook)
    print(f"alerts set: {', '.join(ALERTS)}. The webhook took a test message.")


if __name__ == "__main__":
    main()
