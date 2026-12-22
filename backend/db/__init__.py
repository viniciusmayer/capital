"""Database factory selecting Google Cloud Firestore or LocalDocumentStore."""

from __future__ import annotations

import logging
import os

from backend.config import Settings, settings
from backend.db.base import DocumentStore
from backend.db.local_store import LocalDocumentStore
from backend.logging_config import log_event

logger = logging.getLogger(__name__)


def create_document_store(cfg: Settings | None = None) -> DocumentStore:
    cfg = cfg or settings
    mode = cfg.db_backend

    if mode == "local":
        log_event(
            logger,
            logging.INFO,
            "db.backend_selected",
            "Using LocalDocumentStore backend",
            backend="local",
        )
        return LocalDocumentStore(cfg.local_data_dir)

    if mode == "firestore":
        from backend.db.firestore_store import FirestoreStore

        log_event(
            logger,
            logging.INFO,
            "db.backend_selected",
            "Using Google Cloud Firestore backend",
            backend="firestore",
            gcp_project=cfg.gcp_project,
            firestore_database=cfg.firestore_database,
        )
        return FirestoreStore(project_id=cfg.gcp_project, database=cfg.firestore_database)

    # Auto mode: use Firestore when google-cloud-firestore is installed AND either
    # FIRESTORE_EMULATOR_HOST, GOOGLE_APPLICATION_CREDENTIALS, or Cloud Run (K_SERVICE) is present.
    has_gcp_signal = bool(
        os.getenv("FIRESTORE_EMULATOR_HOST")
        or os.getenv("GOOGLE_APPLICATION_CREDENTIALS")
        or os.getenv("K_SERVICE")
    )
    if has_gcp_signal:
        try:
            from backend.db.firestore_store import FirestoreStore

            store = FirestoreStore(
                project_id=cfg.gcp_project, database=cfg.firestore_database
            )
            log_event(
                logger,
                logging.INFO,
                "db.backend_selected",
                "Using Google Cloud Firestore backend",
                backend="firestore",
                gcp_project=cfg.gcp_project,
                firestore_database=cfg.firestore_database,
            )
            return store
        except Exception as exc:
            log_event(
                logger,
                logging.WARNING,
                "db.firestore_fallback",
                "Firestore unavailable; falling back to LocalDocumentStore",
                error_type=type(exc).__name__,
            )

    log_event(
        logger,
        logging.INFO,
        "db.backend_selected",
        "Using LocalDocumentStore backend",
        backend="local",
    )
    return LocalDocumentStore(cfg.local_data_dir)
