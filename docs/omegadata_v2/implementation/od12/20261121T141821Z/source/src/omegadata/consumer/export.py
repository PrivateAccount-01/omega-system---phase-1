"""Bounded in-memory exports from the exact verified consumer page."""

from __future__ import annotations

import hashlib
import importlib
import json
from dataclasses import dataclass
from typing import Any

from omegadata.consumer.contracts import ConsumerError, ConsumerPage, RuntimePolicy


@dataclass(frozen=True)
class ExportResult:
    content: bytes
    media_type: str
    receipt: dict[str, Any]


def export_page(page: ConsumerPage, format: str, policy: RuntimePolicy) -> ExportResult:
    if len(page.records) > policy.maximum_export_rows:
        raise ConsumerError("QUERY_RESOURCE_LIMIT")
    content = json.dumps(
        page.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode()
    if len(content) > policy.maximum_export_bytes:
        raise ConsumerError("QUERY_RESOURCE_LIMIT")
    if format == "JSON":
        media = "application/json"
    elif format == "ARROW":
        pa = importlib.import_module("pyarrow")
        scalar = [
            ("observation_id", pa.string()),
            ("observation_revision_id", pa.string()),
            ("security_id", pa.string()),
            ("listing_id", pa.string()),
            ("exchange", pa.string()),
            ("trade_date", pa.date32()),
            ("session_date", pa.date32()),
            ("field_semantics", pa.string()),
            ("numeric_type", pa.string()),
            ("value_decimal", pa.string()),
            ("rational_numerator", pa.string()),
            ("rational_denominator", pa.string()),
            ("value_state", pa.string()),
            ("currency", pa.string()),
            ("price_unit", pa.string()),
            ("volume_unit", pa.string()),
            ("price_basis", pa.string()),
            ("volume_basis", pa.string()),
            ("known_from", pa.timestamp("us", tz="UTC")),
            ("known_to", pa.timestamp("us", tz="UTC")),
            ("source_artifact_reference", pa.string()),
            ("source_record_reference", pa.string()),
            ("source_row_ordinal", pa.int64()),
            ("quality_state", pa.string()),
            ("hard_block_reasons", pa.list_(pa.string())),
            (
                "lineage",
                pa.list_(
                    pa.struct(
                        [("kind", pa.string()), ("identity", pa.string()), ("digest", pa.string())]
                    )
                ),
            ),
            ("financial_eligible", pa.bool_()),
        ]
        schema = pa.schema(
            scalar,
            metadata={
                b"api_contract": b"od12/v1",
                b"export_schema": b"od12.export/v1",
                b"release_id": page.release_id.encode(),
                b"dataset_version_id": page.dataset_version_id.encode(),
                b"dataset_manifest_digest": page.provenance_summary[
                    "dataset_manifest_digest"
                ].encode(),
                b"financial_eligible": b"false",
            },
        )
        values = []
        for record in page.records:
            row = record.model_dump(mode="python")
            number = row.pop("value")
            row.update(
                numeric_type=number["numeric_type"],
                value_decimal=number["decimal"],
                rational_numerator=number["numerator"],
                rational_denominator=number["denominator"],
                value_state=number["state"],
            )
            values.append(row)
        table = pa.Table.from_pylist(values, schema=schema)
        sink = pa.BufferOutputStream()
        with pa.ipc.new_stream(sink, schema) as writer:
            writer.write_table(table)
        content = sink.getvalue().to_pybytes()
        media = "application/vnd.apache.arrow.stream"
    else:
        raise ConsumerError("EXPORT_FORMAT_UNSUPPORTED")
    if len(content) > policy.maximum_export_bytes:
        raise ConsumerError("QUERY_RESOURCE_LIMIT")
    receipt = {
        "release_id": page.release_id,
        "dataset_version_id": page.dataset_version_id,
        "manifest_digest": page.provenance_summary["dataset_manifest_digest"],
        "release_manifest_digest": page.release_manifest_digest,
        "query_filter_digest": page.provenance_summary["query_filter_digest"],
        "decision_known_at": page.decision_known_at.isoformat(),
        "record_count": len(page.records),
        "export_schema_version": "od12.export/v1",
        "export_format": format,
        "export_digest": hashlib.sha256(content).hexdigest(),
        "export_scope": "VERIFIED_PAGE_ONLY",
        "financial_eligible": False,
    }
    return ExportResult(content, media, receipt)
