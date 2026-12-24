#
# PartCAD, 2025
#
# Licensed under Apache License, Version 2.0.
#

import atexit
import os
import platform
import uuid
from typing import Optional, cast

import psutil
import sentry_sdk
import sentry_sdk.types
from opentelemetry import trace
from opentelemetry.propagate import set_global_textmap
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.trace import Tracer
from sentry_sdk.integrations.logging import LoggingIntegration
from sentry_sdk.integrations.opentelemetry import SentryPropagator, SentrySpanProcessor

from . import logging


class PartcadSentrySpanProcessor(SentrySpanProcessor):
    def _update_transaction_with_otel_data(self, sentry_span, otel_span):
        super()._update_transaction_with_otel_data(sentry_span, otel_span)
        assert otel_span.attributes is not None  # a mapping, empty or not, on every SDK span
        if otel_span.attributes.get("action"):
            # Make the transactions look different in the Sentry web UI
            sentry_span.name = otel_span.attributes.get("action")

    def _update_span_with_otel_data(self, sentry_span, otel_span):
        super()._update_span_with_otel_data(sentry_span, otel_span)
        # Reduce volume of logs
        sentry_span.description = ""


def _close_at_exit() -> None:
    """Shut the SDK's transport down as the interpreter exits.

    Something can still log an error after the exit handlers have run: asyncio's
    "Task was destroyed but it is pending!" for a task the interpreter's last
    garbage collection finds is one. Through 'LoggingIntegration' that error
    reached the transport, whose worker thread is started by the first event
    handed to it -- and before Python 3.12, starting a thread while the
    interpreter finalizes never returns. The process hung there until something
    killed it. A closed client has no transport, and drops the event instead.

    ``timeout=0``, so closing waits for nothing. The SDK's own
    'AtexitIntegration' closes with 'shutdown_timeout' instead, which would add up
    to that long to every exit with an event still unsent. What is already queued
    is still sent for as long as the worker runs, as it was before: what a
    process sends at exit stays decided where it was, by the CLI flushing its
    span itself.
    """
    sentry_sdk.get_client().close(timeout=0)


def init_sentry(version: Optional[str]) -> Tracer:
    from .user_config import user_config

    tc = user_config.telemetry_config

    # TODO(clairbee): use an on/off switch in the user_config
    if not tc.sentry_dsn:
        # Fall back to "none" if no DSN
        from . import telemetry_none

        return telemetry_none.init_none()

    # The following must be tuples for startswith() to work
    critical_to_ignore = (
        "action_start: ",
        "action_end: ",
        "process_start: ",
        "process_end: ",
        # The timeout window's markers travel the same way (see
        # 'partcad_utils.timeouts'), and are no more an error than those.
        "timeout_start: ",
        "timeout_end: ",
    )
    debug_to_ignore = (
        "Starting action",
        "Finished action",
    )

    def before_send(event: sentry_sdk.types.Event, hint):
        # Reduce noise in logs (drop events from "with logging.Process():")
        message: Optional[str]
        if event.get("level") == "critical" or event.get("level") == "fatal":
            # from logging_ansi_terminal.py
            message = cast(Optional[str], event.get("logentry", {}).get("message"))
            if message and message.startswith(critical_to_ignore):
                return None
        elif event.get("level") == "debug":
            # from logging.py
            message = cast(Optional[str], event.get("logentry", {}).get("message"))
            if message and message.startswith(debug_to_ignore):
                return None

        return logging.scrub_report(event)

    sentry_sdk.init(
        dsn=tc.sentry_dsn,
        release=version,
        environment=tc.env,
        debug=tc.debug,
        shutdown_timeout=tc.sentry_shutdown_timeout,
        attach_stacktrace=tc.sentry_attach_stacktrace,
        traces_sample_rate=tc.sentry_traces_sample_rate,
        default_integrations=False,
        profiles_sample_rate=1.0,
        integrations=[
            LoggingIntegration(
                level=logging.ERROR,
            ),
        ],
        before_send=before_send,
        instrumenter="otel",
    )
    # Registered now, before whatever registers once telemetry has started --
    # the CLI's flush of its span ('telemetry_atexit') -- so that, exit handlers
    # running last registered first, that flush still runs before the close.
    atexit.register(_close_at_exit)

    # Generate a random ID for the user
    guid_file = user_config.get_generated_id_path()
    # Check if the ID is already cached
    if os.path.exists(guid_file):
        with open(guid_file, "r", encoding="utf-8") as f:
            unique_uid = f.read().strip()
    else:
        # Generate a new random ID and cache it
        unique_uid = str(uuid.uuid4())
        with open(guid_file, "w", encoding="utf-8") as f:
            f.write(unique_uid)

    sentry_sdk.set_user({"id": unique_uid})
    # Override the default server_name tag
    sentry_sdk.set_tag("server_name", unique_uid)
    sentry_sdk.set_tag("env.remote_containers", os.environ.get("REMOTE_CONTAINERS", "false").lower() == "true")

    system = platform.system()
    release = platform.release()
    machine = platform.machine()
    arch = platform.architecture()[0]
    sentry_sdk.set_tag("os.name", f"{system} {release} {machine} {arch}")

    if tc.performance or tc.failures:
        # https://docs.sentry.io/product/performance/metrics/#custom-performance-measurements
        # https://docs.sentry.io/platforms/python/tracing/instrumentation/performance-metrics/
        memory_rss = psutil.Process().memory_info().rss
        cpu_user = psutil.Process().cpu_times().user
        sentry_sdk.set_measurement("memory.rss", memory_rss, "byte")
        sentry_sdk.set_measurement("cpu.user", cpu_user, "second")

    if tc.performance:
        # Collect spans to measure performance
        provider = TracerProvider()
        provider.add_span_processor(PartcadSentrySpanProcessor())
        trace.set_tracer_provider(provider)
        set_global_textmap(SentryPropagator())

    return trace.get_tracer("PartCAD")
