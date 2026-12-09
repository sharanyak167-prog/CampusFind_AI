from datetime import datetime, timezone
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from app.database import Base


def utcnow():
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    full_name = Column(String(120), nullable=False)
    usn_or_id = Column(String(40), nullable=False, unique=True, index=True)
    email = Column(String(160), nullable=False, unique=True, index=True)
    role = Column(String(20), nullable=False, default="student")  # student | faculty | admin
    department = Column(String(80), nullable=True)
    phone = Column(String(20), nullable=True)
    password_hash = Column(String(255), nullable=False)
    created_at = Column(DateTime, nullable=False, default=utcnow)

    reports = relationship("ItemReport", back_populates="user", cascade="all, delete-orphan")
    claims = relationship("ClaimVerification", back_populates="claimant", cascade="all, delete-orphan")
    notifications = relationship("Notification", back_populates="user", cascade="all, delete-orphan")


class ItemReport(Base):
    __tablename__ = "item_reports"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    report_type = Column(String(10), nullable=False, index=True)  # lost | found
    title = Column(String(160), nullable=False)
    category = Column(String(60), nullable=False, index=True)
    description = Column(Text, nullable=False)
    location = Column(String(120), nullable=False, index=True)
    incident_date = Column(DateTime, nullable=False)
    image_path = Column(String(255), nullable=True)
    verification_hint = Column(String(255), nullable=True)
    status = Column(String(20), nullable=False, default="open", index=True)  # open | matched | claim_pending | resolved
    text_embedding = Column(JSON, nullable=True)
    image_embedding = Column(JSON, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)
    updated_at = Column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    user = relationship("User", back_populates="reports")


class MatchRecord(Base):
    __tablename__ = "match_records"
    __table_args__ = (UniqueConstraint("lost_item_id", "found_item_id", name="uq_lost_found"),)

    id = Column(Integer, primary_key=True, index=True)
    lost_item_id = Column(Integer, ForeignKey("item_reports.id", ondelete="CASCADE"), nullable=False)
    found_item_id = Column(Integer, ForeignKey("item_reports.id", ondelete="CASCADE"), nullable=False)
    text_score = Column(Float, nullable=False, default=0.0)
    image_score = Column(Float, nullable=False, default=0.0)
    location_score = Column(Float, nullable=False, default=0.0)
    date_score = Column(Float, nullable=False, default=0.0)
    overall_score = Column(Float, nullable=False, default=0.0)
    status = Column(String(20), nullable=False, default="suggested")  # suggested | dismissed | claimed | resolved
    created_at = Column(DateTime, nullable=False, default=utcnow)

    lost_item = relationship("ItemReport", foreign_keys=[lost_item_id])
    found_item = relationship("ItemReport", foreign_keys=[found_item_id])


class ClaimVerification(Base):
    __tablename__ = "claim_verifications"

    id = Column(Integer, primary_key=True, index=True)
    match_id = Column(Integer, ForeignKey("match_records.id", ondelete="SET NULL"), nullable=True)
    lost_item_id = Column(Integer, ForeignKey("item_reports.id", ondelete="SET NULL"), nullable=True)
    found_item_id = Column(Integer, ForeignKey("item_reports.id", ondelete="CASCADE"), nullable=False)
    claimant_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    proof_description = Column(Text, nullable=False)
    contact_info = Column(String(120), nullable=True)
    status = Column(String(20), nullable=False, default="pending")  # pending | approved | rejected
    reviewer_notes = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)
    reviewed_at = Column(DateTime, nullable=True)

    claimant = relationship("User", back_populates="claims")
    found_item = relationship("ItemReport", foreign_keys=[found_item_id])
    lost_item = relationship("ItemReport", foreign_keys=[lost_item_id])


class Notification(Base):
    __tablename__ = "notifications"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    title = Column(String(160), nullable=False)
    message = Column(Text, nullable=False)
    related_item_id = Column(Integer, nullable=True)
    is_read = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, nullable=False, default=utcnow)

    user = relationship("User", back_populates="notifications")
