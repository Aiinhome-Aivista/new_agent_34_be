import io
import sys
import time
from pathlib import Path
from unittest.mock import patch

import pytest
from flask import Flask

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.extensions import db
from app.api.ingestion import ingestion_bp
from app.models.batch_ingestion import BatchIngestionJob, BatchIngestionItem, ensure_batch_ingestion_tables
from app.models.governance import AppUser
from app.models.investigation import InvestigationCase


@pytest.fixture
def test_app():
    app = Flask(__name__)
    app.config["TESTING"] = True
    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

    db.init_app(app)
    app.register_blueprint(ingestion_bp, url_prefix="/api/v1/ingest")

    with app.app_context():
        db.create_all()
        ensure_batch_ingestion_tables()

        inv1 = AppUser(
            id="user-inv-1",
            identity_subject="SUB_INV_1",
            display_name="Investigator One",
            email="inv1@fraudops.ai",
            role="SENIOR_INVESTIGATOR",
            status="ACTIVE",
        )
        inv2 = AppUser(
            id="user-inv-2",
            identity_subject="SUB_INV_2",
            display_name="Investigator Two",
            email="inv2@fraudops.ai",
            role="INVESTIGATOR",
            status="ACTIVE",
        )
        admin = AppUser(
            id="user-admin-1",
            identity_subject="SUB_ADMIN_1",
            display_name="Admin User",
            email="admin@fraudops.ai",
            role="ADMIN",
            status="ACTIVE",
        )
        db.session.add_all([inv1, inv2, admin])
        db.session.commit()

        yield app

        db.session.remove()
        db.drop_all()


def test_background_batch_job_persists_cases_across_logout_login(test_app):
    client = test_app.test_client()
    csv_bytes = (
        b"user_id,user_name,email,reason\n"
        b"USR_MISSING_01,Test User,missing01@example.com,Unregistered test case\n"
    )

    with patch("app.services.knowledgebase.graph_store.GraphStoreService.upsert_node"):
        res = client.post(
            "/api/v1/ingest/jobs",
            data={
                "file": (io.BytesIO(csv_bytes), "investigator_batch.csv"),
                "auto_investigate": "true",
            },
            headers={"Authorization": "Bearer bearer-token-user-inv-1"},
            content_type="multipart/form-data",
        )

    assert res.status_code == 202
    payload = res.get_json()
    job_id = payload["job_id"]
    assert payload["filename"] == "investigator_batch.csv"
    assert payload["total_rows"] == 1

    # Poll until background daemon thread completes (simulating logout + re-login)
    final_job = None
    for _ in range(30):
        detail_res = client.get(
            f"/api/v1/ingest/jobs/{job_id}",
            headers={"Authorization": "Bearer bearer-token-user-inv-1"},
        )
        assert detail_res.status_code == 200
        final_job = detail_res.get_json()
        if final_job["status"] in ("COMPLETED", "FAILED", "EMPTY"):
            break
        time.sleep(0.1)

    assert final_job is not None
    assert final_job["status"] == "COMPLETED"
    assert final_job["ingested_count"] == 1
    assert len(final_job["triggered_cases"]) == 1
    assert final_job["triggered_cases"][0]["user_id"] == "USR_MISSING_01"

    # Re-login as same investigator: /jobs/active restores their uploaded CSV & cases
    active_res = client.get(
        "/api/v1/ingest/jobs/active",
        headers={"Authorization": "Bearer bearer-token-user-inv-1"},
    )
    assert active_res.status_code == 200
    active_job = active_res.get_json()["job"]
    assert active_job["id"] == job_id
    assert len(active_job["triggered_cases"]) == 1

    # Another investigator must not see investigator 1's upload
    other_active = client.get(
        "/api/v1/ingest/jobs/active",
        headers={"Authorization": "Bearer bearer-token-user-inv-2"},
    )
    assert other_active.status_code == 200
    assert other_active.get_json()["job"] is None

    other_detail = client.get(
        f"/api/v1/ingest/jobs/{job_id}",
        headers={"Authorization": "Bearer bearer-token-user-inv-2"},
    )
    assert other_detail.status_code == 403

    # Admin with scope=all can view all manual batch jobs
    admin_list = client.get(
        "/api/v1/ingest/jobs?scope=all",
        headers={"Authorization": "Bearer bearer-token-user-admin-1"},
    )
    assert admin_list.status_code == 200
    assert len(admin_list.get_json()["items"]) == 1


def test_stale_processing_jobs_recovered_on_startup(test_app):
    with test_app.app_context():
        stale = BatchIngestionJob(
            id="stale-job-1",
            filename="interrupted.csv",
            source_type="MANUAL_UPLOAD",
            status="PROCESSING",
            total_rows=10,
            processed_rows=4,
            created_by_user_id="user-inv-1",
        )
        db.session.add(stale)
        db.session.commit()

        ensure_batch_ingestion_tables()

        refreshed = db.session.get(BatchIngestionJob, "stale-job-1")
        assert refreshed.status == "FAILED"
        assert "server restart" in refreshed.error_message.lower()
