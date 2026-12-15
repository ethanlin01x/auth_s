import logging

import grpc
from authzed.api.v1 import (
    AsyncClient,
    CheckBulkPermissionsRequest,
    CheckBulkPermissionsRequestItem,
    CheckPermissionResponse,
    Consistency,
    DeleteRelationshipsRequest,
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
from grpcutil import bearer_token_credentials, insecure_bearer_token_credentials

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)


def create_spicedb_client(settings: Settings | None = None) -> AsyncClient:
    cfg = settings or get_settings()
    credentials = (
        insecure_bearer_token_credentials(cfg.spicedb_preshared_key)
        if cfg.spicedb_insecure
        else bearer_token_credentials(cfg.spicedb_preshared_key)
    )
    return AsyncClient(cfg.spicedb_endpoint, credentials)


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


async def check_bulk_action_permissions(
    client: AsyncClient | None,
    action_ids: list[str],
    user_id: str,
) -> dict[str, bool] | None:
    """Evaluate app_action#allowed for a user across multiple actions via SpiceDB."""
    if client is None:
        return None
    if not action_ids:
        return {}

    subject = SubjectReference(
        object=ObjectReference(object_type="user", object_id=user_id),
    )
    items = [
        CheckBulkPermissionsRequestItem(
            resource=ObjectReference(object_type="app_action", object_id=action_id),
            permission="allowed",
            subject=subject,
        )
        for action_id in action_ids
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
