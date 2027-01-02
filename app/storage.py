from __future__ import annotations

import os
from datetime import datetime, timezone
from sqlalchemy import BigInteger, Boolean, DateTime, Float, Integer, Numeric, String, Text, UniqueConstraint, create_engine, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql+psycopg://", 1)
elif DATABASE_URL.startswith("postgresql://") and "+psycopg" not in DATABASE_URL:
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg://", 1)


class Base(DeclarativeBase):
    pass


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


class PaperTrade(Base):
    __tablename__ = "paper_trades"
    __table_args__ = (UniqueConstraint("run_id", "engine", "symbol", "signal_candle_time", name="uq_paper_signal"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[str] = mapped_column(String(40), index=True)
    engine: Mapped[str] = mapped_column(String(80), index=True)
    symbol: Mapped[str] = mapped_column(String(30), index=True)
    interval: Mapped[str] = mapped_column(String(8))
    direction: Mapped[str] = mapped_column(String(8))
    signal_candle_time: Mapped[int] = mapped_column(BigInteger)
    entry_time: Mapped[int] = mapped_column(BigInteger)
    entry_price: Mapped[float] = mapped_column(Numeric(28, 12))
    stop_price: Mapped[float] = mapped_column(Numeric(28, 12))
    target_price: Mapped[float] = mapped_column(Numeric(28, 12))
    exit_time: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    exit_price: Mapped[float | None] = mapped_column(Numeric(28, 12), nullable=True)
    exit_reason: Mapped[str | None] = mapped_column(String(24), nullable=True)
    gross_return_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    net_return_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(12), default="open", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ScanRecord(Base):
    __tablename__ = "research_scans"
    __table_args__ = (UniqueConstraint("symbol", "interval", "candle_time", name="uq_research_scan"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    symbol: Mapped[str] = mapped_column(String(30), index=True)
    interval: Mapped[str] = mapped_column(String(8))
    candle_time: Mapped[int] = mapped_column(BigInteger)
    calculated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    direction: Mapped[str] = mapped_column(String(8))
    agreement: Mapped[int] = mapped_column(Integer)
    confidence: Mapped[float] = mapped_column(Float)
    engine_results: Mapped[str] = mapped_column(Text)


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
    with _engine.begin() as connection:
        connection.execute(text("ALTER TABLE IF EXISTS candles ALTER COLUMN trade_count DROP NOT NULL"))
    return True


def database_configured() -> bool:
    return _Session is not None


def upsert_candles(candles) -> int:
    if _Session is None:
        return 0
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
                for key, value in candle.as_dict().items():
                    setattr(existing, key, value)
        session.commit()
    return count


def record_scan(symbol: str, interval: str, candle_time: int, direction: str,
                agreement: int, confidence: float, engine_results: str) -> bool:
    if _Session is None:
        return False
    from sqlalchemy import select
    with _Session() as session:
        existing = session.scalar(select(ScanRecord).where(
            ScanRecord.symbol == symbol, ScanRecord.interval == interval,
            ScanRecord.candle_time == candle_time))
        if existing is not None:
            return False
        session.add(ScanRecord(symbol=symbol, interval=interval, candle_time=candle_time,
                               direction=direction, agreement=agreement, confidence=confidence,
                               engine_results=engine_results))
        session.commit()
        return True


def create_paper_trade(**values) -> bool:
    if _Session is None:
        return False
    from sqlalchemy.exc import IntegrityError
    try:
        with _Session() as session:
            session.add(PaperTrade(**values))
            session.commit()
        return True
    except IntegrityError:
        return False


def close_paper_trade(trade_id: int, exit_time: int, exit_price: float,
                      exit_reason: str, gross_return_pct: float, net_return_pct: float) -> bool:
    if _Session is None:
        return False
    from sqlalchemy import select
    with _Session() as session:
        trade = session.scalar(select(PaperTrade).where(PaperTrade.id == trade_id))
        if trade is None or trade.status != "open":
            return False
        trade.exit_time = exit_time
        trade.exit_price = exit_price
        trade.exit_reason = exit_reason
        trade.gross_return_pct = gross_return_pct
        trade.net_return_pct = net_return_pct
        trade.status = "closed"
        trade.closed_at = datetime.now(timezone.utc)
        session.commit()
        return True


def list_paper_trades(run_id: str | None = None, limit: int = 500) -> list[dict]:
    if _Session is None:
        return []
    from sqlalchemy import select
    with _Session() as session:
        query = select(PaperTrade).order_by(PaperTrade.created_at.desc()).limit(limit)
        if run_id:
            query = query.where(PaperTrade.run_id == run_id)
        rows = session.scalars(query).all()
        return [{
            "id": row.id, "run_id": row.run_id, "engine": row.engine, "symbol": row.symbol,
            "interval": row.interval, "direction": row.direction, "signal_candle_time": row.signal_candle_time,
            "entry_time": row.entry_time, "entry_price": float(row.entry_price),
            "stop_price": float(row.stop_price), "target_price": float(row.target_price),
            "exit_time": row.exit_time, "exit_price": float(row.exit_price) if row.exit_price is not None else None,
            "exit_reason": row.exit_reason, "gross_return_pct": row.gross_return_pct,
            "net_return_pct": row.net_return_pct, "status": row.status,
            "created_at": row.created_at.isoformat(),
        } for row in rows]


def get_paper_trade(trade_id: int):
    if _Session is None:
        return None
    from sqlalchemy import select
    with _Session() as session:
        row = session.scalar(select(PaperTrade).where(PaperTrade.id == trade_id))
        if row is None:
            return None
        return {"id": row.id, "run_id": row.run_id, "engine": row.engine, "symbol": row.symbol,
                "interval": row.interval, "direction": row.direction, "entry_price": float(row.entry_price),
                "stop_price": float(row.stop_price), "target_price": float(row.target_price),
                "entry_time": row.entry_time, "status": row.status}


def performance_summary(run_id: str | None = None) -> dict:
    rows = [row for row in list_paper_trades(run_id, 1000) if row["status"] == "closed"]
    returns = [float(row["net_return_pct"]) for row in rows if row["net_return_pct"] is not None]
    grouped = {}
    for row in rows:
        grouped.setdefault(row["engine"], []).append(float(row["net_return_pct"] or 0))
    equity = peak = 1.0
    max_dd = 0.0
    for value in returns:
        equity *= 1 + value / 100
        peak = max(peak, equity)
        max_dd = max(max_dd, (peak-equity)/peak*100)
    wins = sum(value > 0 for value in returns)
    gross_profit = sum(value for value in returns if value > 0)
    gross_loss = abs(sum(value for value in returns if value < 0))
    return {
        "closed_trades": len(returns), "open_trades": sum(r["status"] == "open" for r in list_paper_trades(run_id, 1000)),
        "win_rate_pct": round(wins/len(returns)*100, 2) if returns else None,
        "net_compounded_return_pct": round((equity-1)*100, 3),
        "expectancy_pct": round(sum(returns)/len(returns), 4) if returns else None,
        "profit_factor": round(gross_profit/gross_loss, 3) if gross_loss else None,
        "max_drawdown_pct": round(max_dd, 3),
        "by_engine": {name: {"trades": len(vals), "win_rate_pct": round(sum(v>0 for v in vals)/len(vals)*100, 2),
                             "net_return_pct": round(sum(vals), 3), "expectancy_pct": round(sum(vals)/len(vals), 4)}
                      for name, vals in grouped.items()},
    }
