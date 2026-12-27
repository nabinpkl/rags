"""Tests for askrag.telemetry — written before telemetry.py existed (§4d):
the OTLP-unset ⇒ zero-network guarantee is the D12-adjacent no-egress
surface, so its test comes first."""

import json
import logging
import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import pytest

from askrag import telemetry
from askrag.config import Settings


@pytest.fixture(autouse=True)
def _no_local_env_file(monkeypatch, tmp_path):
    # Settings resolves env_file=".env" relative to cwd; running from a bare
    # tmp dir keeps a developer's local .env from changing test outcomes
    # (mirrors tests/test_config.py).
    monkeypatch.chdir(tmp_path)


def make_settings(**overrides: Any) -> Settings:
    return Settings(**overrides)


@pytest.fixture(autouse=True)
def _fresh_telemetry():
    yield
    telemetry.shutdown()


def emitted_lines(capsys) -> list[dict]:
    return [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.strip()]


# --- the no-egress guarantee (test-first) -----------------------------------


def test_otlp_unset_attempts_zero_network(monkeypatch, capsys):
    # Any socket creation fails the test: with otlp_endpoint empty, init,
    # span emission, flush, and shutdown must never touch the network.
    def _no_network(*args: object, **kwargs: object) -> None:
        raise AssertionError("telemetry attempted network access with OTLP unset")

    monkeypatch.setattr(socket, "socket", _no_network)
    monkeypatch.setattr(socket, "create_connection", _no_network)

    telemetry.init(make_settings(otlp_endpoint=""), force=True)
    with telemetry.get_tracer("askrag.test").start_as_current_span("askrag.test.op"):
        pass
    telemetry.force_flush()
    assert telemetry.active_exporters() == ("stdout-json",)


def test_otlp_endpoint_registers_exporter_without_code_change(capsys):
    telemetry.init(make_settings(otlp_endpoint="http://localhost:4318"), force=True)
    assert telemetry.active_exporters() == ("stdout-json", "otlp")


# --- span emission: JSON lines on stdout -------------------------------------


def test_span_emits_one_json_line(capsys):
    telemetry.init(make_settings(), force=True)
    with telemetry.get_tracer("askrag.test").start_as_current_span("askrag.test.op") as span:
        span.set_attribute("askrag.count", 3)
    telemetry.force_flush()
    spans = [line for line in emitted_lines(capsys) if line["type"] == "span"]
    assert len(spans) == 1
    record = spans[0]
    assert record["name"] == "askrag.test.op"
    assert record["service"] == "askrag"
    assert len(record["trace_id"]) == 32 and len(record["span_id"]) == 16
    assert record["attributes"]["askrag.count"] == 3
    assert record["duration_ms"] >= 0
    assert record["status"] == "OK"


def test_child_span_carries_parent_ids(capsys):
    telemetry.init(make_settings(), force=True)
    tracer = telemetry.get_tracer("askrag.test")
    with tracer.start_as_current_span("askrag.test.parent"):
        with tracer.start_as_current_span("askrag.test.child"):
            pass
    telemetry.force_flush()
    spans = {line["name"]: line for line in emitted_lines(capsys) if line["type"] == "span"}
    child, parent = spans["askrag.test.child"], spans["askrag.test.parent"]
    assert child["trace_id"] == parent["trace_id"]
    assert child["parent_span_id"] == parent["span_id"]


# --- JSON logs: parseable, trace-correlated ----------------------------------


def test_log_line_is_json_with_trace_correlation(capsys):
    telemetry.init(make_settings(), force=True)
    logger = logging.getLogger("askrag.test")
    with telemetry.get_tracer("askrag.test").start_as_current_span("askrag.test.op") as span:
        span_ctx = span.get_span_context()
        logger.info("inside span", extra={"askrag.pdfs": 7, "other": "x"})
    telemetry.force_flush()
    logs = [line for line in emitted_lines(capsys) if line["type"] == "log"]
    assert len(logs) == 1
    record = logs[0]
    assert record["message"] == "inside span"
    assert record["level"] == "INFO"
    assert record["logger"] == "askrag.test"
    assert record["trace_id"] == f"{span_ctx.trace_id:032x}"
    assert record["span_id"] == f"{span_ctx.span_id:016x}"
    assert record["askrag.pdfs"] == 7
    # Only our own fields: a library's extras are not ours to publish.
    assert "other" not in record


def test_log_line_outside_span_has_no_trace_id(capsys):
    telemetry.init(make_settings(), force=True)
    logging.getLogger("askrag.test").warning("no span here")
    logs = [line for line in emitted_lines(capsys) if line["type"] == "log"]
    assert logs[0]["level"] == "WARNING"
    assert "trace_id" not in logs[0]


def test_log_level_config_respected(capsys):
    telemetry.init(make_settings(log_level="WARNING"), force=True)
    logging.getLogger("askrag.test").info("filtered out")
    logging.getLogger("askrag.test").warning("kept")
    messages = [line["message"] for line in emitted_lines(capsys) if line["type"] == "log"]
    assert messages == ["kept"]


# --- lifecycle ----------------------------------------------------------------


def test_init_is_idempotent_without_force(capsys):
    telemetry.init(make_settings(), force=True)
    telemetry.init(make_settings())  # second call: no duplicate pipelines
    logging.getLogger("askrag.test").warning("once")
    with telemetry.get_tracer("askrag.test").start_as_current_span("askrag.test.op"):
        pass
    telemetry.force_flush()
    lines = emitted_lines(capsys)
    assert len([line for line in lines if line["type"] == "log"]) == 1
    assert len([line for line in lines if line["type"] == "span"]) == 1


def test_telemetry_disabled_emits_nothing(capsys):
    telemetry.init(make_settings(telemetry_enabled=False), force=True)
    with telemetry.get_tracer("askrag.test").start_as_current_span("askrag.test.op"):
        logging.getLogger("askrag.test").info("quiet")
    telemetry.force_flush()
    assert telemetry.active_exporters() == ()
    assert [line for line in emitted_lines(capsys) if line["type"] == "span"] == []


# --- OTLP: a collector gets the spans and the log lines ------------------------


@pytest.fixture
def collector():
    """A local OTLP endpoint that keeps what it is sent."""
    got: list[tuple[str, str | None, bytes]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["content-length"]))
            got.append((self.path, self.headers["authorization"], body))
            self.send_response(200)
            self.end_headers()

        def log_message(self, format, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/api/default", got
    server.shutdown()
    server.server_close()


def test_a_collector_gets_spans_and_logs_with_the_token(collector, capsys):
    endpoint, got = collector
    telemetry.init(
        make_settings(otlp_endpoint=endpoint, otlp_authorization="Basic abc"), force=True
    )
    with telemetry.get_tracer("askrag.test").start_as_current_span("askrag.test.op") as span:
        trace_id = span.get_span_context().trace_id.to_bytes(16)
        logging.getLogger("askrag.test").warning("a line", extra={"askrag.pdfs": 7})
    telemetry.force_flush()
    sent = {path: body for path, _, body in got}
    assert set(sent) == {"/api/default/v1/traces", "/api/default/v1/logs"}
    assert {auth for _, auth, _ in got} == {"Basic abc"}
    logs = sent["/api/default/v1/logs"]
    assert b"a line" in logs and b"askrag.pdfs" in logs and trace_id in logs


def test_a_collector_gets_the_servers_own_errors_but_not_the_exporters(collector, capsys):
    endpoint, got = collector
    telemetry.init(make_settings(otlp_endpoint=endpoint), force=True)
    # uvicorn keeps its loggers to itself, and an unhandled 500 is logged there.
    monkey = logging.getLogger("uvicorn")
    assert any(h.__class__.__name__ == "_OtlpLogHandler" for h in monkey.handlers)
    logging.getLogger("uvicorn.error").error("Exception in ASGI application")
    # An exporter that logs its own failure through itself never stops.
    logging.getLogger("opentelemetry.exporter").error("could not send")
    telemetry.force_flush()
    sent = b"".join(body for _, _, body in got)
    assert b"Exception in ASGI application" in sent
    assert b"could not send" not in sent
    telemetry.shutdown()
    assert not any(h.__class__.__name__ == "_OtlpLogHandler" for h in monkey.handlers)


def test_a_logged_exception_arrives_with_its_traceback(collector, capsys):
    endpoint, got = collector
    telemetry.init(make_settings(otlp_endpoint=endpoint), force=True)
    try:
        raise LookupError("no such paper")
    except LookupError:
        logging.getLogger("askrag.test").exception("it failed")
    telemetry.force_flush()
    sent = b"".join(body for _, _, body in got)
    assert b"exception.type" in sent and b"LookupError" in sent
    assert b"Traceback (most recent call last)" in sent


# --- steps that mean nothing on their own --------------------------------------


def test_a_step_is_recorded_only_as_part_of_something(capsys):
    telemetry.init(make_settings(), force=True)
    with telemetry.step("askrag.test", "askrag.test.step"):
        pass
    with telemetry.get_tracer("askrag.test").start_as_current_span("askrag.test.op"):
        with telemetry.step("askrag.test", "askrag.test.step", {"askrag.n": 1}):
            pass
    names = [line["name"] for line in emitted_lines(capsys)]
    assert names == ["askrag.test.step", "askrag.test.op"]
