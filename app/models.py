from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    create_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

from .config import DATABASE_URL, now_local


class Base(DeclarativeBase):
    pass


class Team(Base):
    __tablename__ = "teams"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    manager: Mapped[str] = mapped_column(String(100), default="")
    squad_value: Mapped[float] = mapped_column(Float, default=0.0)  # milyon


class Match(Base):
    __tablename__ = "matches"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    matchday: Mapped[int] = mapped_column(Integer, index=True)
    kickoff: Mapped[datetime] = mapped_column(DateTime, index=True)
    home_id: Mapped[int] = mapped_column(ForeignKey("teams.id"))
    away_id: Mapped[int] = mapped_column(ForeignKey("teams.id"))
    home_goals: Mapped[int | None] = mapped_column(Integer, nullable=True)
    away_goals: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # scheduled | finished | cancelled
    status: Mapped[str] = mapped_column(String(20), default="scheduled")

    home: Mapped[Team] = relationship(foreign_keys=[home_id], lazy="joined")
    away: Mapped[Team] = relationship(foreign_keys=[away_id], lazy="joined")


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(50), unique=True)
    display_name: Mapped[str] = mapped_column(String(100), default="")
    password_hash: Mapped[str] = mapped_column(String(200))
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now_local)
    # Kullanıcının OSM'de yönettiği takım (her takım tek kullanıcıya ait)
    team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id"), nullable=True, unique=True)

    team: Mapped["Team | None"] = relationship(lazy="joined")

    @property
    def name(self) -> str:
        return self.display_name or self.username


class Coupon(Base):
    __tablename__ = "coupons"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    stake: Mapped[int] = mapped_column(Integer)
    total_odds: Mapped[float] = mapped_column(Float)
    # open | won | lost | void
    status: Mapped[str] = mapped_column(String(10), default="open")
    payout: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now_local)
    settled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    user: Mapped[User] = relationship(lazy="joined")
    selections: Mapped[list["Selection"]] = relationship(
        back_populates="coupon", cascade="all, delete-orphan", lazy="selectin"
    )


class Selection(Base):
    __tablename__ = "selections"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    coupon_id: Mapped[int] = mapped_column(ForeignKey("coupons.id"), index=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id"), index=True)
    market: Mapped[str] = mapped_column(String(10))
    pick: Mapped[str] = mapped_column(String(5))
    odds: Mapped[float] = mapped_column(Float)
    # open | won | lost | void
    status: Mapped[str] = mapped_column(String(10), default="open")

    coupon: Mapped[Coupon] = relationship(back_populates="selections")
    match: Mapped[Match] = relationship(lazy="joined")


class Txn(Base):
    """Jeton hareketleri. Bakiye = tüm hareketlerin toplamı."""

    __tablename__ = "txns"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    amount: Mapped[int] = mapped_column(Integer)
    # initial | allowance | bet | payout | refund | adjust
    kind: Mapped[str] = mapped_column(String(20))
    coupon_id: Mapped[int | None] = mapped_column(ForeignKey("coupons.id"), nullable=True, index=True)
    ref: Mapped[str | None] = mapped_column(String(100), unique=True, nullable=True)
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now_local)


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(50), primary_key=True)
    value: Mapped[str] = mapped_column(String(200))


_connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, pool_pre_ping=True, connect_args=_connect_args)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def init_db() -> None:
    Base.metadata.create_all(engine)
    _add_missing_columns()


def _add_missing_columns() -> None:
    """create_all mevcut tabloya kolon eklemez; yeni kolonları burada ekliyoruz."""
    from sqlalchemy import inspect, text

    cols = {c["name"] for c in inspect(engine).get_columns("users")}
    if "team_id" not in cols:
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE users ADD COLUMN team_id INTEGER REFERENCES teams(id)"))
            conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ux_users_team_id ON users (team_id)"))
