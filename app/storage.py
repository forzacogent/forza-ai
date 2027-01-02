from __future__ import annotations
import os
from datetime import datetime, timezone
from sqlalchemy import BigInteger, Boolean, DateTime, Integer, Numeric, String, UniqueConstraint, create_engine, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql+psycopg://", 1)
elif DATABASE_URL.startswith("postgresql://") and "+psycopg" not in DATABASE_URL:
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg://", 1)

class Base(DeclarativeBase): pass

class CandleRecord(Base):
    __tablename__ = "candles"
    __table_args__ = (UniqueConstraint("symbol", "interval", "open_time", name="uq_candle_identity"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    symbol: Mapped[str] = mapped_column(String(30), index=True)
    interval: Mapped[str] = mapped_column(String(8), index=True)
    open_time: Mapped[int] = mapped_column(BigInteger)
    close_time: Mapped[int] = mapped_column(BigInteger)
    open: Mapped[float] = mapped_column(Numeric(28, 12))
    high: Mapped[float] = mapped_column(Numeric(28, 12))
    low: Mapped[float] = mapped_column(Numeric(28, 12))
    close: Mapped[float] = mapped_column(Numeric(28, 12))
    volume: Mapped[float] = mapped_column(Numeric(36, 12))
    quote_volume: Mapped[float] = mapped_column(Numeric(36, 12))
    trade_count: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    is_closed: Mapped[bool] = mapped_column(Boolean, default=False)
    source: Mapped[str] = mapped_column(String(40), default="okx_usdt_swap")
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

_engine = None
_Session = None
def configure_database(url: str | None = None) -> bool:
    global _engine, _Session
    target = (url if url is not None else DATABASE_URL).strip()
    if not target:
        _engine = _Session = None
        return False
    _engine = create_engine(target, pool_pre_ping=True, pool_recycle=300)
    _Session = sessionmaker(bind=_engine, expire_on_commit=False)
    Base.metadata.create_all(_engine)
    # Existing installations created trade_count as NOT NULL. OKX does not
    # publish per-candle trade counts in this payload, so NULL is the honest value.
    with _engine.begin() as connection:
        connection.execute(text("ALTER TABLE IF EXISTS candles ALTER COLUMN trade_count DROP NOT NULL"))
    return True

def database_configured() -> bool: return _Session is not None

def upsert_candles(candles) -> int:
    if _Session is None: return 0
    from sqlalchemy import select
    count = 0
    with _Session() as session:
        for candle in candles:
            existing = session.scalar(select(CandleRecord).where(
                CandleRecord.symbol == candle.symbol,
                CandleRecord.interval == candle.interval,
                CandleRecord.open_time == candle.open_time))
            if existing is None:
                session.add(CandleRecord(**candle.as_dict()))
                count += 1
            else:
                for key, value in candle.as_dict().items(): setattr(existing, key, value)
        session.commit()
    return count
