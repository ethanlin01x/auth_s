import hashlib
import logging
import re

import grpc
from authzed.api.v1 import (
    AsyncClient,
    CheckBulkPermissionsRequest,
    CheckBulkPermissionsRequestItem,
    CheckPermissionResponse,
    Consistency,
    DeleteRelationshipsRequest,
    LookupResourcesRequest,
    ObjectReference,
    ReadSchemaRequest,
    Relationship,
    RelationshipFilter,
    RelationshipUpdate,
    SubjectFilter,
    SubjectReference,
    WriteRelationshipsRequest,
    WriteSchemaRequest,
)
from grpcutil import bearer_token_credentials

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)


class _BearerTokenMixin:
    """Attach the preshared key to every call on a plaintext channel."""

    def __init__(self, token: str) -> None:
        self._auth = ("authorization", f"Bearer {token}")

    def _with_auth(self, details: grpc.aio.ClientCallDetails) -> grpc.aio.ClientCallDetails:
        metadata = grpc.aio.Metadata(*(tuple(details.metadata or ())), self._auth)
        return grpc.aio.ClientCallDetails(
            details.method,
            details.timeout,
            metadata,
            details.credentials,
            details.wait_for_ready,
        )


# grpc.aio files each interceptor under a single call type, so unary and streaming calls
# need separate interceptor objects.
class _UnaryUnaryBearerInterceptor(_BearerTokenMixin, grpc.aio.UnaryUnaryClientInterceptor):
    async def intercept_unary_unary(self, continuation, client_call_details, request):  # type: ignore[no-untyped-def]
        return await continuation(self._with_auth(client_call_details), request)


class _UnaryStreamBearerInterceptor(_BearerTokenMixin, grpc.aio.UnaryStreamClientInterceptor):
    async def intercept_unary_stream(self, continuation, client_call_details, request):  # type: ignore[no-untyped-def]
        return await continuation(self._with_auth(client_call_details), request)


class _InsecureAsyncClient(AsyncClient):
    """Plaintext async client usable for any host (e.g. an in-cluster SpiceDB Service).

    grpcutil's insecure credentials rely on gRPC local credentials, which only accept
    loopback addresses.
    """

    def __init__(self, target: str, token: str) -> None:
        channel = grpc.aio.insecure_channel(
            target,
            interceptors=[
                _UnaryUnaryBearerInterceptor(token),
                _UnaryStreamBearerInterceptor(token),
            ],
        )
        self.init_stubs(channel)


def create_spicedb_client(settings: Settings | None = None) -> AsyncClient:
    cfg = settings or get_settings()
    if cfg.spicedb_insecure:
        return _InsecureAsyncClient(cfg.spicedb_endpoint, cfg.spicedb_preshared_key)
    return AsyncClient(cfg.spicedb_endpoint, bearer_token_credentials(cfg.spicedb_preshared_key))


async def check_spicedb_health(client: AsyncClient) -> tuple[bool, str]:
    """Verify SpiceDB gRPC connectivity and authentication via ReadSchema."""
    try:
        response = await client.ReadSchema(ReadSchemaRequest())
        schema_len = len(response.schema_text.strip())
        return True, f"connected (schema loaded: {schema_len} chars)"
    except grpc.aio.AioRpcError as exc:
        if exc.code() == grpc.StatusCode.NOT_FOUND:
            return True, "connected (no schema written yet)"
        return False, f"gRPC error ({exc.code().name}): {exc.details()}"
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)


async def write_spicedb_schema(client: AsyncClient, schema_text: str) -> None:
    await client.WriteSchema(WriteSchemaRequest(schema=schema_text))


async def touch_relationship(
    client: AsyncClient | None,
    resource_type: str,
    resource_id: str,
    relation: str,
    subject_type: str,
    subject_id: str,
    subject_relation: str = "",
) -> None:
    """Idempotently upsert a SpiceDB relationship tuple (best-effort)."""
    if client is None:
        return
    try:
        await client.WriteRelationships(
            WriteRelationshipsRequest(
                updates=[
                    RelationshipUpdate(
                        operation=RelationshipUpdate.Operation.OPERATION_TOUCH,
                        relationship=Relationship(
                            resource=ObjectReference(
                                object_type=resource_type,
                                object_id=resource_id,
                            ),
                            relation=relation,
                            subject=SubjectReference(
                                object=ObjectReference(
                                    object_type=subject_type,
                                    object_id=subject_id,
                                ),
                                optional_relation=subject_relation,
                            ),
                        ),
                    )
                ]
            )
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "Failed to write SpiceDB relationship %s:%s#%s@%s:%s: %s",
            resource_type,
            resource_id,
            relation,
            subject_type,
            subject_id,
            exc,
        )


async def delete_relationship(
    client: AsyncClient | None,
    resource_type: str,
    resource_id: str,
    relation: str,
    subject_type: str,
    subject_id: str,
    subject_relation: str = "",
) -> None:
    """Idempotently delete a single SpiceDB relationship tuple (best-effort)."""
    if client is None:
        return
    try:
        await client.WriteRelationships(
            WriteRelationshipsRequest(
                updates=[
                    RelationshipUpdate(
                        operation=RelationshipUpdate.Operation.OPERATION_DELETE,
                        relationship=Relationship(
                            resource=ObjectReference(
                                object_type=resource_type,
                                object_id=resource_id,
                            ),
                            relation=relation,
                            subject=SubjectReference(
                                object=ObjectReference(
                                    object_type=subject_type,
                                    object_id=subject_id,
                                ),
                                optional_relation=subject_relation,
                            ),
                        ),
                    )
                ]
            )
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "Failed to delete SpiceDB relationship %s:%s#%s@%s:%s: %s",
            resource_type,
            resource_id,
            relation,
            subject_type,
            subject_id,
            exc,
        )


async def delete_resource_relationships(
    client: AsyncClient | None,
    resource_type: str,
    resource_id: str,
) -> None:
    """Best-effort cleanup of SpiceDB relationships for a deleted resource."""
    if client is None:
        return
    try:
        await client.DeleteRelationships(
            DeleteRelationshipsRequest(
                relationship_filter=RelationshipFilter(
                    resource_type=resource_type,
                    optional_resource_id=resource_id,
                )
            )
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "Failed to clean up SpiceDB relationships for %s:%s: %s",
            resource_type,
            resource_id,
            exc,
        )


async def delete_subject_relationships(
    client: AsyncClient | None,
    subject_type: str,
    subject_id: str,
    subject_relation: str = "",
) -> None:
    """Best-effort cleanup of SpiceDB relationships referencing a deleted subject."""
    if client is None:
        return
    try:
        await client.DeleteRelationships(
            DeleteRelationshipsRequest(
                relationship_filter=RelationshipFilter(
                    optional_subject_filter=SubjectFilter(
                        subject_type=subject_type,
                        optional_subject_id=subject_id,
                        optional_relation=subject_relation,
                    )
                )
            )
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "Failed to clean up SpiceDB relationships for %s:%s: %s",
            subject_type,
            subject_id,
            exc,
        )


SPICEDB_SAFE_EXTERNAL_ID = re.compile(r"^[A-Za-z0-9_|\-=+]{1,100}$")


def to_external_spicedb_subject_id(identifier: str) -> str:
    """Convert any external user identifier into a deterministic SpiceDB-safe object_id."""
    if SPICEDB_SAFE_EXTERNAL_ID.fullmatch(identifier):
        return f"ext/{identifier}"
    digest = hashlib.sha256(identifier.encode("utf-8")).hexdigest()[:32]
    return f"ext/sha256/{digest}"


def data_permission_slot_id(target_type: str, target_id: str, action_id: str) -> str:
    """Deterministic SpiceDB object_id for a (node, action) permission slot."""
    return f"{target_type}/{target_id}/{action_id}"


async def touch_relationships_batch(
    client: AsyncClient | None,
    tuples: list[tuple[str, str, str, str, str, str]],
) -> None:
    """Batch upsert SpiceDB relationship tuples (best-effort).

    Each tuple is (resource_type, resource_id, relation, subject_type, subject_id, subject_rel).
    """
    if client is None or not tuples:
        return
    try:
        updates = [
            RelationshipUpdate(
                operation=RelationshipUpdate.Operation.OPERATION_TOUCH,
                relationship=Relationship(
                    resource=ObjectReference(object_type=res_type, object_id=res_id),
                    relation=relation,
                    subject=SubjectReference(
                        object=ObjectReference(object_type=subj_type, object_id=subj_id),
                        optional_relation=subj_rel,
                    ),
                ),
            )
            for res_type, res_id, relation, subj_type, subj_id, subj_rel in tuples
        ]
        await client.WriteRelationships(WriteRelationshipsRequest(updates=updates))
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to batch write %d SpiceDB relationships: %s", len(tuples), exc)


async def check_bulk_resource_permissions(
    client: AsyncClient | None,
    resource_type: str,
    resource_ids: list[str],
    permission: str,
    user_id: str,
    subject_type: str = "user",
) -> dict[str, bool] | None:
    """Evaluate a permission for a subject across multiple resources via SpiceDB."""
    if client is None:
        return None
    if not resource_ids:
        return {}

    subject = SubjectReference(
        object=ObjectReference(object_type=subject_type, object_id=user_id),
    )
    items = [
        CheckBulkPermissionsRequestItem(
            resource=ObjectReference(object_type=resource_type, object_id=resource_id),
            permission=permission,
            subject=subject,
        )
        for resource_id in resource_ids
    ]

    response = await client.CheckBulkPermissions(
        CheckBulkPermissionsRequest(
            consistency=Consistency(fully_consistent=True),
            items=items,
        )
    )

    decisions: dict[str, bool] = {}
    for pair in response.pairs:
        res_id = pair.request.resource.object_id
        decisions[res_id] = (
            pair.item.permissionship == CheckPermissionResponse.PERMISSIONSHIP_HAS_PERMISSION
        )
    return decisions


async def lookup_allowed_data_permissions(
    client: AsyncClient | None,
    subject_id: str,
    subject_type: str = "user",
) -> set[str] | None:
    """Return all data_permission slot IDs where the subject has `allowed` via SpiceDB."""
    if client is None:
        return None

    stream = client.LookupResources(
        LookupResourcesRequest(
            consistency=Consistency(fully_consistent=True),
            resource_object_type="data_permission",
            permission="allowed",
            subject=SubjectReference(
                object=ObjectReference(object_type=subject_type, object_id=subject_id),
            ),
        )
    )
    return {item.resource_object_id async for item in stream}


async def check_bulk_action_permissions(
    client: AsyncClient | None,
    action_ids: list[str],
    user_id: str,
) -> dict[str, bool] | None:
    """Evaluate app_action#allowed for a user across multiple actions via SpiceDB."""
    return await check_bulk_resource_permissions(
        client=client,
        resource_type="app_action",
        resource_ids=action_ids,
        permission="allowed",
        user_id=user_id,
    )
