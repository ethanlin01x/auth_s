from datetime import UTC, datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.user import User


class GlobalDataAction(Base):
    __tablename__ = "global_data_actions"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )


class DataSource(Base):
    __tablename__ = "data_sources"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(100), unique=True, index=True, nullable=False)
    owner_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="RESTRICT"),
        index=True,
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )

    owner: Mapped["User"] = relationship("User")
    actions: Mapped[list["DataSourceAction"]] = relationship(
        "DataSourceAction",
        back_populates="source",
        cascade="all, delete-orphan",
        order_by="DataSourceAction.name",
    )
    resources: Mapped[list["DataResource"]] = relationship(
        "DataResource",
        back_populates="source",
        cascade="all, delete-orphan",
        order_by="DataResource.name",
    )


class DataSourceAction(Base):
    __tablename__ = "data_source_actions"
    __table_args__ = (
        UniqueConstraint("source_id", "name", name="uq_data_source_actions_source_id_name"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    source_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("data_sources.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )

    source: Mapped[DataSource] = relationship("DataSource", back_populates="actions")


class DataResource(Base):
    __tablename__ = "data_resources"
    __table_args__ = (
        UniqueConstraint("source_id", "name", name="uq_data_resources_source_id_name"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    source_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("data_sources.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )

    source: Mapped[DataSource] = relationship("DataSource", back_populates="resources")
    documents: Mapped[list["DataDocument"]] = relationship(
        "DataDocument",
        back_populates="resource",
        cascade="all, delete-orphan",
        order_by="DataDocument.name",
    )


class DataDocument(Base):
    __tablename__ = "data_documents"
    __table_args__ = (
        UniqueConstraint("resource_id", "name", name="uq_data_documents_resource_id_name"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    resource_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("data_resources.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )

    resource: Mapped[DataResource] = relationship("DataResource", back_populates="documents")


class DataGrant(Base):
    __tablename__ = "data_grants"
    __table_args__ = (
        UniqueConstraint(
            "target_type",
            "target_id",
            "action_id",
            "subject_type",
            "subject_id",
            name="uq_data_grants_tuple",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    source_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("data_sources.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    target_type: Mapped[str] = mapped_column(String(16), nullable=False)
    target_id: Mapped[UUID] = mapped_column(Uuid, index=True, nullable=False)
    action_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("data_source_actions.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    subject_type: Mapped[str] = mapped_column(String(16), nullable=False)
    subject_id: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )

    action: Mapped[DataSourceAction] = relationship("DataSourceAction")
