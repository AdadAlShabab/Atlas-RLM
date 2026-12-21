"""Optional OpenTelemetry tracing. JSONL remains the default, offline trace.

Set ATLAS_OTEL_ENABLED=1 and OTEL_EXPORTER_OTLP_ENDPOINT to export spans. If the
OpenTelemetry packages are absent, the tracer degrades to a no-op and says so once.
"""
from __future__ import annotations

import os
import threading


class Tracer:
    def __init__(self, enabled: bool = False, service_name: str = "atlas-rlm"):
        self.enabled = enabled
        self.service_name = service_name
        self._tracer = None
        self._warned = False
        self._lock = threading.Lock()
        if enabled:
            self._setup()

    def _setup(self) -> None:
        try:
            from opentelemetry import trace
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
            from opentelemetry.sdk.resources import Resource
            from opentelemetry.sdk.trace import TracerProvider
            from opentelemetry.sdk.trace.export import BatchSpanProcessor

            provider = TracerProvider(resource=Resource.create({"service.name": self.service_name}))
            endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT")
            exporter = OTLPSpanExporter(endpoint=endpoint) if endpoint else OTLPSpanExporter()
            provider.add_span_processor(BatchSpanProcessor(exporter))
            trace.set_tracer_provider(provider)
            self._tracer = trace.get_tracer(self.service_name)
        except Exception as exc:  # noqa: BLE001
            self._tracer = None
            print(f"[otel] tracing disabled: {type(exc).__name__}: {exc}")

    def event(self, name: str, attributes: dict | None = None) -> None:
        if not self.enabled or self._tracer is None:
            return
        attrs = {}
        for key, value in (attributes or {}).items():
            if isinstance(value, (str, int, float, bool)) or value is None:
                attrs[key] = value
            else:
                attrs[key] = str(value)[:1000]
        try:
            with self._tracer.start_as_current_span(name) as span:
                for key, value in attrs.items():
                    span.set_attribute(f"atlas.{key}", value)
        except Exception:
            if not self._warned:
                self._warned = True
                print("[otel] span export failed; continuing without tracing")
