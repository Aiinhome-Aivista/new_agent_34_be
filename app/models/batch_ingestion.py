from datetime import datetime, timezone
import uuid
from sqlalchemy import (
    Column, String, Integer, TIMESTAMP, Boolean, JSON, Text, ForeignKey, Index
)
from sqlalchemy.orm import relationship
from app.extensions import db


def utc_now():
    return datetime.now(timezone.utc)


def to_utc_iso(dt):
    if not dt:
        return None
    iso = dt.isoformat()
    if not iso.endswith("Z") and not ("+" in iso[10:] or "-" in iso[10:]):
        return iso + "Z"
    return iso


def generate_uuid():
    return str(uuid.uuid4())


class BatchIngestionJob(db.Model):
    """Persistent tracking record for manual and auto-polled batch ingestion runs."""
    __tablename__ = "batch_ingestion_jobs"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    filename = Column(String(255), nullable=False)
    source_type = Column(String(30), nullable=False, default="MANUAL_UPLOAD")  # 'MANUAL_UPLOAD' | 'AUTO_POLLER'
    status = Column(String(30), nullable=False, default="PENDING")  # 'PENDING' | 'PROCESSING' | 'COMPLETED' | 'FAILED' | 'EMPTY'
    auto_investigate = Column(Boolean, nullable=False, default=True)

    total_rows = Column(Integer, nullable=False, default=0)
    processed_rows = Column(Integer, nullable=False, default=0)
    ingested_count = Column(Integer, nullable=False, default=0)
    failed_count = Column(Integer, nullable=False, default=0)
    progress_percent = Column(Integer, nullable=False, default=0)

    current_item_id = Column(String(150), nullable=True)
    status_message = Column(String(500), nullable=True)
    error_message = Column(Text, nullable=True)

    created_by_user_id = Column(String(36), nullable=True, index=True)
    created_by_name = Column(String(100), nullable=True)

    started_at = Column(TIMESTAMP, nullable=True)
    completed_at = Column(TIMESTAMP, nullable=True)
    created_at = Column(TIMESTAMP, default=utc_now, nullable=False)
    updated_at = Column(TIMESTAMP, default=utc_now, onupdate=utc_now, nullable=False)

    items = relationship(
        "BatchIngestionItem",
        back_populates="job",
        cascade="all, delete-orphan",
        order_by="BatchIngestionItem.row_number.asc()"
    )

    __table_args__ = (
        Index("idx_batch_jobs_user_created", "created_by_user_id", "source_type", "created_at"),
        Index("idx_batch_jobs_status_source", "status", "source_type"),
    )

    def to_dict(self, include_items: bool = False):
        data = {
            "id": self.id,
            "job_id": self.id,
            "filename": self.filename,
            "source_type": self.source_type,
            "status": self.status,
            "auto_investigate": self.auto_investigate,
            "total_rows": self.total_rows,
            "processed_rows": self.processed_rows,
            "current": self.processed_rows,
            "total": self.total_rows,
            "ingested_count": self.ingested_count,
            "ingested": self.ingested_count,
            "failed_count": self.failed_count,
            "progress_percent": self.progress_percent,
            "percent": self.progress_percent,
            "current_item_id": self.current_item_id,
            "message": self.status_message or "",
            "status_message": self.status_message or "",
            "error_message": self.error_message,
            "created_by_user_id": self.created_by_user_id,
            "created_by_name": self.created_by_name,
            "started_at": to_utc_iso(self.started_at),
            "completed_at": to_utc_iso(self.completed_at),
            "created_at": to_utc_iso(self.created_at),
            "updated_at": to_utc_iso(self.updated_at),
        }
        if include_items:
            triggered_cases = []
            errors = []
            for item in self.items:
                summary = item.resolve_case_summary()
                if summary:
                    triggered_cases.append(summary)
                elif item.status == "FAILED" and item.error_message:
                    errors.append({
                        "row_number": item.row_number,
                        "user_id": item.user_id_input,
                        "email": item.email_input,
                        "error": item.error_message,
                    })
            data["triggered_cases"] = triggered_cases
            data["errors"] = errors
        return data


class BatchIngestionItem(db.Model):
    """Per-row tracking item linking a batch ingestion job to its created InvestigationCase."""
    __tablename__ = "batch_ingestion_items"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    job_id = Column(String(36), ForeignKey("batch_ingestion_jobs.id"), nullable=False, index=True)
    row_number = Column(Integer, nullable=False)
    user_id_input = Column(String(150), nullable=True)
    email_input = Column(String(255), nullable=True)
    case_id = Column(String(36), ForeignKey("investigation_cases.id"), nullable=True, index=True)
    status = Column(String(30), nullable=False, default="SUCCESS")  # 'SUCCESS' | 'FAILED' | 'SKIPPED'
    error_message = Column(String(500), nullable=True)
    case_summary_json = Column(JSON, nullable=True)
    created_at = Column(TIMESTAMP, default=utc_now, nullable=False)

    job = relationship("BatchIngestionJob", back_populates="items")
    case = relationship("InvestigationCase")

    __table_args__ = (
        Index("idx_batch_items_job_row", "job_id", "row_number"),
    )

    def resolve_case_summary(self):
        """Returns case summary enriched with latest InvestigationCase & Recommendation status."""
        if not self.case_summary_json and not self.case_id:
            return None

        summary = dict(self.case_summary_json) if self.case_summary_json else {
            "case_id": self.case_id,
            "transaction_id": "N/A",
            "user_id": self.user_id_input or self.email_input or "UNKNOWN",
            "user_name": self.user_id_input or self.email_input or "UNKNOWN",
            "email": self.email_input or "Not Provided",
            "status": "RECEIVED",
            "priority": "MEDIUM",
            "assessment": "PENDING",
            "recommendation": "PENDING",
            "explanation": "Investigation queued",
            "created_at": to_utc_iso(self.created_at),
            "orders_count": 0,
            "payments_count": 0,
            "chargebacks_count": 0,
            "is_provisioned": False,
            "user_exists": True,
        }

        if self.case:
            summary["case_id"] = self.case.id
            summary["status"] = self.case.status
            summary["priority"] = self.case.priority
            if self.case.recommendations:
                latest_rec = self.case.recommendations[-1]
                summary["assessment"] = latest_rec.assessment
                summary["recommendation"] = latest_rec.recommendation_type
                summary["explanation"] = latest_rec.explanation

        return summary


def ensure_batch_ingestion_tables():
    """Idempotently creates batch ingestion tables and marks stale interrupted jobs as FAILED."""
    BatchIngestionJob.__table__.create(bind=db.engine, checkfirst=True)
    BatchIngestionItem.__table__.create(bind=db.engine, checkfirst=True)

    # Recover any jobs that were mid-flight when the server process restarted
    stale_jobs = BatchIngestionJob.query.filter(
        BatchIngestionJob.status.in_(["PENDING", "PROCESSING"])
    ).all()
    if stale_jobs:
        now = utc_now()
        for job in stale_jobs:
            job.status = "FAILED"
            job.completed_at = now
            job.error_message = "Batch ingestion was interrupted by server restart."
            job.status_message = (
                f"Interrupted at {job.processed_rows}/{job.total_rows} records due to server restart."
            )
        db.session.commit()

