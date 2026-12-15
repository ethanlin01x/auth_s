import logging

from authzed.api.v1 import AsyncClient
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.data import DataResource, DataSource, DataSourceAction, GlobalDataAction
from app.spicedb.client import data_permission_slot_id, touch_relationships_batch

logger = logging.getLogger(__name__)


async def add_missing_global_actions(
    session: AsyncSession,
    names: list[str],
) -> list[tuple[DataSource, DataSourceAction]]:
    """Add each named system-wide action to every Source that lacks it (caller commits)."""
    sources = (
        await session.scalars(
            select(DataSource).options(
                selectinload(DataSource.actions),
                selectinload(DataSource.resources).selectinload(DataResource.documents),
            )
        )
    ).all()

    added: list[tuple[DataSource, DataSourceAction]] = []
    for src in sources:
        existing_names = {a.name for a in src.actions}
        for name in names:
            if name in existing_names:
                continue
            src_action = DataSourceAction(source_id=src.id, name=name)
            session.add(src_action)
            added.append((src, src_action))
    return added


async def wire_source_action_inheritance(
    spicedb: AsyncClient | None,
    added: list[tuple[DataSource, DataSourceAction]],
) -> None:
    """Write Source > Resource > Document parent edges for newly added Source actions."""
    parent_tuples: list[tuple[str, str, str, str, str, str]] = []
    for src, src_action in added:
        aid = str(src_action.id)
        source_slot = data_permission_slot_id("source", str(src.id), aid)
        for res in src.resources:
            res_slot = data_permission_slot_id("resource", str(res.id), aid)
            parent_tuples.append(
                ("data_permission", res_slot, "parent", "data_permission", source_slot, "")
            )
            for doc in res.documents:
                doc_slot = data_permission_slot_id("document", str(doc.id), aid)
                parent_tuples.append(
                    ("data_permission", doc_slot, "parent", "data_permission", res_slot, "")
                )
    await touch_relationships_batch(spicedb, parent_tuples)


async def sync_global_data_actions(session: AsyncSession, spicedb: AsyncClient | None) -> int:
    """Ensure every Source carries every system-wide action; returns the number added."""
    try:
        names = list((await session.scalars(select(GlobalDataAction.name))).all())
        added = await add_missing_global_actions(session, names)
        if not added:
            return 0
        await session.commit()
    except (SQLAlchemyError, OSError) as exc:
        await session.rollback()
        logger.warning("Skipping global data actions sync: %s", exc)
        return 0

    await wire_source_action_inheritance(spicedb, added)
    logger.info("Backfilled %d missing global data action(s) onto Sources", len(added))
    return len(added)
