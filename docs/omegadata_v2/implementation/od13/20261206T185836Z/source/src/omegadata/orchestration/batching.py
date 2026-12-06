"""Explicit bounded technical-audit reads; never a publication or consumer authority."""

from collections.abc import Iterable, Iterator

from omegadata.canonical_storage.contracts import Query, QueryResult
from omegadata.canonical_storage.store import CanonicalStore
from omegadata.orchestration.contracts import OrchestrationError


def iter_audit_batches(
    store: CanonicalStore, queries: Iterable[Query], *, maximum_batches: int = 10
) -> Iterator[QueryResult]:
    if (
        type(store) is not CanonicalStore
        or type(maximum_batches) is not int
        or not 1 <= maximum_batches <= 1000
    ):
        raise OrchestrationError("BATCH_RESOURCE_LIMIT")
    for index, query in enumerate(queries):
        if index >= maximum_batches:
            raise OrchestrationError("BATCH_RESOURCE_LIMIT")
        if type(query) is not Query or query.consumer_profile != "AUDIT":
            raise OrchestrationError("PRODUCTION_PUBLICATION_DISABLED")
        # Each query independently pins/verifies immutable version, bounds and basis.
        # No verification or authorization cache is installed here.
        yield store.query(query)
