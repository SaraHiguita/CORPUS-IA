"""Test fixtures. Tests run against the real MySQL test database (corpus_ai_test),
never SQLite, so they exercise the same engine, constraints and triggers."""

from __future__ import annotations

import os

os.environ["USE_TEST_DATABASE"] = "true"
os.environ["ENVIRONMENT"] = "test"
import tempfile  # noqa: E402

# Encrypted originals go to a throwaway folder, never to the real storage.
os.environ["STORAGE_DIR"] = tempfile.mkdtemp(prefix="corpus-test-storage-")
os.environ["BACKUP_DIR"] = tempfile.mkdtemp(prefix="corpus-test-backups-")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core.config import get_settings  # noqa: E402

get_settings.cache_clear()

from app.core.ratelimit import limiter  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.db.session import get_sessionmaker, make_engine  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import Membership, User  # noqa: E402
from app.repositories import identity as repo  # noqa: E402
from app.services import organizations  # noqa: E402

PASSWORD = "Clave-Segura-2026!"
TABLES = ["membership_roles", "role_permissions", "refresh_tokens", "mfa_recovery_codes", "user_sessions",
          "memberships", "roles", "permissions", "departments", "users", "organizations",
          "audit_logs", "security_events", "chat_messages", "conversations", "org_ai_settings", "ai_usage",
          "knowledge_base_documents", "knowledge_bases", "document_chunks", "documents", "analyses", "indicators", "dataset_rows", "datasets",
          "agent_approvals", "agent_steps", "agent_executions", "agents",
          "meeting_jobs", "meeting_documents", "meeting_reports", "meeting_items", "meeting_segments",
          "meeting_files", "meeting_consents", "meeting_participants", "meeting_access", "meetings",
          "meeting_policies", "meeting_imports", "connector_oauth_states", "meeting_connections",
          "meeting_connectors", "incident_entries", "security_incidents", "privacy_requests", "backup_records"]

_migrator = make_engine("migrator", get_settings().mysql_test_database)


def pytest_configure(config):
    config.addinivalue_line("markers", "nodb: the test never reaches the database (skips the table cleanup)")


@pytest.fixture(autouse=True)
def clean_db(request):
    assert get_settings().active_database.endswith("_test"), "refusing to run tests on a non-test database"
    if request.node.get_closest_marker("nodb"):
        # Requests rejected before reaching the database (no session / no CSRF): skip the slow TRUNCATE.
        limiter.reset()
        yield
        return
    # TRUNCATE (migrator account) bypasses the append-only triggers, which is fine for test isolation.
    with _migrator.begin() as conn:
        conn.execute(text("SET FOREIGN_KEY_CHECKS=0"))
        for t in TABLES:
            conn.execute(text(f"TRUNCATE TABLE {t}"))
        conn.execute(text("SET FOREIGN_KEY_CHECKS=1"))
    limiter.reset()
    from app.services import llm
    llm.set_provider(None)
    yield
    llm.set_provider(None)


@pytest.fixture
def db():
    s = get_sessionmaker()()
    try:
        yield s
    finally:
        s.close()


@pytest.fixture
def app():
    return create_app()


def new_client(app) -> TestClient:
    c = TestClient(app, base_url="https://testserver")
    c.get("/api/auth/csrf")
    c.headers["X-CSRF-Token"] = c.cookies.get("corpus_csrf")
    return c


@pytest.fixture
def client(app):
    return new_client(app)


def make_org(db, slug: str, name: str | None = None):
    org = organizations.create_organization(db, name or slug.title(), slug)
    db.commit()
    return org


def make_user(db, org, email: str, roles: list[str], *, password: str = PASSWORD, full_name: str = "Ana Prueba",
              must_change: bool = False, status: str = "active") -> Membership:
    user = repo.get_user_by_email(db, email)
    if user is None:
        user = User(email=email, full_name=full_name, password_hash=hash_password(password),
                    must_change_password=must_change)
        db.add(user)
        db.flush()
    m = Membership(organization_id=org.id, user_id=user.id, status=status,
                   roles=repo.get_roles_by_keys(db, org.id, roles))
    db.add(m)
    db.commit()
    return m


def login(client: TestClient, email: str, password: str = PASSWORD):
    return client.post("/api/auth/login", json={"email": email, "password": password})


@pytest.fixture
def two_orgs(db):
    """Org A (owner + admin + member) and org B (owner), used by isolation tests."""
    a = make_org(db, "empresa-a")
    b = make_org(db, "empresa-b")
    return {
        "a": a, "b": b,
        "a_owner": make_user(db, a, "owner@a.co", ["owner"], full_name="Olga Owner"),
        "a_admin": make_user(db, a, "admin@a.co", ["admin"], full_name="Adan Admin"),
        "a_member": make_user(db, a, "member@a.co", ["member"], full_name="Mario Member"),
        "b_owner": make_user(db, b, "owner@b.co", ["owner"], full_name="Berta Owner"),
    }
