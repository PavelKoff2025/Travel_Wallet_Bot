from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, create_engine, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

DB_URL = "sqlite:///travel_wallet.db"
engine = create_engine(DB_URL, future=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


class Base(DeclarativeBase):
    pass


class Trip(Base):
    __tablename__ = "trips"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    home_country: Mapped[str] = mapped_column(String, nullable=False)
    dest_country: Mapped[str] = mapped_column(String, nullable=False)
    home_currency: Mapped[str] = mapped_column(String, nullable=False)
    dest_currency: Mapped[str] = mapped_column(String, nullable=False)
    rate: Mapped[float] = mapped_column(Float, nullable=False)
    rate_source: Mapped[str] = mapped_column(String, nullable=False)
    balance_home: Mapped[float] = mapped_column(Float, nullable=False)
    balance_dest: Mapped[float] = mapped_column(Float, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)


class Expense(Base):
    __tablename__ = "expenses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True)
    trip_id: Mapped[int] = mapped_column(ForeignKey("trips.id"), index=True)
    amount_dest: Mapped[float] = mapped_column(Float, nullable=False)
    amount_home: Mapped[float] = mapped_column(Float, nullable=False)
    category: Mapped[str] = mapped_column(String, nullable=False, default="Другое")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)


def init_db() -> None:
    Base.metadata.create_all(bind=engine)
    with engine.begin() as connection:
        column_names = [row[1] for row in connection.execute(text("PRAGMA table_info(expenses)"))]
        if "category" not in column_names:
            connection.execute(
                text("ALTER TABLE expenses ADD COLUMN category TEXT NOT NULL DEFAULT 'Другое'")
            )
