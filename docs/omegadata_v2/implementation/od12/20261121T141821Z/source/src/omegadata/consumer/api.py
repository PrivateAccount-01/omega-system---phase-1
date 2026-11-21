"""Injectable read-only app factory. No global app, settings, client or database init."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import Annotated, Any

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response

from omegadata.canonical_storage.store import CanonicalStore
from omegadata.consumer import contracts as c
from omegadata.consumer.authority import CapabilityProvider
from omegadata.consumer.export import export_page
from omegadata.consumer.service import ConsumerService, PinnedUniverses
from omegadata.publication.repository import PublicationRepository


def create_consumer_app(
    publication_repository: PublicationRepository,
    canonical_store: CanonicalStore,
    universe_dependency: PinnedUniverses | None,
    capability_provider: CapabilityProvider,
    runtime_policy: c.RuntimePolicy,
) -> FastAPI:
    service = ConsumerService(
        publication_repository,
        canonical_store,
        universe_dependency,
        capability_provider,
        runtime_policy,
    )
    app = FastAPI(
        title="OmegaData non-market read-only consumer",
        version=c.CONTRACT,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    @app.exception_handler(c.ConsumerError)
    async def refused(request: Request, error: c.ConsumerError) -> JSONResponse:
        return JSONResponse(
            status_code=error.http_status,
            content={
                "api_contract_version": c.CONTRACT,
                "reason_code": error.reason_code,
                "financial_eligible": False,
            },
        )

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, error: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                "api_contract_version": c.CONTRACT,
                "reason_code": "INVALID_REQUEST_CONTRACT",
                "financial_eligible": False,
            },
        )

    @app.exception_handler(Exception)
    async def failed(request: Request, error: Exception) -> JSONResponse:
        return JSONResponse(
            status_code=503,
            content={
                "api_contract_version": c.CONTRACT,
                "reason_code": "DEPENDENCY_UNAVAILABLE",
                "financial_eligible": False,
            },
        )

    @app.middleware("http")
    async def no_store(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Vary"] = "Authorization"
        return response

    prefix = "/v1/control/releases/{release_id}"

    @app.get(prefix)
    def release(
        release_id: str, request: Request, q: Annotated[c.AccessRequest, Query()]
    ) -> dict[str, Any]:
        return service.release(request.headers.get("authorization"), release_id, q)

    @app.get(prefix + "/datasets")
    def datasets(
        release_id: str, request: Request, q: Annotated[c.AccessRequest, Query()]
    ) -> dict[str, Any]:
        return service.datasets(request.headers.get("authorization"), release_id, q)

    @app.get(prefix + "/datasets/{dataset_id}/observations", response_model=c.ConsumerPage)
    def observations(
        release_id: str,
        dataset_id: str,
        request: Request,
        q: Annotated[c.ObservationRequest, Query()],
    ) -> c.ConsumerPage:
        return service.observations(request.headers.get("authorization"), release_id, dataset_id, q)

    @app.get(prefix + "/datasets/{dataset_id}/provenance")
    def provenance(
        release_id: str,
        dataset_id: str,
        request: Request,
        q: Annotated[c.ObservationRequest, Query()],
    ) -> dict[str, Any]:
        page = service.observations(request.headers.get("authorization"), release_id, dataset_id, q)
        return {
            "api_contract_version": c.CONTRACT,
            "release_id": page.release_id,
            "dataset_version_id": page.dataset_version_id,
            "release_manifest_digest": page.release_manifest_digest,
            "decision_known_at": page.decision_known_at.isoformat(),
            "provenance_summary": page.provenance_summary,
            "excluded_records": page.excluded_records,
            "exclusion_summary": page.exclusion_summary,
            "financial_eligible": False,
        }

    @app.get(prefix + "/datasets/{dataset_id}/export")
    def export(
        release_id: str, dataset_id: str, request: Request, q: Annotated[c.ExportRequest, Query()]
    ) -> Response:
        authorization = request.headers.get("authorization")
        cap, m, approved, now = service.resolve(authorization, release_id, q)
        if not cap.allow_export:
            raise c.ConsumerError("EXPORT_NOT_PERMITTED")
        page = service.observations(authorization, release_id, dataset_id, q)
        result = export_page(page, q.format, runtime_policy)
        service.resolve(authorization, release_id, q)
        return Response(
            content=result.content,
            media_type=result.media_type,
            headers={
                "X-OD12-Export-Receipt": json.dumps(
                    result.receipt, sort_keys=True, separators=(",", ":")
                )
            },
        )

    @app.get(prefix + "/universe")
    def universe(
        release_id: str, request: Request, q: Annotated[c.UniverseRequest, Query()]
    ) -> dict[str, Any]:
        return service.universe(request.headers.get("authorization"), release_id, q)

    return app
