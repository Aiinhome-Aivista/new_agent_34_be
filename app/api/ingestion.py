import json
import logging
from flask import Blueprint, request, jsonify, Response, stream_with_context, current_app
from app.models.governance import AppUser
from app.services.ingest_service import IngestService, AutoTriggerScheduler

logger = logging.getLogger("fraud_agent.api.ingestion")
ingestion_bp = Blueprint("ingestion", __name__)


def _resolve_request_user():
    """Resolves authenticated AppUser (id, display_name, role) from Bearer token or headers."""
    auth_header = request.headers.get("Authorization", "")
    user_id = None
    if auth_header.startswith("Bearer bearer-token-"):
        user_id = auth_header.replace("Bearer bearer-token-", "").strip()

    if not user_id:
        user_id = (
            request.headers.get("X-User-Id")
            or request.form.get("user_id")
            or request.args.get("user_id")
            or ""
        ).strip() or None

    if not user_id:
        return None, None, None

    user = AppUser.query.filter_by(id=user_id).first()
    if user:
        return user.id, user.display_name, user.role
    return user_id, None, None


@ingestion_bp.route("/jobs", methods=["POST"])
def start_batch_job():
    """
    Accepts multipart Excel (.xlsx) or CSV (.csv) file upload, creates a persisted
    BatchIngestionJob, and executes ingestion in a detached background thread so
    processing continues even if the user logs out or closes the browser.
    """
    if "file" not in request.files:
        return jsonify({"error": "Bad Request", "message": "No file part in multipart request"}), 400

    uploaded_file = request.files["file"]
    if not uploaded_file.filename:
        return jsonify({"error": "Bad Request", "message": "No file selected"}), 400

    filename = uploaded_file.filename
    auto_investigate = request.form.get("auto_investigate", "true").lower() == "true"
    user_id, user_name, _ = _resolve_request_user()

    try:
        content = uploaded_file.read()
        app_obj = current_app._get_current_object()
        job = IngestService.start_background_job(
            app=app_obj,
            file_content=content,
            filename=filename,
            auto_investigate=auto_investigate,
            created_by_user_id=user_id,
            created_by_name=user_name,
        )
        return jsonify(job), 202
    except ValueError as ve:
        return jsonify({"error": "Validation Error", "message": str(ve)}), 422
    except Exception as e:
        logger.error(f"Error starting background batch job for {filename}: {e}")
        return jsonify({"error": "Internal Server Error", "message": str(e)}), 500


@ingestion_bp.route("/jobs", methods=["GET"])
def list_batch_jobs():
    """Lists recent batch ingestion jobs scoped to the current user (or all for supervisors/admins)."""
    user_id, _, role = _resolve_request_user()
    source_type = request.args.get("source_type", "MANUAL_UPLOAD").upper()
    requested_scope = request.args.get("scope", "mine").lower()
    limit = int(request.args.get("limit", 15))

    can_view_all = role in ("ADMIN", "SUPERVISOR", "AUDITOR")
    scope = "all" if (requested_scope == "all" and can_view_all) else "mine"

    jobs = IngestService.list_jobs(
        user_id=user_id,
        source_type=source_type,
        scope=scope,
        limit=limit,
    )
    return jsonify({"items": jobs, "scope": scope, "source_type": source_type}), 200


@ingestion_bp.route("/jobs/active", methods=["GET"])
def get_active_or_latest_job():
    """
    Returns the user's currently running batch job if one exists, otherwise
    their most recent batch job including hydrated triggered cases.
    """
    user_id, _, role = _resolve_request_user()
    source_type = request.args.get("source_type", "MANUAL_UPLOAD").upper()
    requested_scope = request.args.get("scope", "mine").lower()

    can_view_all = role in ("ADMIN", "SUPERVISOR", "AUDITOR")
    scope = "all" if (requested_scope == "all" and can_view_all) else "mine"

    job = IngestService.get_active_or_latest_job(
        user_id=user_id,
        source_type=source_type,
        scope=scope,
    )
    return jsonify({"job": job}), 200


@ingestion_bp.route("/jobs/<job_id>", methods=["GET"])
def get_batch_job_details(job_id):
    """Returns full job progress and triggered investigation cases for a given job_id."""
    user_id, _, role = _resolve_request_user()
    job = IngestService.get_job_details(job_id)
    if not job:
        return jsonify({"error": "Not Found", "message": f"Batch job {job_id} not found"}), 404

    if job.get("source_type") == "MANUAL_UPLOAD" and job.get("created_by_user_id"):
        can_view_all = role in ("ADMIN", "SUPERVISOR", "AUDITOR")
        if not can_view_all and (not user_id or job.get("created_by_user_id") != user_id):
            return jsonify({"error": "Forbidden", "message": "Access denied to another user's batch job"}), 403

    return jsonify(job), 200

@ingestion_bp.route("/upload", methods=["POST"])
@ingestion_bp.route("/upload-stream", methods=["POST"])
def upload_batch_file():
    """
    Accepts multipart Excel (.xlsx) or CSV (.csv) file upload.
    Parses transactions, updates MySQL source domain tables, and triggers fraud investigations.
    Supports real-time SSE event streaming when stream=true or when calling /upload-stream.
    """
    if "file" not in request.files:
        return jsonify({"error": "Bad Request", "message": "No file part in multipart request"}), 400

    uploaded_file = request.files["file"]
    if not uploaded_file.filename:
        return jsonify({"error": "Bad Request", "message": "No file selected"}), 400

    filename = uploaded_file.filename
    auto_investigate = request.form.get("auto_investigate", "true").lower() == "true"
    stream_mode = (
        request.path.endswith("/upload-stream") or
        request.args.get("stream", "false").lower() == "true" or
        "text/event-stream" in request.headers.get("Accept", "")
    )

    try:
        content = uploaded_file.read()
        if stream_mode:
            def generate():
                for step in IngestService.parse_and_ingest_stream(content, filename, auto_investigate=auto_investigate):
                    yield f"data: {json.dumps(step)}\n\n"

            return Response(
                stream_with_context(generate()),
                mimetype="text/event-stream",
                headers={
                    "Cache-Control": "no-cache",
                    "X-Accel-Buffering": "no",
                    "Connection": "keep-alive",
                    "Access-Control-Allow-Origin": "*"
                }
            )

        res = IngestService.parse_and_ingest(content, filename, auto_investigate=auto_investigate)
        return jsonify(res), 200
    except ValueError as ve:
        return jsonify({"error": "Validation Error", "message": str(ve)}), 422
    except Exception as e:
        logger.error(f"Error ingesting file {filename}: {e}")
        return jsonify({"error": "Internal Server Error", "message": str(e)}), 500

@ingestion_bp.route("/template", methods=["GET"])
def download_sample_template():
    """Returns downloadable sample CSV template with realistic fraud and normal user scenarios."""
    csv_data = IngestService.generate_sample_csv()
    return Response(
        csv_data,
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=fraud_transactions_sample_template.csv"}
    )

@ingestion_bp.route("/status", methods=["GET"])
def get_poller_status():
    """Returns background auto-trigger poller status, interval, and metrics."""
    status = AutoTriggerScheduler.get_status()
    return jsonify(status), 200
