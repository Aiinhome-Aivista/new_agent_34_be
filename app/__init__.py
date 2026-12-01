import socket
import logging

# Ensure IPv4 resolution on Windows to avoid IPv6 handshake timeouts on remote APIs
try:
    _orig_getaddrinfo = socket.getaddrinfo
    def _getaddrinfo_ipv4(host, port, family=0, type=0, proto=0, flags=0):
        return _orig_getaddrinfo(host, port, socket.AF_INET, type, proto, flags)
    socket.getaddrinfo = _getaddrinfo_ipv4
except Exception:
    pass
from flask import Flask, jsonify, redirect, request
from app.config import Config
from app.extensions import db, migrate, cors, init_redis

def create_app(config_class=Config):
    """Application factory for Merchant & User Fraud Investigation Agent backend."""
    app = Flask(__name__)
    app.config.from_object(config_class)

    # Configure logging
    logging.basicConfig(
        level=getattr(logging, app.config.get("LOG_LEVEL", "INFO")),
        format="%(asctime)s [%(levelname)s] [%(name)s] %(message)s"
    )

    # Initialize extensions
    db.init_app(app)
    migrate.init_app(app, db)
    cors.init_app(app, resources={r"/api/*": {"origins": "*"}})
    init_redis(app)

    # Register blueprints
    from app.api.health import health_bp
    from app.api.investigations import investigations_bp
    from app.api.dashboard import dashboard_bp
    from app.api.actions import actions_bp
    from app.api.audit import audit_bp
    from app.api.integrations import integrations_bp
    from app.api.auth import auth_bp
    from app.api.admin import admin_bp
    from app.api.ingestion import ingestion_bp
    from app.api.portal import portal_bp
    from app.api.notifications import notifications_bp
    from app.api.microservices import microservices_bp

    app.register_blueprint(health_bp, url_prefix="/api/v1/health")
    app.register_blueprint(investigations_bp, url_prefix="/api/v1/investigations")
    app.register_blueprint(dashboard_bp, url_prefix="/api/v1/dashboard")
    app.register_blueprint(actions_bp, url_prefix="/api/v1/actions")
    app.register_blueprint(audit_bp, url_prefix="/api/v1/audit")
    app.register_blueprint(integrations_bp, url_prefix="/api/v1/integrations")
    app.register_blueprint(auth_bp, url_prefix="/api/v1/auth")
    app.register_blueprint(admin_bp, url_prefix="/api/v1/admin")
    app.register_blueprint(ingestion_bp, url_prefix="/api/v1/ingest")
    app.register_blueprint(portal_bp, url_prefix="/api/v1/portal")
    app.register_blueprint(notifications_bp, url_prefix="/api/v1/notifications")
    app.register_blueprint(microservices_bp, url_prefix="/api/v1/services")

    # Seamless redirect: if a customer clicks an evidence link on the backend port (e.g. :3052),
    # automatically 302 redirect them to the frontend port (:5173) so 404 never occurs!
    @app.route("/evidence-submission")
    @app.route("/evidence-portal")
    def redirect_to_frontend_portal():
        token = request.args.get("token", "")
        frontend_base = getattr(Config, "FRONTEND_BASE_URL", "http://localhost:5173").rstrip("/")
        target_url = f"{frontend_base}/evidence-submission"
        if token:
            target_url += f"?token={token}"
        return redirect(target_url, code=302)

    # Auto-seeder disabled: Database tables are initialized; microservices & configurations are managed directly in DB
    with app.app_context():
        # Phase 1: Knowledgebase schema migration (idempotent — safe to run on every startup)
        try:
            from app.services.knowledgebase.migrate_knowledgebase import migrate_knowledgebase_tables
            migrate_knowledgebase_tables()
        except Exception as kb_err:
            logging.getLogger("fraud_agent.init").warning(f"Knowledgebase migration note: {kb_err}")

        # Ensure batch ingestion tracking tables exist & recover stale jobs on startup
        try:
            from app.models.batch_ingestion import ensure_batch_ingestion_tables
            ensure_batch_ingestion_tables()
        except Exception as batch_err:
            logging.getLogger("fraud_agent.init").warning(f"Batch ingestion migration note: {batch_err}")

        try:
            from app.services.ingest_service import AutoTriggerScheduler
            AutoTriggerScheduler.start(app)
        except Exception as poller_err:
            logging.getLogger("fraud_agent.init").warning(f"Auto-trigger scheduler note: {poller_err}")

    # Global Error Handlers
    @app.errorhandler(404)
    def not_found(e):
        return jsonify({"error": "Not Found", "message": "The requested endpoint does not exist."}), 404

    @app.errorhandler(405)
    def method_not_allowed(e):
        return jsonify({"error": "Method Not Allowed", "message": "HTTP method not supported on this endpoint."}), 405

    @app.errorhandler(500)
    def internal_error(e):
        return jsonify({"error": "Internal Server Error", "message": "An unexpected server error occurred."}), 500

    return app
