from datetime import datetime, timezone
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from app.database import Base


def utc_now():
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(120), nullable=False)
    email = Column(String(255), unique=True, index=True, nullable=False)
    password_hash = Column(String(255), nullable=False)
    role = Column(String(20), nullable=False, default="fan")  # "fan" or "admin"
    created_at = Column(DateTime(timezone=True), default=utc_now)


class Match(Base):
    __tablename__ = "matches"

    id = Column(String(64), primary_key=True, index=True)  # e.g., "demo"
    team_a = Column(String(64), nullable=False, default="IND")
    team_b = Column(String(64), nullable=False, default="AUS")
    status = Column(String(32), nullable=False, default="live")  # live | innings_break | finished
    current_innings = Column(Integer, nullable=False, default=1)
    created_at = Column(DateTime(timezone=True), default=utc_now)


class Ball(Base):
    __tablename__ = "balls"
    __table_args__ = (UniqueConstraint("match_id", "seq", name="uq_match_seq"),)

    id = Column(Integer, primary_key=True, index=True)
    match_id = Column(String(64), ForeignKey("matches.id"), index=True, nullable=False)
    seq = Column(Integer, nullable=False, index=True)
    innings = Column(Integer, nullable=False)
    over_num = Column(Integer, nullable=False)       # 1-indexed over number
    ball_in_over = Column(Integer, nullable=False)   # 1..6 for legal deliveries
    is_legal = Column(Boolean, nullable=False, default=True)
    batter = Column(String(100), nullable=False)
    bowler = Column(String(100), nullable=False)
    runs_batter = Column(Integer, nullable=False, default=0)
    runs_extras = Column(Integer, nullable=False, default=0)
    extra_type = Column(String(20), nullable=False, default="none")  # none|wide|noball|bye|legbye
    is_wicket = Column(Boolean, nullable=False, default=False)
    wicket_type = Column(String(50), nullable=True)
    commentary = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utc_now)


class Prediction(Base):
    __tablename__ = "predictions"
    __table_args__ = (
        UniqueConstraint(
            "match_id", "user_id", "innings", "over_num", name="uq_user_over_prediction"
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    match_id = Column(String(64), ForeignKey("matches.id"), index=True, nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), index=True, nullable=False)
    innings = Column(Integer, nullable=False)
    over_num = Column(Integer, nullable=False)
    bucket = Column(String(10), nullable=False)  # "0-5" | "6-10" | "11+"
    points = Column(Integer, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utc_now)


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id = Column(Integer, primary_key=True, index=True)
    match_id = Column(String(64), ForeignKey("matches.id"), index=True, nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    user_name = Column(String(120), nullable=False)
    text = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utc_now)