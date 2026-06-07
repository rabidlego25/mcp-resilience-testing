"""OpenTelemetry wiring: a JSONL span exporter + a tracer factory.

We deliberately do not touch the global tracer provider (so multiple runs in one process —
e.g. tests — stay isolated). Each run gets its own provider writing to its own JSONL file.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import TextIO

from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExporter, SpanExportResult
from opentelemetry.trace import Tracer

PAYLOAD_ATTR = "rb.payload_json"
TYPE_ATTR = "rb.type"


class JsonlSpanExporter(SpanExporter):
    """Write each span as one JSON line: ``{name, start_ns, end_ns, attributes}``.

    The full structured event lives in the ``rb.payload_json`` attribute, so the file
    round-trips losslessly back into trajectory records.
    """

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._fh: TextIO = self._path.open("a", encoding="utf-8")

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        for span in spans:
            attributes = dict(span.attributes or {})
            line = {
                "name": span.name,
                "start_ns": span.start_time,
                "end_ns": span.end_time,
                "attributes": attributes,
            }
            self._fh.write(json.dumps(line, ensure_ascii=False) + "\n")
        self._fh.flush()
        return SpanExportResult.SUCCESS

    def shutdown(self) -> None:
        if not self._fh.closed:
            self._fh.flush()
            self._fh.close()

    def force_flush(self, timeout_millis: int = 30_000) -> bool:
        if not self._fh.closed:
            self._fh.flush()
        return True


def build_tracer(service_name: str, jsonl_path: str | Path) -> tuple[TracerProvider, Tracer]:
    """Create an isolated provider + tracer that exports spans to ``jsonl_path``."""
    provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
    provider.add_span_processor(SimpleSpanProcessor(JsonlSpanExporter(jsonl_path)))
    tracer = provider.get_tracer("mcp_robustbench")
    return provider, tracer
