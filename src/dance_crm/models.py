from datetime import UTC, datetime, time

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Time,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from dance_crm.database import Base


def utc_now() -> datetime:
    return datetime.now(UTC)


class CreatedAtMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class MutableTimestampMixin(CreatedAtMixin):
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )


class Group(MutableTimestampMixin, Base):
    __tablename__ = "groups"
    __table_args__ = (
        CheckConstraint("length(trim(name)) > 0", name="ck_groups_name"),
        CheckConstraint(
            "default_duration_minutes IN (60, 120)", name="ck_groups_duration"
        ),
        Index("ix_groups_name_id", "name", "id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    default_duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    trainers: Mapped[list["User"]] = relationship(
        secondary="group_trainers", lazy="selectin", order_by="User.id"
    )
    schedule_slots: Mapped[list["GroupScheduleSlot"]] = relationship(
        lazy="selectin",
        order_by="GroupScheduleSlot.weekday, GroupScheduleSlot.start_time",
        cascade="all, delete-orphan",
    )


class GroupScheduleSlot(MutableTimestampMixin, Base):
    __tablename__ = "group_schedule_slots"
    __table_args__ = (
        UniqueConstraint(
            "group_id",
            "weekday",
            "start_time",
            name="uq_schedule_slots_group_weekday_time",
        ),
        CheckConstraint("weekday BETWEEN 1 AND 7", name="ck_schedule_slots_weekday"),
        CheckConstraint(
            "duration_minutes IN (60, 120)", name="ck_schedule_slots_duration"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    group_id: Mapped[int] = mapped_column(
        ForeignKey("groups.id", ondelete="CASCADE"), nullable=False
    )
    weekday: Mapped[int] = mapped_column(Integer, nullable=False)
    start_time: Mapped[time] = mapped_column(Time, nullable=False)
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)


class User(MutableTimestampMixin, Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("length(trim(username)) > 0", name="ck_users_username"),
        CheckConstraint("length(trim(full_name)) > 0", name="ck_users_full_name"),
        CheckConstraint("role IN ('manager', 'trainer')", name="ck_users_role"),
        Index("ix_users_role_active_name", "role", "is_active", "full_name", "id"),
        Index("ix_users_email_id", "email", "id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    email: Mapped[str | None] = mapped_column(String(255), unique=True, nullable=True)
    password_hash: Mapped[str] = mapped_column(String(512), nullable=False)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class GroupTrainer(CreatedAtMixin, Base):
    __tablename__ = "group_trainers"
    __table_args__ = (
        Index("ix_group_trainers_trainer_group", "trainer_id", "group_id"),
    )

    group_id: Mapped[int] = mapped_column(
        ForeignKey("groups.id", ondelete="CASCADE"), primary_key=True
    )
    trainer_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), primary_key=True
    )


class AuthSession(CreatedAtMixin, Base):
    __tablename__ = "auth_sessions"
    __table_args__ = (
        Index("ix_auth_sessions_token_hash", "token_hash", unique=True),
        Index("ix_auth_sessions_user_id", "user_id"),
        Index("ix_auth_sessions_expires_at", "expires_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class Client(MutableTimestampMixin, Base):
    __tablename__ = "clients"
    __table_args__ = (
        CheckConstraint("length(trim(full_name)) > 0", name="ck_clients_full_name"),
        CheckConstraint("status IN ('active', 'inactive')", name="ck_clients_status"),
        Index("ix_clients_status_name_id", "status", "full_name", "id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    contact_info: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="active", nullable=False)
    balance_minutes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    groups: Mapped[list["Group"]] = relationship(
        secondary="client_groups", lazy="selectin", order_by="Group.id"
    )


class ClientGroup(CreatedAtMixin, Base):
    __tablename__ = "client_groups"
    __table_args__ = (Index("ix_client_groups_client_group", "client_id", "group_id"),)

    group_id: Mapped[int] = mapped_column(
        ForeignKey("groups.id", ondelete="CASCADE"), primary_key=True
    )
    client_id: Mapped[int] = mapped_column(
        ForeignKey("clients.id", ondelete="CASCADE"), primary_key=True
    )


class Tariff(MutableTimestampMixin, Base):
    __tablename__ = "tariffs"
    __table_args__ = (
        CheckConstraint("length(trim(name)) > 0", name="ck_tariffs_name"),
        CheckConstraint("minutes BETWEEN 60 AND 60000", name="ck_tariffs_minutes"),
        CheckConstraint(
            "price_minor BETWEEN 0 AND 1000000000", name="ck_tariffs_price"
        ),
        CheckConstraint("validity_days BETWEEN 1 AND 3650", name="ck_tariffs_validity"),
        Index("ix_tariffs_name_id", "name", "id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    price_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    validity_days: Mapped[int] = mapped_column(Integer, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
