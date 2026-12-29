"""Database tables (SQLAlchemy 2): documents and their extractions. Migrations: Alembic, in
storage/migrations. Design: docs/STAGE_1_6_DESIGN.md, data model."""

from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

STATUSES = ("queued", "running", "succeeded", "rejected", "failed")


class Base(DeclarativeBase):
    pass


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    sha256: Mapped[str] = mapped_column(String(64), unique=True)
    media_type: Mapped[str] = mapped_column(String(32))  # sniffed from the bytes
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    original_name: Mapped[str | None] = mapped_column(String(255))  # display only
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    extractions: Mapped[list[Extraction]] = relationship(back_populates="document")


class Extraction(Base):
    __tablename__ = "extractions"
    __table_args__ = (
        UniqueConstraint(
            "document_id", "config_sha256", "part", name="uq_extraction_document_config_part"
        ),
        CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'rejected', 'failed')",
            name="ck_extraction_status",
        ),
        # Migration 0009 (audit F-01): a reviewed row keeps a finished machine result.
        CheckConstraint(
            "review_status IS NULL OR (status = 'succeeded' AND result IS NOT NULL)",
            name="ck_extraction_reviewed_has_result",
        ),
        # Migration 0010 (ADR-0076): "does anything use this image?".
        Index("ix_extractions_page_image_sha256", "page_image_sha256"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    config_sha256: Mapped[str] = mapped_column(String(64))  # the fingerprint's hash
    # ADR-0069 (migration 0007): the fingerprint record that produced the result.
    fingerprint: Mapped[dict | None] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(16), default="queued")
    action: Mapped[str | None] = mapped_column(String(16))  # accept | human_review | retake_photo
    result: Mapped[dict | None] = mapped_column(JSONB)
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_message: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, default=0)  # runs, including crashed ones
    page_image_sha256: Mapped[str | None] = mapped_column(String(64))  # the boxes' page (PNG)
    # Human review (Stage 4.1, migration 0003): `version` for optimistic locking; `reviewed` holds
    # the reviewer's values per field, next to (never over) the machine's `result`.
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    review_status: Mapped[str | None] = mapped_column(String(16))  # pending|approved|rejected
    reviewed: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    # Line-item review and kept values of discrepancies (migration 0008, ADR-0072).
    reviewed_items: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    resolved_discrepancies: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    # Stage 6.1 (migration 0004): one part of its file, and the pages (1-based) it covers.
    part: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    parts: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    page_from: Mapped[int | None] = mapped_column(Integer)
    page_to: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    started_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    document: Mapped[Document] = relationship(back_populates="extractions")


class ReviewEvent(Base):
    """The audit trail: append-only (a trigger refuses UPDATE and DELETE, migration 0003)."""

    __tablename__ = "review_events"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    extraction_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    document_sha256: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    reviewer: Mapped[str] = mapped_column(String(100))
    action: Mapped[str] = mapped_column(String(32))  # confirm_field | correct_field | approve ...
    field: Mapped[str | None] = mapped_column(String(64))  # 32 before migration 0008
    old_value: Mapped[str | None] = mapped_column(Text)
    new_value: Mapped[str | None] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text)
    machine_value: Mapped[str | None] = mapped_column(Text)  # the machine's original (0008)
    version: Mapped[int | None] = mapped_column(Integer)  # the extraction's version after it


ROLES = ("reviewer", "admin")


class User(Base):
    """A person who signs in (Stage 6.4, docs/DEPLOYMENT_DESIGN.md). The password is stored only as
    an Argon2id hash; `failed_logins` and `locked_until` throttle guessing."""

    __tablename__ = "users"
    __table_args__ = (CheckConstraint("role IN ('reviewer', 'admin')", name="ck_user_role"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    username: Mapped[str] = mapped_column(String(64), unique=True)  # stored lower case
    password_hash: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(String(16))
    disabled: Mapped[bool] = mapped_column(default=False)
    failed_logins: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class LoginSession(Base):
    """A signed-in browser. Only the SHA-256 of the cookie's token is stored: the database alone
    cannot be used to sign in."""

    __tablename__ = "sessions"

    token_sha256: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
