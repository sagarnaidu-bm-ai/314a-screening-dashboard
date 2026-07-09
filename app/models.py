from sqlalchemy import Column, String, Integer, DateTime, Text, Float
from datetime import datetime, timezone
from app.database import Base


class UploadBatch(Base):
    __tablename__ = "upload_batches"

    id = Column(Integer, primary_key=True, autoincrement=True)
    filename = Column(String, nullable=False)
    uploaded_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    record_count = Column(Integer, default=0)
    notes = Column(Text, nullable=True)


class Subject(Base):
    """Master 314a subject list — accumulates across all uploads."""
    __tablename__ = "subjects"

    id = Column(Integer, primary_key=True, autoincrement=True)
    batch_id = Column(Integer, nullable=False)
    tracking_number = Column(String, nullable=True)
    last_name = Column(String, nullable=True)
    first_name = Column(String, nullable=True)
    middle_name = Column(String, nullable=True)
    suffix = Column(String, nullable=True)
    alias_last_name = Column(String, nullable=True)
    alias_first_name = Column(String, nullable=True)
    alias_middle_name = Column(String, nullable=True)
    alias_suffix = Column(String, nullable=True)
    number = Column(String, nullable=True)
    number_type = Column(String, nullable=True)
    dob = Column(String, nullable=True)
    street = Column(String, nullable=True)
    city = Column(String, nullable=True)
    state = Column(String, nullable=True)
    zip = Column(String, nullable=True)
    country = Column(String, nullable=True)
    phone = Column(String, nullable=True)
    electronic_address = Column(String, nullable=True)
    electronic_address_type = Column(String, nullable=True)


class ScreeningResult(Base):
    __tablename__ = "screening_results"

    id = Column(Integer, primary_key=True, autoincrement=True)
    screening_run_id = Column(String, nullable=False)
    run_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    # 314a subject info
    subject_id = Column(Integer, nullable=False)
    tracking_number = Column(String, nullable=True)
    subject_first_name = Column(String, nullable=True)
    subject_last_name = Column(String, nullable=True)
    subject_dob = Column(String, nullable=True)
    subject_number = Column(String, nullable=True)
    subject_number_type = Column(String, nullable=True)
    # matched user info
    bright_uid = Column(String, nullable=False)
    user_first_name = Column(String, nullable=True)
    user_last_name = Column(String, nullable=True)
    user_dob = Column(String, nullable=True)
    user_ssn_last4 = Column(String, nullable=True)
    user_email = Column(String, nullable=True)
    user_phone = Column(String, nullable=True)
    # batch info
    batch_id = Column(Integer, nullable=True)
    batch_filename = Column(String, nullable=True)
    # match detail
    match_tier = Column(String, nullable=False)  # "Tier 1" or "Tier 2"
    match_type = Column(String, nullable=False)  # e.g. "SSN/TIN", "Full Name + DOB"
    match_details = Column(Text, nullable=True)
    # review status
    review_status = Column(String, nullable=True)  # "true_positive", "false_positive", or NULL (pending)
    reviewed_at = Column(DateTime, nullable=True)
    reviewed_by = Column(String, nullable=True)
    review_notes = Column(Text, nullable=True)


class ReviewedPair(Base):
    """Stores subject-user pairs already reviewed as false positive.
    These pairs are excluded from future screening runs."""
    __tablename__ = "reviewed_pairs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    subject_id = Column(Integer, nullable=False)
    bright_uid = Column(String, nullable=False)
    review_status = Column(String, nullable=False)  # "false_positive" or "true_positive"
    reviewed_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    reviewed_by = Column(String, nullable=True)
    review_notes = Column(Text, nullable=True)
