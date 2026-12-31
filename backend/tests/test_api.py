"""Pytest suite for backend API, auth lockout, isolation, PDF blocking, and Docker sandbox."""

import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

# Ensure backend modules are importable when pytest runs from repo root or backend/
BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main  # noqa: E402
from auth import hash_password  # noqa: E402
from backup import create_backup  # noqa: E402
from database import Base, get_db  # noqa: E402
from models import Experiment, User  # noqa: E402
from seed import seed_experiments, seed_users  # noqa: E402


@pytest.fixture()
def client(tmp_path):
    """Provide a TestClient backed by a fresh temporary SQLite database."""
    db_file = tmp_path / "test_lab.db"
    test_engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)

    Base.metadata.create_all(bind=test_engine)
    db = TestingSessionLocal()
    try:
        seed_users(db)  # Seeds FAC001 / faculty123
        seed_experiments(db)  # Seeds Exp 1 and Exp 2 (no experiment_date initially)
        db.add_all(
            [
                User(
                    name="Student One",
                    reg_no="24091A0501",
                    password_hash=hash_password("student123"),
                    role="student",
                ),
                User(
                    name="Student Two",
                    reg_no="24091A0502",
                    password_hash=hash_password("student123"),
                    role="student",
                ),
            ]
        )
        db.commit()
    finally:
        db.close()

    def override_get_db():
        session = TestingSessionLocal()
        try:
            yield session
        finally:
            session.close()

    main._reset_login_lockouts()
    main.app.dependency_overrides[get_db] = override_get_db
    orig_engine, orig_session_local = main.engine, main.SessionLocal
    main.engine = test_engine
    main.SessionLocal = TestingSessionLocal
    try:
        with TestClient(main.app) as test_client:
            # Expose db_file & session factory for backup / direct inspection
            test_client.test_db_file = db_file  # type: ignore[attr-defined]
            test_client.test_session_local = TestingSessionLocal  # type: ignore[attr-defined]
            yield test_client
    finally:
        main.app.dependency_overrides.clear()
        main.engine = orig_engine
        main.SessionLocal = orig_session_local
        main._reset_login_lockouts()
        test_engine.dispose()


def _auth_header(client: TestClient, reg_no: str, password: str) -> dict[str, str]:
    resp = client.post("/login", json={"reg_no": reg_no, "password": password})
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


# --- Login & Lockout ---


def test_login_and_me(client: TestClient):
    fac_headers = _auth_header(client, "FAC001", "faculty123")
    me_fac = client.get("/me", headers=fac_headers)
    assert me_fac.status_code == 200
    assert me_fac.json()["reg_no"] == "FAC001"
    assert me_fac.json()["role"] == "faculty"

    stu_headers = _auth_header(client, "24091A0501", "student123")
    me_stu = client.get("/me", headers=stu_headers)
    assert me_stu.status_code == 200
    assert me_stu.json()["reg_no"] == "24091A0501"
    assert me_stu.json()["role"] == "student"

    bad = client.post("/login", json={"reg_no": "24091A0501", "password": "wrong"})
    assert bad.status_code == 401
    assert "detail" in bad.json()

    # Public /register must remain disabled
    reg = client.post(
        "/register",
        json={"name": "Nope", "reg_no": "FAKE01", "password": "password1", "role": "faculty"},
    )
    assert reg.status_code == 404


def test_login_lockout_after_five_wrong_passwords(client: TestClient, monkeypatch):
    fake_now = [1_000_000.0]
    monkeypatch.setattr(main.time, "time", lambda: fake_now[0])

    # 5 wrong passwords for Student One lock only that reg_no
    for _ in range(5):
        r = client.post("/login", json={"reg_no": "24091A0501", "password": "wrong"})
        assert r.status_code == 401
        assert "detail" in r.json()

    # 6th attempt even with the correct password is locked
    locked = client.post("/login", json={"reg_no": "24091A0501", "password": "student123"})
    assert locked.status_code == 429
    assert "locked" in locked.json()["detail"].lower()

    # Other accounts are unaffected
    other = client.post("/login", json={"reg_no": "24091A0502", "password": "student123"})
    assert other.status_code == 200

    # Still locked just before 5 minutes
    fake_now[0] += 299.0
    still_locked = client.post("/login", json={"reg_no": "24091A0501", "password": "student123"})
    assert still_locked.status_code == 429

    # Unlocked after 5 minutes
    fake_now[0] += 2.0
    unlocked = client.post("/login", json={"reg_no": "24091A0501", "password": "student123"})
    assert unlocked.status_code == 200
    assert "access_token" in unlocked.json()


def test_login_success_resets_failed_count(client: TestClient):
    for _ in range(4):
        assert client.post("/login", json={"reg_no": "24091A0501", "password": "bad"}).status_code == 401

    assert client.post("/login", json={"reg_no": "24091A0501", "password": "student123"}).status_code == 200

    # Counter was reset, so 4 more failures do not lock yet
    for _ in range(4):
        assert client.post("/login", json={"reg_no": "24091A0501", "password": "bad"}).status_code == 401
    assert client.post("/login", json={"reg_no": "24091A0501", "password": "student123"}).status_code == 200


# --- Role Checks ---


def test_role_enforcement(client: TestClient):
    assert client.get("/me").status_code in (401, 403)
    assert client.get("/experiments").status_code in (401, 403)
    assert client.get("/submissions").status_code in (401, 403)
    assert client.get("/record/pdf").status_code in (401, 403)
    assert client.post("/run", json={"language": "python", "code": "print(1)"}).status_code in (401, 403)

    info = _assign_student_to_faculty(client, "24091A0501", "FAC001")
    adm = _auth_header(client, "ADMIN001", "admin123")
    exp_id = client.get("/experiments", headers=adm).json()[0]["id"]
    _scope_experiment(client, exp_id, info["lab"]["id"], info["batch"]["id"])

    stu = _auth_header(client, "24091A0501", "student123")
    fac = _auth_header(client, "FAC001", "faculty123")

    # Student blocked from faculty endpoints
    assert (
        client.post(
            "/experiments",
            headers=stu,
            json={
                "number": 10,
                "title": "Blocked",
                "aim": "a",
                "description": "d",
                "algorithm": "alg",
                "experiment_date": "2026-07-01",
                "lab_id": info["lab"]["id"],
                "batch_id": info["batch"]["id"],
            },
        ).status_code
        == 403
    )
    assert (
        client.patch(f"/experiments/{exp_id}", headers=stu, json={"experiment_date": "2026-07-01"}).status_code
        == 403
    )
    assert client.get("/submissions", headers=stu).status_code == 403
    assert (
        client.patch("/submissions/1/review", headers=stu, json={"status": "approved", "comment": "no"}).status_code
        == 403
    )

    # Faculty blocked from student endpoints
    assert (
        client.post(f"/experiments/{exp_id}/submit", headers=fac, json={"code": "print(1)", "result": "ok"}).status_code
        == 403
    )
    assert client.get("/record/pdf", headers=fac).status_code == 403


# --- Isolation & Full Review Flow ---


def _scope_experiment(client: TestClient, exp_id: int, lab_id: int, batch_id: int) -> dict:
    """Assign an experiment to a (lab_id, batch_id) pair using the admin scope endpoint."""
    adm = _auth_header(client, "ADMIN001", "admin123")
    resp = client.patch(
        f"/admin/experiments/{exp_id}/scope",
        headers=adm,
        json={"lab_id": lab_id, "batch_id": batch_id},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _assign_student_to_faculty(
    client: TestClient,
    student_reg_no: str,
    faculty_reg_no: str = "FAC001",
    lab_code: str = "CS301",
    batch_name: str = "CSE-A",
) -> dict:
    """Ensure a lab, batch, faculty assignment, and student enrollment exist."""
    adm = _auth_header(client, "ADMIN001", "admin123")
    users = client.get("/admin/users", headers=adm).json()
    fac = next(u for u in users if u["reg_no"] == faculty_reg_no)
    stu = next(u for u in users if u["reg_no"] == student_reg_no)

    labs = client.get("/admin/labs", headers=adm).json()
    lab = next((l for l in labs if l["code"] == lab_code), None)
    if lab is None:
        lab = client.post(
            "/admin/labs",
            headers=adm,
            json={
                "code": lab_code,
                "name": f"Lab {lab_code}",
                "branch": "CSE",
                "year": "III",
                "semester": "I",
                "academic_year": "2026-27",
            },
        ).json()

    batches = client.get("/admin/batches", headers=adm).json()
    batch = next((b for b in batches if b["name"] == batch_name), None)
    if batch is None:
        batch = client.post(
            "/admin/batches",
            headers=adm,
            json={
                "name": batch_name,
                "branch": "CSE",
                "year": "III",
                "semester": "I",
                "academic_year": "2026-27",
            },
        ).json()

    assignments = client.get(
        f"/admin/assignments?faculty_id={fac['id']}&lab_id={lab['id']}&batch_id={batch['id']}",
        headers=adm,
    ).json()
    if not assignments:
        client.post(
            "/admin/assignments",
            headers=adm,
            json={"faculty_id": fac["id"], "lab_id": lab["id"], "batch_id": batch["id"]},
        )

    enrollment = client.post(
        "/admin/enrollments",
        headers=adm,
        json={"student_id": stu["id"], "batch_id": batch["id"]},
    ).json()
    return {"lab": lab, "batch": batch, "faculty": fac, "student": stu, "enrollment": enrollment}


def test_student_isolation_and_full_submission_flow(client: TestClient):
    info = _assign_student_to_faculty(client, "24091A0501", "FAC001")
    _assign_student_to_faculty(client, "24091A0502", "FAC001")
    adm = _auth_header(client, "ADMIN001", "admin123")
    exp_id = client.get("/experiments", headers=adm).json()[0]["id"]
    _scope_experiment(client, exp_id, info["lab"]["id"], info["batch"]["id"])

    fac = _auth_header(client, "FAC001", "faculty123")
    stu1 = _auth_header(client, "24091A0501", "student123")
    stu2 = _auth_header(client, "24091A0502", "student123")

    exps = client.get("/experiments", headers=stu1).json()
    assert len(exps) == 1
    assert exps[0]["id"] == exp_id
    assert exps[0]["my_status"] == "not_started"

    # 1. Student 1 submits code (server executes it in Docker)
    sub_resp = client.post(
        f"/experiments/{exp_id}/submit",
        headers=stu1,
        json={"code": "print('FIRST_ATTEMPT')", "result": "First result."},
    )
    assert sub_resp.status_code == 200, sub_resp.text
    sub = sub_resp.json()
    assert sub["status"] == "submitted"
    assert sub["exit_code"] == 0
    assert "FIRST_ATTEMPT" in sub["output"]

    # Student 2 must only see their own (empty) state
    s2_list = client.get("/experiments", headers=stu2).json()
    assert s2_list[0]["my_status"] == "not_started"
    assert s2_list[0]["my_faculty_comment"] == ""
    s2_detail = client.get(f"/experiments/{exp_id}", headers=stu2).json()
    assert s2_detail["my_submission"] is None

    # 2. Faculty sees submission and requests changes with a comment
    fac_subs = client.get(f"/submissions?experiment_id={exp_id}", headers=fac)
    assert fac_subs.status_code == 200
    assert len(fac_subs.json()) == 1
    assert fac_subs.json()[0]["student_reg_no"] == "24091A0501"

    req_changes = client.patch(
        f"/submissions/{sub['id']}/review",
        headers=fac,
        json={"status": "changes_requested", "comment": "Print the final value clearly."},
    )
    assert req_changes.status_code == 200
    assert req_changes.json()["status"] == "changes_requested"
    assert req_changes.json()["faculty_comment"] == "Print the final value clearly."

    # Student 1 sees status and comment; Student 2 still does not
    s1_detail = client.get(f"/experiments/{exp_id}", headers=stu1).json()
    assert s1_detail["my_submission"]["status"] == "changes_requested"
    assert s1_detail["my_submission"]["faculty_comment"] == "Print the final value clearly."
    assert client.get(f"/experiments/{exp_id}", headers=stu2).json()["my_submission"] is None

    # 3. Student 1 resubmits -> server re-runs code and resets review state
    resub_resp = client.post(
        f"/experiments/{exp_id}/submit",
        headers=stu1,
        json={"code": "print('SECOND_ATTEMPT=85.6')", "result": "Updated result."},
    )
    assert resub_resp.status_code == 200, resub_resp.text
    resub = resub_resp.json()
    assert resub["id"] == sub["id"]
    assert resub["status"] == "submitted"
    assert resub["faculty_comment"] == ""
    assert resub["reviewed_at"] is None
    assert "SECOND_ATTEMPT=85.6" in resub["output"]

    # 4. Faculty approves resubmission
    approved = client.patch(
        f"/submissions/{sub['id']}/review",
        headers=fac,
        json={"status": "approved", "comment": "Approved."},
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"
    assert approved.json()["reviewed_at"] is not None

    s1_list = client.get("/experiments", headers=stu1).json()
    assert s1_list[0]["my_status"] == "approved"
    assert s1_list[0]["my_faculty_comment"] == "Approved."

    # 5. Version history preserves both attempts and their respective reviews
    v_sub = client.get(f"/submissions/{sub['id']}/versions", headers=stu1)
    assert v_sub.status_code == 200
    versions = v_sub.json()
    assert len(versions) == 2
    # Returned newest first
    v2, v1 = versions[0], versions[1]
    assert v1["version_number"] == 1
    assert "FIRST_ATTEMPT" in v1["code"]
    assert "FIRST_ATTEMPT" in v1["output"]
    assert v1["result"] == "First result."
    assert v1["status"] == "changes_requested"
    assert v1["faculty_comment"] == "Print the final value clearly."
    assert v1["reviewed_at"] is not None

    assert v2["version_number"] == 2
    assert "SECOND_ATTEMPT=85.6" in v2["code"]
    assert "SECOND_ATTEMPT=85.6" in v2["output"]
    assert v2["result"] == "Updated result."
    assert v2["status"] == "approved"
    assert v2["faculty_comment"] == "Approved."
    assert v2["reviewed_at"] is not None

    # Student 2 cannot view Student 1's submission versions
    assert client.get(f"/submissions/{sub['id']}/versions", headers=stu2).status_code == 403
    assert client.get(f"/experiments/{exp_id}/versions", headers=stu2).json() == []

    # Faculty sees all versions via both endpoints
    assert len(client.get(f"/submissions/{sub['id']}/versions", headers=fac).json()) == 2
    assert len(client.get(f"/experiments/{exp_id}/versions", headers=fac).json()) == 2

    # Record PDF uses the latest approved version (v2, not v1)
    client.patch(f"/experiments/{exp_id}", headers=fac, json={"experiment_date": "2026-07-02"})
    pdf_resp = client.get("/record/pdf", headers=stu1)
    assert pdf_resp.status_code == 200
    import pypdfium2 as pdfium

    pdf_doc = pdfium.PdfDocument(pdf_resp.content)
    exp_pdf_text = "\n".join(pdf_doc[i].get_textpage().get_text_range() for i in range(3, len(pdf_doc)))
    pdf_doc.close()
    assert "SECOND_ATTEMPT=85.6" in exp_pdf_text
    assert "FIRST_ATTEMPT" not in exp_pdf_text


def test_migration_backfills_existing_submissions(tmp_path):
    """Existing submissions created before version history get backfilled as version 1."""
    import sqlite3

    db_file = tmp_path / "legacy.db"
    legacy_engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    LegacySession = sessionmaker(autocommit=False, autoflush=False, bind=legacy_engine)
    Base.metadata.create_all(bind=legacy_engine)
    with sqlite3.connect(str(db_file)) as conn:
        conn.execute("INSERT INTO users (id, name, reg_no, password_hash, role) VALUES (1, 'Fac', 'FAC001', 'h', 'faculty')")
        conn.execute("INSERT INTO users (id, name, reg_no, password_hash, role) VALUES (2, 'Stu', '24091A0501', 'h', 'student')")
        conn.execute(
            "INSERT INTO experiments (id, number, title, aim, description, algorithm, experiment_date, created_by, created_at) "
            "VALUES (1, 1, 'Exp One', 'aim', 'desc', 'alg', '2026-07-02', 1, '2026-07-01 00:00:00')"
        )
        conn.execute(
            "INSERT INTO submissions (id, experiment_id, student_id, code, output, stderr, exit_code, result, status, faculty_comment, submitted_at, reviewed_by, reviewed_at) "
            "VALUES (1, 1, 2, 'print(42)', '42\n', '', 0, 'Got 42', 'approved', 'Nice', '2026-07-02 10:00:00', 1, '2026-07-03 10:00:00')"
        )
        conn.commit()

    orig_engine = main.engine
    main.engine = legacy_engine
    try:
        main._migrate_db()
        main._migrate_db()  # Idempotent: must not duplicate version 1
    finally:
        main.engine = orig_engine
        legacy_engine.dispose()

    with sqlite3.connect(str(db_file)) as conn:
        rows = conn.execute(
            "SELECT submission_id, version_number, code, output, result, status, faculty_comment FROM submission_versions"
        ).fetchall()
    assert rows == [(1, 1, "print(42)", "42\n", "Got 42", "approved", "Nice")]


# --- Record PDF Blocking ---


def test_record_pdf_blocking_and_success(client: TestClient):
    info = _assign_student_to_faculty(client, "24091A0501", "FAC001")
    adm = _auth_header(client, "ADMIN001", "admin123")
    exp_id = client.get("/experiments", headers=adm).json()[0]["id"]
    _scope_experiment(client, exp_id, info["lab"]["id"], info["batch"]["id"])

    fac = _auth_header(client, "FAC001", "faculty123")
    stu = _auth_header(client, "24091A0501", "student123")

    # 0 approved experiments -> 400
    r0 = client.get("/record/pdf", headers=stu)
    assert r0.status_code == 400
    assert "approved" in r0.json()["detail"].lower()

    # Submit and approve Exp 1 while experiment_date is still None
    exps = client.get("/experiments", headers=stu).json()
    exp_id = exps[0]["id"]
    sub = client.post(
        f"/experiments/{exp_id}/submit",
        headers=stu,
        json={"code": "print('ok')", "result": "Done."},
    ).json()
    client.patch(
        f"/submissions/{sub['id']}/review",
        headers=fac,
        json={"status": "approved", "comment": "Good"},
    )

    # Approved experiment missing date -> 400
    r_missing = client.get("/record/pdf", headers=stu)
    assert r_missing.status_code == 400
    assert "date" in r_missing.json()["detail"].lower()
    assert f"Exp {exps[0]['number']}" in r_missing.json()["detail"]

    # Set experiment_date -> 200 PDF
    upd = client.patch(
        f"/experiments/{exp_id}",
        headers=fac,
        json={"experiment_date": "2026-07-02"},
    )
    assert upd.status_code == 200

    r_ok = client.get("/record/pdf", headers=stu)
    assert r_ok.status_code == 200
    assert "application/pdf" in r_ok.headers["content-type"]
    assert r_ok.content.startswith(b"%PDF")


# --- Docker Sandbox ---


def test_sandbox_timeout_and_no_network(client: TestClient):
    stu = _auth_header(client, "24091A0501", "student123")

    # Infinite loop must time out at 15s and clean up its container
    r_timeout = client.post(
        "/run",
        headers=stu,
        json={"language": "python", "code": "print('started')\nwhile True:\n    pass\n"},
    )
    assert r_timeout.status_code == 200
    data = r_timeout.json()
    assert data["exit_code"] == 124
    assert "timed out after 15 seconds" in data["stderr"].lower()

    leftover = subprocess.check_output(
        ["docker", "ps", "-a", "--filter", "name=lab-run-", "--format", "{{.Names}}"],
        text=True,
    ).strip()
    assert leftover == "", f"Leftover sandbox containers: {leftover}"

    # Outbound network access must be blocked inside container
    net_code = (
        "import socket, urllib.request\n"
        "try:\n"
        "    urllib.request.urlopen('http://1.1.1.1', timeout=2)\n"
        "    print('HTTP_OK')\n"
        "except Exception as e:\n"
        "    print('HTTP_BLOCKED:' + type(e).__name__)\n"
        "try:\n"
        "    socket.create_connection(('1.1.1.1', 53), timeout=2)\n"
        "    print('TCP_OK')\n"
        "except Exception as e:\n"
        "    print('TCP_BLOCKED:' + type(e).__name__)\n"
    )
    r_net = client.post("/run", headers=stu, json={"language": "python", "code": net_code})
    assert r_net.status_code == 200
    out = r_net.json()["stdout"]
    assert "HTTP_BLOCKED:" in out and "HTTP_OK" not in out, out
    assert "TCP_BLOCKED:" in out and "TCP_OK" not in out, out


def test_sandbox_ml_libraries_and_model_fit(client: TestClient):
    stu = _auth_header(client, "24091A0501", "student123")
    ml_code = (
        "import os\n"
        "import numpy as np\n"
        "import pandas as pd\n"
        "import matplotlib\n"
        "import matplotlib.pyplot as plt\n"
        "import seaborn as sns\n"
        "from scipy import stats\n"
        "from sklearn.linear_model import LinearRegression\n"
        "print('UID=' + str(os.getuid()))\n"
        "print('BACKEND=' + matplotlib.get_backend())\n"
        "df = pd.DataFrame({'x': [1, 2, 3, 4, 5], 'y': [2, 4, 6, 8, 10]})\n"
        "model = LinearRegression().fit(df[['x']], df['y'])\n"
        "pred = model.predict(pd.DataFrame({'x': [6]}))[0]\n"
        "slope = stats.linregress(df['x'], df['y']).slope\n"
        "fig, ax = plt.subplots()\n"
        "sns.scatterplot(data=df, x='x', y='y', ax=ax)\n"
        "plt.close(fig)\n"
        "print(f'PRED={pred:.1f},SLOPE={slope:.1f}')\n"
        "try:\n"
        "    open('/code/ro_test.txt', 'w').write('x')\n"
        "    print('CODE_WRITABLE')\n"
        "except OSError:\n"
        "    print('CODE_READONLY')\n"
    )
    resp = client.post("/run", headers=stu, json={"language": "python", "code": ml_code})
    assert resp.status_code == 200
    data = resp.json()
    assert data["exit_code"] == 0, data["stderr"]
    out = data["stdout"]
    assert "UID=65534" in out, out
    assert "BACKEND=Agg" in out, out
    assert "PRED=12.0,SLOPE=2.0" in out, out
    assert "CODE_READONLY" in out and "CODE_WRITABLE" not in out, out


def test_sandbox_output_capped_at_100kb(client: TestClient):
    stu = _auth_header(client, "24091A0501", "student123")
    # Print ~500 KB each to stdout and stderr
    flood_code = (
        "import sys\n"
        "chunk = 'A' * 1000\n"
        "for _ in range(500):\n"
        "    print(chunk)\n"
        "    print('B' * 1000, file=sys.stderr)\n"
    )
    resp = client.post("/run", headers=stu, json={"language": "python", "code": flood_code})
    assert resp.status_code == 200
    data = resp.json()
    assert set(data.keys()) == {"stdout", "stderr", "exit_code"}
    assert data["exit_code"] == 0
    assert "output truncated" in data["stdout"].lower()
    assert "output truncated" in data["stderr"].lower()
    # Captured payload stays at 100 KB plus the short truncation note
    assert len(data["stdout"].encode("utf-8")) <= 100 * 1024 + 100
    assert len(data["stderr"].encode("utf-8")) <= 100 * 1024 + 100


# --- Backup helper ---


def test_backup_creates_valid_copy(client: TestClient, tmp_path):
    backup_dir = tmp_path / "backups"
    dest = create_backup(db_path=client.test_db_file, backups_dir=backup_dir)
    assert dest.exists()
    assert dest.parent == backup_dir
    assert dest.stat().st_size > 0
    # Verify backup opens cleanly as SQLite and preserves seeded rows
    import sqlite3

    with sqlite3.connect(str(dest)) as conn:
        user_count = conn.execute("SELECT count(*) FROM users").fetchone()[0]
        exp_count = conn.execute("SELECT count(*) FROM experiments").fetchone()[0]
    assert user_count == 4  # ADMIN001, FAC001, and 2 test students
    assert exp_count == 2


# --- Backend Hardening Milestone 1 Tests ---


def test_docker_unavailable_returns_503_and_saves_no_submission(client: TestClient, monkeypatch):
    import runner

    def fail_docker(timeout=5):
        raise runner.SandboxUnavailableError(
            "Code execution service is unavailable: Docker daemon is not running."
        )

    monkeypatch.setattr(runner, "check_docker_available", fail_docker)

    info = _assign_student_to_faculty(client, "24091A0501", "FAC001")
    adm = _auth_header(client, "ADMIN001", "admin123")
    exp_id = client.get("/experiments", headers=adm).json()[0]["id"]
    _scope_experiment(client, exp_id, info["lab"]["id"], info["batch"]["id"])

    stu = _auth_header(client, "24091A0501", "student123")
    fac = _auth_header(client, "FAC001", "faculty123")

    # /run returns 503 with clear JSON detail
    run_resp = client.post("/run", headers=stu, json={"language": "python", "code": "print(1)"})
    assert run_resp.status_code == 503
    assert "unavailable" in run_resp.json()["detail"].lower()

    # /experiments/{id}/submit returns 503 and creates NO submission or version row
    sub_resp = client.post(
        f"/experiments/{exp_id}/submit",
        headers=stu,
        json={"code": "print('should not save')", "result": "Should not save."},
    )
    assert sub_resp.status_code == 503
    assert "unavailable" in sub_resp.json()["detail"].lower()

    assert client.get(f"/experiments/{exp_id}", headers=stu).json()["my_submission"] is None
    assert client.get(f"/experiments/{exp_id}/versions", headers=stu).json() == []
    assert client.get("/submissions", headers=fac).json() == []


def test_startup_cleanup_only_removes_lab_run_containers(monkeypatch):
    import runner

    removed_names = []

    class FakeResult:
        def __init__(self, returncode, stdout="", stderr=""):
            self.returncode = returncode
            self.stdout = stdout
            self.stderr = stderr

    def fake_run(cmd, *args, **kwargs):
        if cmd[:2] == ["docker", "ps"]:
            # Simulate both abandoned platform containers and unrelated containers
            return FakeResult(
                0,
                stdout="lab-run-abc123\nunrelated-db\n/lab-run-def456\nredis-cache\n",
            )
        if cmd[:3] == ["docker", "rm", "-f"]:
            removed_names.append(cmd[3])
            return FakeResult(0)
        raise AssertionError(f"Unexpected docker command: {cmd}")

    monkeypatch.setattr(runner.subprocess, "run", fake_run)
    count = runner.cleanup_abandoned_containers()
    assert count == 2
    assert removed_names == ["lab-run-abc123", "lab-run-def456"]


def test_sqlite_foreign_keys_and_wal_enabled(client: TestClient):
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError

    session = client.test_session_local()
    try:
        fk_enabled = session.execute(text("PRAGMA foreign_keys")).scalar()
        journal_mode = session.execute(text("PRAGMA journal_mode")).scalar()
        assert fk_enabled == 1
        assert str(journal_mode).lower() == "wal"

        # Inserting a submission referencing a non-existent experiment must fail
        with pytest.raises(IntegrityError):
            session.execute(
                text(
                    "INSERT INTO submissions "
                    "(experiment_id, student_id, code, output, stderr, exit_code, result, status, faculty_comment, submitted_at) "
                    "VALUES (999999, 2, 'print(1)', '', '', 0, 'ok', 'submitted', '', '2026-07-01 00:00:00')"
                )
            )
            session.commit()
        session.rollback()
    finally:
        session.close()


def test_oversized_request_payloads_rejected_with_422(client: TestClient):
    info = _assign_student_to_faculty(client, "24091A0501", "FAC001")
    adm = _auth_header(client, "ADMIN001", "admin123")
    exp_id = client.get("/experiments", headers=adm).json()[0]["id"]
    _scope_experiment(client, exp_id, info["lab"]["id"], info["batch"]["id"])

    stu = _auth_header(client, "24091A0501", "student123")
    fac = _auth_header(client, "FAC001", "faculty123")

    huge_code = "x = 1\n" * 20_000  # 120,000 chars > 100,000 limit
    huge_result = "R" * 20_001

    assert client.post("/run", headers=stu, json={"language": "python", "code": huge_code}).status_code == 422
    assert (
        client.post(
            f"/experiments/{exp_id}/submit",
            headers=stu,
            json={"code": huge_code, "result": "ok"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/experiments/{exp_id}/submit",
            headers=stu,
            json={"code": "print(1)", "result": huge_result},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/experiments",
            headers=fac,
            json={
                "number": 50,
                "title": "Too Large",
                "aim": "A" * 5_001,
                "description": "d",
                "algorithm": "alg",
                "experiment_date": "2026-07-01",
                "lab_id": info["lab"]["id"],
                "batch_id": info["batch"]["id"],
            },
        ).status_code
        == 422
    )


# --- Backend Milestone 2A Tests: Admin & Classroom Management ---


def test_admin_role_permissions(client: TestClient):
    adm = _auth_header(client, "ADMIN001", "admin123")
    fac = _auth_header(client, "FAC001", "faculty123")
    stu = _auth_header(client, "24091A0501", "student123")

    me_adm = client.get("/me", headers=adm)
    assert me_adm.status_code == 200
    assert me_adm.json()["role"] == "admin"

    # Unauthenticated blocked
    assert client.get("/admin/users").status_code in (401, 403)
    assert client.get("/admin/labs").status_code in (401, 403)
    assert client.get("/admin/batches").status_code in (401, 403)
    assert client.get("/admin/assignments").status_code in (401, 403)

    # Students and faculty blocked from admin routes
    for headers in (stu, fac):
        assert client.get("/admin/users", headers=headers).status_code == 403
        assert client.get("/admin/labs", headers=headers).status_code == 403
        assert client.get("/admin/batches", headers=headers).status_code == 403
        assert client.get("/admin/assignments", headers=headers).status_code == 403
        assert (
            client.post(
                "/admin/labs",
                headers=headers,
                json={
                    "code": "CS301",
                    "name": "ML Lab",
                    "branch": "CSE",
                    "year": "III",
                    "semester": "I",
                    "academic_year": "2026-27",
                },
            ).status_code
            == 403
        )

    # Admin can list users by role, and cannot impersonate student/faculty-only routes
    assert len(client.get("/admin/users?role=faculty", headers=adm).json()) == 1
    assert len(client.get("/admin/users?role=student", headers=adm).json()) == 2
    assert client.get("/admin/users?role=invalid", headers=adm).status_code == 400
    assert client.get("/submissions", headers=adm).status_code == 403
    assert client.get("/record/pdf", headers=adm).status_code == 403


def test_admin_labs_and_batches_crud(client: TestClient):
    adm = _auth_header(client, "ADMIN001", "admin123")

    # Labs CRUD
    lab_resp = client.post(
        "/admin/labs",
        headers=adm,
        json={
            "code": "cs301",  # normalized to uppercase
            "name": "Machine Learning Lab",
            "branch": "CSE",
            "year": "III",
            "semester": "I",
            "academic_year": "2026-27",
        },
    )
    assert lab_resp.status_code == 201, lab_resp.text
    lab = lab_resp.json()
    assert lab["code"] == "CS301"
    assert lab["is_active"] is True

    # Duplicate lab code rejected
    dup_lab = client.post(
        "/admin/labs",
        headers=adm,
        json={
            "code": "CS301",
            "name": "Dup",
            "branch": "CSE",
            "year": "III",
            "semester": "I",
            "academic_year": "2026-27",
        },
    )
    assert dup_lab.status_code == 400

    assert len(client.get("/admin/labs", headers=adm).json()) == 1
    assert client.get(f"/admin/labs/{lab['id']}", headers=adm).json()["code"] == "CS301"

    upd_lab = client.patch(
        f"/admin/labs/{lab['id']}",
        headers=adm,
        json={"name": "Applied ML Lab", "is_active": False},
    )
    assert upd_lab.status_code == 200
    assert upd_lab.json()["name"] == "Applied ML Lab"
    assert upd_lab.json()["is_active"] is False
    assert client.get("/admin/labs?active_only=true", headers=adm).json() == []

    # Delete unassigned lab
    assert client.delete(f"/admin/labs/{lab['id']}", headers=adm).status_code == 204
    assert client.get(f"/admin/labs/{lab['id']}", headers=adm).status_code == 404

    # Batches CRUD
    batch_resp = client.post(
        "/admin/batches",
        headers=adm,
        json={
            "name": "CSE-A",
            "branch": "CSE",
            "year": "III",
            "semester": "I",
            "academic_year": "2026-27",
        },
    )
    assert batch_resp.status_code == 201, batch_resp.text
    batch = batch_resp.json()
    assert batch["name"] == "CSE-A"

    # Duplicate batch in same academic year rejected
    assert (
        client.post(
            "/admin/batches",
            headers=adm,
            json={
                "name": "CSE-A",
                "branch": "CSE",
                "year": "III",
                "semester": "I",
                "academic_year": "2026-27",
            },
        ).status_code
        == 400
    )

    upd_batch = client.patch(
        f"/admin/batches/{batch['id']}",
        headers=adm,
        json={"name": "CSE-A1"},
    )
    assert upd_batch.status_code == 200
    assert upd_batch.json()["name"] == "CSE-A1"
    assert client.delete(f"/admin/batches/{batch['id']}", headers=adm).status_code == 204


def test_admin_faculty_assignments_and_invalid_cases(client: TestClient):
    adm = _auth_header(client, "ADMIN001", "admin123")
    users = client.get("/admin/users", headers=adm).json()
    fac_id = next(u["id"] for u in users if u["role"] == "faculty")
    stu_id = next(u["id"] for u in users if u["role"] == "student")
    adm_id = next(u["id"] for u in users if u["role"] == "admin")

    lab = client.post(
        "/admin/labs",
        headers=adm,
        json={
            "code": "CS301",
            "name": "Machine Learning Lab",
            "branch": "CSE",
            "year": "III",
            "semester": "I",
            "academic_year": "2026-27",
        },
    ).json()
    batch = client.post(
        "/admin/batches",
        headers=adm,
        json={
            "name": "CSE-A",
            "branch": "CSE",
            "year": "III",
            "semester": "I",
            "academic_year": "2026-27",
        },
    ).json()

    # Invalid role assignments rejected
    assert (
        client.post(
            "/admin/assignments",
            headers=adm,
            json={"faculty_id": stu_id, "lab_id": lab["id"], "batch_id": batch["id"]},
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/admin/assignments",
            headers=adm,
            json={"faculty_id": adm_id, "lab_id": lab["id"], "batch_id": batch["id"]},
        ).status_code
        == 400
    )

    # Non-existent references rejected with 404
    assert (
        client.post(
            "/admin/assignments",
            headers=adm,
            json={"faculty_id": 99999, "lab_id": lab["id"], "batch_id": batch["id"]},
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/admin/assignments",
            headers=adm,
            json={"faculty_id": fac_id, "lab_id": 99999, "batch_id": batch["id"]},
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/admin/assignments",
            headers=adm,
            json={"faculty_id": fac_id, "lab_id": lab["id"], "batch_id": 99999},
        ).status_code
        == 404
    )

    # Valid assignment succeeds
    a_resp = client.post(
        "/admin/assignments",
        headers=adm,
        json={"faculty_id": fac_id, "lab_id": lab["id"], "batch_id": batch["id"]},
    )
    assert a_resp.status_code == 201, a_resp.text
    assignment = a_resp.json()
    assert assignment["faculty_reg_no"] == "FAC001"
    assert assignment["lab_code"] == "CS301"
    assert assignment["batch_name"] == "CSE-A"

    # Duplicate assignment rejected
    assert (
        client.post(
            "/admin/assignments",
            headers=adm,
            json={"faculty_id": fac_id, "lab_id": lab["id"], "batch_id": batch["id"]},
        ).status_code
        == 400
    )

    # Cannot delete lab or batch while assigned (409 Conflict)
    assert client.delete(f"/admin/labs/{lab['id']}", headers=adm).status_code == 409
    assert client.delete(f"/admin/batches/{batch['id']}", headers=adm).status_code == 409

    # Filtering works
    filtered = client.get(
        f"/admin/assignments?faculty_id={fac_id}&lab_id={lab['id']}&batch_id={batch['id']}&active_only=true",
        headers=adm,
    )
    assert filtered.status_code == 200
    assert len(filtered.json()) == 1

    # Deactivate assignment
    deact = client.patch(
        f"/admin/assignments/{assignment['id']}",
        headers=adm,
        json={"is_active": False},
    )
    assert deact.status_code == 200
    assert deact.json()["is_active"] is False
    assert client.get("/admin/assignments?active_only=true", headers=adm).json() == []

    # Inactive lab cannot receive new assignments
    inactive_lab = client.post(
        "/admin/labs",
        headers=adm,
        json={
            "code": "CS302",
            "name": "Old Lab",
            "branch": "CSE",
            "year": "III",
            "semester": "I",
            "academic_year": "2026-27",
        },
    ).json()
    client.patch(f"/admin/labs/{inactive_lab['id']}", headers=adm, json={"is_active": False})
    assert (
        client.post(
            "/admin/assignments",
            headers=adm,
            json={"faculty_id": fac_id, "lab_id": inactive_lab["id"], "batch_id": batch["id"]},
        ).status_code
        == 400
    )

    # Delete assignment then lab/batch can be deleted
    assert client.delete(f"/admin/assignments/{assignment['id']}", headers=adm).status_code == 204
    assert client.delete(f"/admin/labs/{lab['id']}", headers=adm).status_code == 204
    assert client.delete(f"/admin/batches/{batch['id']}", headers=adm).status_code == 204


def test_migration_adds_admin_role_preserving_existing_users(tmp_path):
    """Legacy `users` CHECK constraint without 'admin' migrates cleanly without losing rows."""
    import sqlite3

    db_file = tmp_path / "legacy_roles.db"
    with sqlite3.connect(str(db_file)) as conn:
        conn.execute(
            """
            CREATE TABLE users (
                id INTEGER PRIMARY KEY,
                name VARCHAR NOT NULL,
                reg_no VARCHAR NOT NULL UNIQUE,
                password_hash VARCHAR NOT NULL,
                role VARCHAR NOT NULL,
                CONSTRAINT ck_users_role CHECK (role IN ('student', 'faculty'))
            )
            """
        )
        conn.execute("INSERT INTO users VALUES (1, 'Dr. A', 'FAC001', 'h', 'faculty')")
        conn.execute("INSERT INTO users VALUES (2, 'Stu A', '24091A0501', 'h', 'student')")
        conn.commit()

    legacy_engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=legacy_engine)
    orig_engine = main.engine
    main.engine = legacy_engine
    try:
        main._migrate_db()
        main._migrate_db()  # Idempotent
    finally:
        main.engine = orig_engine
        legacy_engine.dispose()

    with sqlite3.connect(str(db_file)) as conn:
        # Inserting an admin row must now succeed
        conn.execute(
            "INSERT INTO users (id, name, reg_no, password_hash, role) VALUES (3, 'Admin', 'ADMIN001', 'h', 'admin')"
        )
        conn.commit()
        rows = conn.execute("SELECT id, reg_no, role FROM users ORDER BY id").fetchall()
        assert rows == [(1, "FAC001", "faculty"), (2, "24091A0501", "student"), (3, "ADMIN001", "admin")]
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


# --- Backend Milestone 2B Tests: Student Enrollment & Faculty Access ---


def test_admin_enrollments_crud_and_validation(client: TestClient):
    adm = _auth_header(client, "ADMIN001", "admin123")
    fac = _auth_header(client, "FAC001", "faculty123")
    stu = _auth_header(client, "24091A0501", "student123")

    users = client.get("/admin/users", headers=adm).json()
    fac_id = next(u["id"] for u in users if u["role"] == "faculty")
    stu_id = next(u["id"] for u in users if u["role"] == "student")
    adm_id = next(u["id"] for u in users if u["role"] == "admin")

    batch1 = client.post(
        "/admin/batches",
        headers=adm,
        json={"name": "CSE-A", "branch": "CSE", "year": "III", "semester": "I", "academic_year": "2026-27"},
    ).json()
    batch2 = client.post(
        "/admin/batches",
        headers=adm,
        json={"name": "CSE-B", "branch": "CSE", "year": "III", "semester": "I", "academic_year": "2026-27"},
    ).json()

    # Non-admin blocked
    assert client.get("/admin/enrollments").status_code in (401, 403)
    for headers in (stu, fac):
        assert client.get("/admin/enrollments", headers=headers).status_code == 403
        assert (
            client.post(
                "/admin/enrollments",
                headers=headers,
                json={"student_id": stu_id, "batch_id": batch1["id"]},
            ).status_code
            == 403
        )

    # Invalid roles and missing references rejected
    assert (
        client.post(
            "/admin/enrollments",
            headers=adm,
            json={"student_id": fac_id, "batch_id": batch1["id"]},
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/admin/enrollments",
            headers=adm,
            json={"student_id": adm_id, "batch_id": batch1["id"]},
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/admin/enrollments",
            headers=adm,
            json={"student_id": 99999, "batch_id": batch1["id"]},
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/admin/enrollments",
            headers=adm,
            json={"student_id": stu_id, "batch_id": 99999},
        ).status_code
        == 404
    )

    # Valid enrollment
    enr_resp = client.post(
        "/admin/enrollments",
        headers=adm,
        json={"student_id": stu_id, "batch_id": batch1["id"]},
    )
    assert enr_resp.status_code == 201, enr_resp.text
    enr = enr_resp.json()
    assert enr["student_reg_no"] == "24091A0501"
    assert enr["batch_name"] == "CSE-A"
    assert enr["is_active"] is True

    # Duplicate enrollment rejected
    assert (
        client.post(
            "/admin/enrollments",
            headers=adm,
            json={"student_id": stu_id, "batch_id": batch1["id"]},
        ).status_code
        == 400
    )

    # Batch with enrollment cannot be deleted (409)
    assert client.delete(f"/admin/batches/{batch1['id']}", headers=adm).status_code == 409

    # Filtering & update (move student to CSE-B and deactivate)
    assert len(client.get(f"/admin/enrollments?batch_id={batch1['id']}", headers=adm).json()) == 1
    upd = client.patch(
        f"/admin/enrollments/{enr['id']}",
        headers=adm,
        json={"batch_id": batch2["id"], "is_active": False},
    )
    assert upd.status_code == 200
    assert upd.json()["batch_name"] == "CSE-B"
    assert upd.json()["is_active"] is False
    assert client.get("/admin/enrollments?active_only=true", headers=adm).json() == []

    # Inactive batch cannot accept new enrollment
    client.patch(f"/admin/batches/{batch1['id']}", headers=adm, json={"is_active": False})
    assert (
        client.post(
            "/admin/enrollments",
            headers=adm,
            json={"student_id": stu_id, "batch_id": batch1["id"]},
        ).status_code
        == 400
    )

    # Delete enrollment then batch2 can be deleted
    assert client.delete(f"/admin/enrollments/{enr['id']}", headers=adm).status_code == 204
    assert client.delete(f"/admin/batches/{batch2['id']}", headers=adm).status_code == 204


def test_faculty_cross_batch_isolation_and_record_pdf_access(client: TestClient):
    # Create a second faculty user directly in test DB
    session = client.test_session_local()
    try:
        fac2_user = User(
            name="Faculty Two",
            reg_no="FAC002",
            password_hash=hash_password("faculty123"),
            role="faculty",
        )
        session.add(fac2_user)
        session.commit()
    finally:
        session.close()

    # FAC001 -> CSE-A -> 24091A0501
    info1 = _assign_student_to_faculty(client, "24091A0501", "FAC001", lab_code="CS301", batch_name="CSE-A")
    # FAC002 -> CSE-B -> 24091A0502
    info2 = _assign_student_to_faculty(client, "24091A0502", "FAC002", lab_code="CS301", batch_name="CSE-B")

    adm = _auth_header(client, "ADMIN001", "admin123")
    fac1 = _auth_header(client, "FAC001", "faculty123")
    fac2 = _auth_header(client, "FAC002", "faculty123")
    stu1 = _auth_header(client, "24091A0501", "student123")
    stu2 = _auth_header(client, "24091A0502", "student123")

    # Scope Exp 1 to CSE-A and have FAC002 create Exp 2 in CSE-B
    seeded = client.get("/experiments", headers=adm).json()
    exp1_id = seeded[0]["id"]
    _scope_experiment(client, exp1_id, info1["lab"]["id"], info1["batch"]["id"])
    client.patch(f"/experiments/{exp1_id}", headers=fac1, json={"experiment_date": "2026-07-02"})
    exp2_resp = client.post(
        "/experiments",
        headers=fac2,
        json={
            "number": 2,
            "title": "CSE-B Exp 2",
            "aim": "Aim 2",
            "description": "Desc 2",
            "algorithm": "Alg 2",
            "experiment_date": "2026-07-02",
            "lab_id": info2["lab"]["id"],
            "batch_id": info2["batch"]["id"],
        },
    )
    assert exp2_resp.status_code == 201, exp2_resp.text
    exp2_id = exp2_resp.json()["id"]

    # Each student sees only their own batch's experiment
    assert [e["id"] for e in client.get("/experiments", headers=stu1).json()] == [exp1_id]
    assert [e["id"] for e in client.get("/experiments", headers=stu2).json()] == [exp2_id]

    # Each student submits their own batch's experiment
    sub1 = client.post(
        f"/experiments/{exp1_id}/submit",
        headers=stu1,
        json={"code": "print('S1')", "result": "Student 1 done."},
    ).json()
    sub2 = client.post(
        f"/experiments/{exp2_id}/submit",
        headers=stu2,
        json={"code": "print('S2')", "result": "Student 2 done."},
    ).json()

    # Each faculty sees only their own batch's experiment with submission_count == 1
    f1_exps = client.get("/experiments", headers=fac1).json()
    f2_exps = client.get("/experiments", headers=fac2).json()
    assert [e["id"] for e in f1_exps] == [exp1_id]
    assert [e["id"] for e in f2_exps] == [exp2_id]
    assert f1_exps[0]["submission_count"] == 1
    assert f2_exps[0]["submission_count"] == 1

    # Each faculty lists only their own batch's submission
    f1_subs = client.get("/submissions", headers=fac1).json()
    f2_subs = client.get("/submissions", headers=fac2).json()
    assert [s["student_reg_no"] for s in f1_subs] == ["24091A0501"]
    assert [s["student_reg_no"] for s in f2_subs] == ["24091A0502"]

    # Cross-batch review blocked (403)
    assert (
        client.patch(
            f"/submissions/{sub2['id']}/review",
            headers=fac1,
            json={"status": "approved", "comment": "wrong batch"},
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/submissions/{sub1['id']}/review",
            headers=fac2,
            json={"status": "approved", "comment": "wrong batch"},
        ).status_code
        == 403
    )

    # Cross-batch version history blocked (403)
    assert client.get(f"/submissions/{sub2['id']}/versions", headers=fac1).status_code == 403
    assert client.get(f"/experiments/{exp2_id}/versions", headers=fac1).status_code == 403
    f1_exp_vers = client.get(f"/experiments/{exp1_id}/versions", headers=fac1).json()
    assert {v["student_reg_no"] for v in f1_exp_vers} == {"24091A0501"}

    # Students cannot view each other's experiments, submissions, or versions
    assert client.get(f"/experiments/{exp1_id}", headers=stu1).json()["my_submission"]["id"] == sub1["id"]
    assert client.get(f"/experiments/{exp2_id}", headers=stu1).status_code == 403
    assert client.get(f"/submissions/{sub2['id']}/versions", headers=stu1).status_code == 403

    # Assigned faculty approves Student 1
    assert (
        client.patch(
            f"/submissions/{sub1['id']}/review",
            headers=fac1,
            json={"status": "approved", "comment": "Approved"},
        ).status_code
        == 200
    )

    # Record PDF access: self allowed, assigned faculty allowed, other faculty/student/admin blocked
    stu1_id = info1["student"]["id"]
    stu2_id = info2["student"]["id"]
    assert client.get(f"/students/{stu1_id}/record/pdf", headers=stu1).status_code == 200
    assert client.get(f"/students/{stu1_id}/record/pdf", headers=fac1).status_code == 200
    assert client.get(f"/students/{stu1_id}/record/pdf", headers=fac2).status_code == 403
    assert client.get(f"/students/{stu1_id}/record/pdf", headers=stu2).status_code == 403
    assert client.get(f"/students/{stu1_id}/record/pdf", headers=adm).status_code == 403
    assert client.get(f"/students/{stu2_id}/record/pdf", headers=fac1).status_code == 403
    assert client.get("/students/99999/record/pdf", headers=fac1).status_code == 404

    # Deactivating enrollment immediately revokes faculty access
    client.patch(
        f"/admin/enrollments/{info1['enrollment']['id']}",
        headers=adm,
        json={"is_active": False},
    )
    assert client.get("/submissions", headers=fac1).json() == []
    assert client.get(f"/students/{stu1_id}/record/pdf", headers=fac1).status_code == 403


# --- Backend Milestone 2C Tests: Experiment Lab and Batch Scoping ---


def test_experiment_lab_batch_scoping_and_isolation(client: TestClient):
    session = client.test_session_local()
    try:
        session.add(
            User(
                name="Faculty Two",
                reg_no="FAC002",
                password_hash=hash_password("faculty123"),
                role="faculty",
            )
        )
        session.commit()
    finally:
        session.close()

    info1 = _assign_student_to_faculty(client, "24091A0501", "FAC001", lab_code="CS301", batch_name="CSE-A")
    info2 = _assign_student_to_faculty(client, "24091A0502", "FAC002", lab_code="CS302", batch_name="CSE-B")

    adm = _auth_header(client, "ADMIN001", "admin123")
    fac1 = _auth_header(client, "FAC001", "faculty123")
    fac2 = _auth_header(client, "FAC002", "faculty123")
    stu1 = _auth_header(client, "24091A0501", "student123")
    stu2 = _auth_header(client, "24091A0502", "student123")

    # 1. Seeded legacy experiments (lab_id=None, batch_id=None) are visible only to admin
    adm_exps = client.get("/experiments", headers=adm).json()
    assert len(adm_exps) == 2
    assert all(e["lab_id"] is None and e["batch_id"] is None for e in adm_exps)
    legacy_id = adm_exps[0]["id"]

    assert client.get("/experiments", headers=fac1).json() == []
    assert client.get("/experiments", headers=stu1).json() == []
    assert client.get(f"/experiments/{legacy_id}", headers=fac1).status_code == 403
    assert client.get(f"/experiments/{legacy_id}", headers=stu1).status_code == 403
    assert client.patch(f"/experiments/{legacy_id}", headers=fac1, json={"experiment_date": "2026-07-02"}).status_code == 403
    assert client.post(f"/experiments/{legacy_id}/submit", headers=stu1, json={"code": "print(1)", "result": "ok"}).status_code == 403
    assert client.get(f"/experiments/{legacy_id}/versions", headers=fac1).status_code == 403
    assert client.get(f"/experiments/{legacy_id}/versions", headers=stu1).status_code == 403

    # Non-admin cannot re-scope experiments
    assert (
        client.patch(
            f"/admin/experiments/{legacy_id}/scope",
            headers=fac1,
            json={"lab_id": info1["lab"]["id"], "batch_id": info1["batch"]["id"]},
        ).status_code
        == 403
    )

    # Admin scopes legacy experiment to (CS301, CSE-A)
    scoped = _scope_experiment(client, legacy_id, info1["lab"]["id"], info1["batch"]["id"])
    assert scoped["lab_id"] == info1["lab"]["id"]
    assert scoped["batch_id"] == info1["batch"]["id"]
    assert [e["id"] for e in client.get("/experiments", headers=fac1).json()] == [legacy_id]
    assert [e["id"] for e in client.get("/experiments", headers=stu1).json()] == [legacy_id]
    assert client.get("/experiments", headers=fac2).json() == []
    assert client.get("/experiments", headers=stu2).json() == []

    # 2. Faculty can create only within assigned (lab_id, batch_id)
    denied_create = client.post(
        "/experiments",
        headers=fac1,
        json={
            "number": 10,
            "title": "Wrong Lab/Batch",
            "aim": "a",
            "description": "d",
            "algorithm": "alg",
            "experiment_date": "2026-07-10",
            "lab_id": info2["lab"]["id"],
            "batch_id": info2["batch"]["id"],
        },
    )
    assert denied_create.status_code == 403

    missing_lab = client.post(
        "/experiments",
        headers=fac1,
        json={
            "number": 11,
            "title": "Missing Lab",
            "aim": "a",
            "description": "d",
            "algorithm": "alg",
            "experiment_date": "2026-07-10",
            "lab_id": 99999,
            "batch_id": info1["batch"]["id"],
        },
    )
    assert missing_lab.status_code == 404

    ok_create = client.post(
        "/experiments",
        headers=fac1,
        json={
            "number": 12,
            "title": "Scoped Experiment",
            "aim": "a",
            "description": "d",
            "algorithm": "alg",
            "experiment_date": "2026-07-10",
            "lab_id": info1["lab"]["id"],
            "batch_id": info1["batch"]["id"],
        },
    )
    assert ok_create.status_code == 201, ok_create.text
    created_id = ok_create.json()["id"]
    assert ok_create.json()["lab_id"] == info1["lab"]["id"]
    assert ok_create.json()["batch_id"] == info1["batch"]["id"]

    # 3. Cross-batch access denied on detail, patch, submit, versions
    assert client.get(f"/experiments/{created_id}", headers=fac2).status_code == 403
    assert client.get(f"/experiments/{created_id}", headers=stu2).status_code == 403
    assert client.patch(f"/experiments/{created_id}", headers=fac2, json={"experiment_date": "2026-07-11"}).status_code == 403
    assert client.post(f"/experiments/{created_id}/submit", headers=stu2, json={"code": "print(1)", "result": "ok"}).status_code == 403
    assert client.get(f"/experiments/{created_id}/versions", headers=fac2).status_code == 403
    assert client.get(f"/experiments/{created_id}/versions", headers=stu2).status_code == 403

    # 4. Lab/batch referenced by experiments cannot be deleted (409 Conflict)
    assert client.delete(f"/admin/labs/{info1['lab']['id']}", headers=adm).status_code == 409
    assert client.delete(f"/admin/batches/{info1['batch']['id']}", headers=adm).status_code == 409

    # 5. Deactivating lab immediately hides its experiments from students and faculty
    client.patch(f"/admin/labs/{info1['lab']['id']}", headers=adm, json={"is_active": False})
    assert client.get("/experiments", headers=stu1).json() == []
    assert client.get("/experiments", headers=fac1).json() == []
    assert client.get(f"/experiments/{created_id}", headers=stu1).status_code == 403


def test_migration_adds_experiment_lab_and_batch_columns(tmp_path):
    """Legacy `experiments` table without lab_id/batch_id migrates cleanly leaving rows NULL."""
    import sqlite3

    db_file = tmp_path / "legacy_exp_scope.db"
    with sqlite3.connect(str(db_file)) as conn:
        conn.execute(
            "CREATE TABLE users ("
            "id INTEGER PRIMARY KEY, name VARCHAR NOT NULL, reg_no VARCHAR NOT NULL UNIQUE, "
            "password_hash VARCHAR NOT NULL, role VARCHAR NOT NULL, "
            "CONSTRAINT ck_users_role CHECK (role IN ('admin', 'student', 'faculty')))"
        )
        conn.execute(
            "CREATE TABLE experiments ("
            "id INTEGER PRIMARY KEY, number INTEGER NOT NULL UNIQUE, title VARCHAR NOT NULL, "
            "aim TEXT NOT NULL, description TEXT NOT NULL, algorithm TEXT NOT NULL, "
            "experiment_date VARCHAR, created_by INTEGER NOT NULL REFERENCES users(id), "
            "created_at DATETIME NOT NULL)"
        )
        conn.execute("INSERT INTO users VALUES (1, 'Dr. A', 'FAC001', 'h', 'faculty')")
        conn.execute(
            "INSERT INTO experiments VALUES (1, 1, 'Legacy Exp', 'aim', 'desc', 'alg', '2026-07-02', 1, '2026-07-01 00:00:00')"
        )
        conn.commit()

    legacy_engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=legacy_engine)
    orig_engine = main.engine
    main.engine = legacy_engine
    try:
        main._migrate_db()
        main._migrate_db()  # Idempotent
    finally:
        main.engine = orig_engine
        legacy_engine.dispose()

    with sqlite3.connect(str(db_file)) as conn:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(experiments)").fetchall()]
        assert "lab_id" in cols and "batch_id" in cols
        row = conn.execute("SELECT id, title, lab_id, batch_id FROM experiments WHERE id = 1").fetchone()
        assert row == (1, "Legacy Exp", None, None)
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


# --- Backend Milestone 2D Tests: Student Roster Import (CSV & XLSX) ---


def test_roster_import_unauthorized_and_file_validation(client: TestClient):
    adm = _auth_header(client, "ADMIN001", "admin123")
    fac = _auth_header(client, "FAC001", "faculty123")
    stu = _auth_header(client, "24091A0501", "student123")

    sample_csv = b"reg_no,name\n24091A0590,Asha Rani\n"

    # Unauthenticated blocked
    assert client.post("/admin/roster/preview", files={"file": ("r.csv", sample_csv, "text/csv")}).status_code in (401, 403)
    assert client.post("/admin/roster/import", files={"file": ("r.csv", sample_csv, "text/csv")}).status_code in (401, 403)

    # Students and faculty blocked
    for headers in (stu, fac):
        assert client.post("/admin/roster/preview", headers=headers, files={"file": ("r.csv", sample_csv, "text/csv")}).status_code == 403
        assert client.post("/admin/roster/import", headers=headers, files={"file": ("r.csv", sample_csv, "text/csv")}).status_code == 403

    # Unsupported extension
    assert client.post("/admin/roster/preview", headers=adm, files={"file": ("r.txt", sample_csv, "text/plain")}).status_code == 400
    # Empty file
    assert client.post("/admin/roster/preview", headers=adm, files={"file": ("r.csv", b"", "text/csv")}).status_code == 400
    # Missing required columns
    assert client.post("/admin/roster/preview", headers=adm, files={"file": ("r.csv", b"reg_no,email\n1,a@b.com\n", "text/csv")}).status_code == 400
    # Corrupt XLSX
    assert (
        client.post(
            "/admin/roster/preview",
            headers=adm,
            files={"file": ("bad.xlsx", b"not-a-zip", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        ).status_code
        == 400
    )
    # Missing default batch_id -> 404
    assert (
        client.post(
            "/admin/roster/preview",
            headers=adm,
            data={"batch_id": "99999"},
            files={"file": ("r.csv", sample_csv, "text/csv")},
        ).status_code
        == 404
    )
    # Inactive default batch_id -> 400
    b = client.post(
        "/admin/batches",
        headers=adm,
        json={"name": "OLD", "branch": "CSE", "year": "III", "semester": "I", "academic_year": "2025-26"},
    ).json()
    client.patch(f"/admin/batches/{b['id']}", headers=adm, json={"is_active": False})
    assert (
        client.post(
            "/admin/roster/preview",
            headers=adm,
            data={"batch_id": str(b["id"])},
            files={"file": ("r.csv", sample_csv, "text/csv")},
        ).status_code
        == 400
    )


def test_roster_csv_preview_import_duplicates_and_idempotency(client: TestClient):
    adm = _auth_header(client, "ADMIN001", "admin123")
    batch_a = client.post(
        "/admin/batches",
        headers=adm,
        json={"name": "CSE-A", "branch": "CSE", "year": "III", "semester": "I", "academic_year": "2026-27"},
    ).json()
    batch_inactive = client.post(
        "/admin/batches",
        headers=adm,
        json={"name": "CSE-OLD", "branch": "CSE", "year": "III", "semester": "I", "academic_year": "2025-26"},
    ).json()
    client.patch(f"/admin/batches/{batch_inactive['id']}", headers=adm, json={"is_active": False})

    # Pre-enroll 24091A0501 in CSE-A to confirm existing enrollment is preserved/skipped
    stu1_id = next(u["id"] for u in client.get("/admin/users?role=student", headers=adm).json() if u["reg_no"] == "24091A0501")
    client.post("/admin/enrollments", headers=adm, json={"student_id": stu1_id, "batch_id": batch_a["id"]})

    csv_content = (
        "reg_no,name,password,batch_name\n"
        "24091a0590,Asha Rani,secret90,\n"          # new student -> default batch CSE-A
        "24091A0590,Duplicate Asha,,\n"             # duplicate in file -> failed
        "24091A0501,Renamed One,,\n"                # existing student already in CSE-A -> skipped, name preserved
        "24091A0502,Student Two,,\n"                # existing student NOT in CSE-A -> enrolled_existing
        "FAC001,Not A Student,,\n"                  # belongs to faculty -> failed
        "BAD REG!,Bad Format,,\n"                   # invalid reg_no -> failed
        "24091A0591,,,\n"                           # missing name -> failed
        "24091A0592,Short Pass,123,\n"              # password < 6 chars -> failed
        "24091A0593,Missing Batch,,NO_SUCH_BATCH\n" # missing batch -> failed
        "24091A0594,Inactive Batch,,CSE-OLD\n"      # inactive batch -> failed
    ).encode("utf-8")

    # 1. Preview makes NO database changes
    prev = client.post(
        "/admin/roster/preview",
        headers=adm,
        data={"batch_id": str(batch_a["id"])},
        files={"file": ("roster.csv", csv_content, "text/csv")},
    )
    assert prev.status_code == 200, prev.text
    p = prev.json()
    assert p["mode"] == "preview"
    assert p["total_rows"] == 10
    assert p["successful_count"] == 2
    assert p["skipped_count"] == 1
    assert p["failed_count"] == 7
    assert p["created_users_count"] == 0
    assert p["enrolled_count"] == 0
    assert len(client.get("/admin/users?role=student", headers=adm).json()) == 2  # unchanged

    # 2. Import commits valid rows and preserves existing users/enrollments
    imp = client.post(
        "/admin/roster/import",
        headers=adm,
        data={"batch_id": str(batch_a["id"])},
        files={"file": ("roster.csv", csv_content, "text/csv")},
    )
    assert imp.status_code == 200, imp.text
    res = imp.json()
    assert res["mode"] == "import"
    assert res["successful_count"] == 2
    assert res["skipped_count"] == 1
    assert res["failed_count"] == 7
    assert res["created_users_count"] == 1
    assert res["enrolled_count"] == 2

    students = {u["reg_no"]: u for u in client.get("/admin/users?role=student", headers=adm).json()}
    assert "24091A0590" in students
    assert students["24091A0501"]["name"] == "Student One"  # NOT overwritten
    # Newly imported student can log in with row password
    assert client.post("/login", json={"reg_no": "24091A0590", "password": "secret90"}).status_code == 200
    # Batch CSE-A now has 24091A0501, 24091A0502, and 24091A0590
    enrolled_regs = {e["student_reg_no"] for e in client.get(f"/admin/enrollments?batch_id={batch_a['id']}", headers=adm).json()}
    assert enrolled_regs == {"24091A0501", "24091A0502", "24091A0590"}

    # 3. Re-importing same CSV is idempotent (0 created, 0 enrolled, 3 skipped, 7 failed)
    imp2 = client.post(
        "/admin/roster/import",
        headers=adm,
        data={"batch_id": str(batch_a["id"])},
        files={"file": ("roster.csv", csv_content, "text/csv")},
    )
    assert imp2.status_code == 200
    res2 = imp2.json()
    assert res2["successful_count"] == 0
    assert res2["skipped_count"] == 3
    assert res2["failed_count"] == 7
    assert res2["created_users_count"] == 0
    assert res2["enrolled_count"] == 0


def test_roster_xlsx_preview_and_import_with_row_batches(client: TestClient):
    import io
    from openpyxl import Workbook

    adm = _auth_header(client, "ADMIN001", "admin123")
    batch_a = client.post(
        "/admin/batches",
        headers=adm,
        json={"name": "CSE-A", "branch": "CSE", "year": "III", "semester": "I", "academic_year": "2026-27"},
    ).json()
    batch_b = client.post(
        "/admin/batches",
        headers=adm,
        json={"name": "CSE-B", "branch": "CSE", "year": "III", "semester": "I", "academic_year": "2026-27"},
    ).json()

    wb = Workbook()
    ws = wb.active
    ws.append(["reg_no", "name", "password", "batch_id", "batch_name"])
    ws.append(["24091A0595", "XLSX Student A", "xlsxpass1", batch_a["id"], ""])
    ws.append(["24091A0596", "XLSX Student B", "", "", "cse-b"])
    ws.append(["24091A0597", "Bad Batch ID", "", 99999, ""])
    buf = io.BytesIO()
    wb.save(buf)
    xlsx_bytes = buf.getvalue()

    xlsx_mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    prev = client.post(
        "/admin/roster/preview",
        headers=adm,
        files={"file": ("roster.xlsx", xlsx_bytes, xlsx_mime)},
    )
    assert prev.status_code == 200, prev.text
    assert prev.json()["successful_count"] == 2
    assert prev.json()["failed_count"] == 1
    assert prev.json()["created_users_count"] == 0

    imp = client.post(
        "/admin/roster/import",
        headers=adm,
        files={"file": ("roster.xlsx", xlsx_bytes, xlsx_mime)},
    )
    assert imp.status_code == 200, imp.text
    res = imp.json()
    assert res["successful_count"] == 2
    assert res["failed_count"] == 1
    assert res["created_users_count"] == 2
    assert res["enrolled_count"] == 2

    # Verify batch assignments and login
    enr_a = [e["student_reg_no"] for e in client.get(f"/admin/enrollments?batch_id={batch_a['id']}", headers=adm).json()]
    enr_b = [e["student_reg_no"] for e in client.get(f"/admin/enrollments?batch_id={batch_b['id']}", headers=adm).json()]
    assert enr_a == ["24091A0595"]
    assert enr_b == ["24091A0596"]
    assert client.post("/login", json={"reg_no": "24091A0595", "password": "xlsxpass1"}).status_code == 200
    assert client.post("/login", json={"reg_no": "24091A0596", "password": "student123"}).status_code == 200


# --- Backend Milestone 2E Tests: Faculty Allocation PDF Import ---


def _build_text_pdf(lines: list[str]) -> bytes:
    """Create a simple selectable-text PDF in memory using ReportLab."""
    import io
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    if not lines:
        c.showPage()
    y = 800
    for line in lines:
        c.drawString(50, y, line)
        y -= 20
        if y < 50:
            c.showPage()
            y = 800
    c.save()
    return buf.getvalue()


def test_allocation_pdf_unauthorized_and_validation(client: TestClient):
    adm = _auth_header(client, "ADMIN001", "admin123")
    fac = _auth_header(client, "FAC001", "faculty123")
    stu = _auth_header(client, "24091A0501", "student123")

    lab = client.post(
        "/admin/labs",
        headers=adm,
        json={"code": "CS301", "name": "ML Lab", "branch": "CSE", "year": "III", "semester": "I", "academic_year": "2026-27"},
    ).json()
    batch = client.post(
        "/admin/batches",
        headers=adm,
        json={"name": "CSE-A", "branch": "CSE", "year": "III", "semester": "I", "academic_year": "2026-27"},
    ).json()
    pdf_bytes = _build_text_pdf(["Faculty: FAC001", "24091A0501"])
    form_data = {"lab_id": str(lab["id"]), "batch_id": str(batch["id"])}

    # Unauthenticated blocked
    assert client.post("/admin/allocations/pdf/preview", data=form_data, files={"file": ("a.pdf", pdf_bytes, "application/pdf")}).status_code in (401, 403)
    assert client.post("/admin/allocations/pdf/apply", json={"lab_id": lab["id"], "batch_id": batch["id"], "confirm": True, "mappings": []}).status_code in (401, 403)

    # Non-admin blocked
    for headers in (stu, fac):
        assert client.post("/admin/allocations/pdf/preview", headers=headers, data=form_data, files={"file": ("a.pdf", pdf_bytes, "application/pdf")}).status_code == 403
        assert client.post("/admin/allocations/pdf/apply", headers=headers, json={"lab_id": lab["id"], "batch_id": batch["id"], "confirm": True, "mappings": []}).status_code == 403

    # File validation errors
    assert client.post("/admin/allocations/pdf/preview", headers=adm, data=form_data, files={"file": ("a.txt", b"hello", "text/plain")}).status_code == 400
    assert client.post("/admin/allocations/pdf/preview", headers=adm, data=form_data, files={"file": ("a.pdf", b"", "application/pdf")}).status_code == 400
    assert client.post("/admin/allocations/pdf/preview", headers=adm, data=form_data, files={"file": ("a.pdf", b"not-a-pdf", "application/pdf")}).status_code == 400

    # Missing lab/batch -> 404
    assert client.post("/admin/allocations/pdf/preview", headers=adm, data={"lab_id": "99999", "batch_id": str(batch["id"])}, files={"file": ("a.pdf", pdf_bytes, "application/pdf")}).status_code == 404
    assert client.post("/admin/allocations/pdf/preview", headers=adm, data={"lab_id": str(lab["id"]), "batch_id": "99999"}, files={"file": ("a.pdf", pdf_bytes, "application/pdf")}).status_code == 404

    # Explicit confirmation required on apply
    unconfirmed = client.post(
        "/admin/allocations/pdf/apply",
        headers=adm,
        json={"lab_id": lab["id"], "batch_id": batch["id"], "confirm": False, "mappings": []},
    )
    assert unconfirmed.status_code == 400
    assert "confirm" in unconfirmed.json()["detail"].lower()

    # Blank/scanned PDF returns warning
    blank_pdf = _build_text_pdf([])
    blank_prev = client.post(
        "/admin/allocations/pdf/preview",
        headers=adm,
        data=form_data,
        files={"file": ("scanned.pdf", blank_pdf, "application/pdf")},
    )
    assert blank_prev.status_code == 200
    assert blank_prev.json()["extracted_text_length"] == 0
    assert len(blank_prev.json()["warnings"]) == 1
    assert "ocr" in blank_prev.json()["warnings"][0].lower()


def test_allocation_pdf_preview_matching_and_apply(client: TestClient):
    session = client.test_session_local()
    try:
        session.add(
            User(
                name="Dr. Second Faculty",
                reg_no="FAC002",
                password_hash=hash_password("faculty123"),
                role="faculty",
            )
        )
        session.commit()
    finally:
        session.close()

    adm = _auth_header(client, "ADMIN001", "admin123")
    lab = client.post(
        "/admin/labs",
        headers=adm,
        json={"code": "CS301", "name": "ML Lab", "branch": "CSE", "year": "III", "semester": "I", "academic_year": "2026-27"},
    ).json()
    batch = client.post(
        "/admin/batches",
        headers=adm,
        json={"name": "CSE-A", "branch": "CSE", "year": "III", "semester": "I", "academic_year": "2026-27"},
    ).json()

    pdf_bytes = _build_text_pdf(
        [
            "Faculty: FAC001",
            "24091A0501",               # valid (FAC001)
            "24091A0501",               # duplicate in PDF
            "24091A0502  FAC002",       # valid (FAC002 inline)
            "24091A0502  FAC001",       # ambiguous (mapped to different faculty)
            "24091A9999  FAC001",       # unmatched student
            "Faculty: UNKNOWN99",
            "24091A0501",               # unmatched faculty
        ]
    )

    prev = client.post(
        "/admin/allocations/pdf/preview",
        headers=adm,
        data={"lab_id": str(lab["id"]), "batch_id": str(batch["id"])},
        files={"file": ("alloc.pdf", pdf_bytes, "application/pdf")},
    )
    assert prev.status_code == 200, prev.text
    p = prev.json()
    assert p["pages_scanned"] == 1
    assert p["total_records"] == 6
    assert p["valid_count"] == 2
    assert p["duplicate_count"] == 1
    assert p["ambiguous_count"] == 1
    assert p["unmatched_count"] == 2

    # Preview must NOT modify DB
    assert client.get("/admin/assignments", headers=adm).json() == []
    assert client.get("/admin/enrollments", headers=adm).json() == []

    # Apply confirmed valid mappings plus one invalid user ID
    valid_mappings = [
        {"student_id": r["student_id"], "faculty_id": r["faculty_id"]}
        for r in p["records"]
        if r["status"] == "valid"
    ]
    valid_mappings.append({"student_id": 99999, "faculty_id": 99999})

    applied = client.post(
        "/admin/allocations/pdf/apply",
        headers=adm,
        json={"lab_id": lab["id"], "batch_id": batch["id"], "confirm": True, "mappings": valid_mappings},
    )
    assert applied.status_code == 200, applied.text
    res = applied.json()
    assert res["assignments_created"] == 2
    assert res["assignments_skipped"] == 0
    assert res["enrollments_created"] == 2
    assert res["enrollments_skipped"] == 0
    assert res["failed_count"] == 1

    # Re-applying the same valid mappings preserves existing records without duplicates
    only_valid = [m for m in valid_mappings if m["student_id"] != 99999]
    reapplied = client.post(
        "/admin/allocations/pdf/apply",
        headers=adm,
        json={"lab_id": lab["id"], "batch_id": batch["id"], "confirm": True, "mappings": only_valid},
    )
    assert reapplied.status_code == 200
    r2 = reapplied.json()
    assert r2["assignments_created"] == 0
    assert r2["assignments_skipped"] == 2
    assert r2["enrollments_created"] == 0
    assert r2["enrollments_skipped"] == 2

    # Previewing the same PDF again now reports the 2 previously valid rows as duplicates
    prev2 = client.post(
        "/admin/allocations/pdf/preview",
        headers=adm,
        data={"lab_id": str(lab["id"]), "batch_id": str(batch["id"])},
        files={"file": ("alloc.pdf", pdf_bytes, "application/pdf")},
    ).json()
    assert prev2["valid_count"] == 0
    assert prev2["duplicate_count"] == 3


# --- Backend Milestone 2F Tests: Private Student Code Drafts ---


def test_student_drafts_ownership_isolation_and_persistence(client: TestClient, monkeypatch):
    info_a = _assign_student_to_faculty(client, "24091A0501", "FAC001", lab_code="CS301", batch_name="CSE-A")
    info_b = _assign_student_to_faculty(client, "24091A0502", "FAC001", lab_code="CS301", batch_name="CSE-B")

    adm = _auth_header(client, "ADMIN001", "admin123")
    fac = _auth_header(client, "FAC001", "faculty123")
    stu1 = _auth_header(client, "24091A0501", "student123")
    stu2 = _auth_header(client, "24091A0502", "student123")

    exps = client.get("/experiments", headers=adm).json()
    exp1_id, exp2_id = exps[0]["id"], exps[1]["id"]

    # Unscoped legacy experiment is blocked for drafts (403); missing experiment -> 404
    assert client.get(f"/experiments/{exp1_id}/draft", headers=stu1).status_code == 403
    assert client.put(f"/experiments/{exp1_id}/draft", headers=stu1, json={"code": "x=1"}).status_code == 403
    assert client.get("/experiments/99999/draft", headers=stu1).status_code == 404
    assert client.put("/experiments/99999/draft", headers=stu1, json={"code": "x=1"}).status_code == 404

    # Scope Exp 1 to CSE-A and Exp 2 to CSE-B
    _scope_experiment(client, exp1_id, info_a["lab"]["id"], info_a["batch"]["id"])
    _scope_experiment(client, exp2_id, info_b["lab"]["id"], info_b["batch"]["id"])

    # Unauthenticated, faculty, and admin are blocked
    assert client.get(f"/experiments/{exp1_id}/draft").status_code in (401, 403)
    assert client.put(f"/experiments/{exp1_id}/draft", json={"code": "x=1"}).status_code in (401, 403)
    for headers in (fac, adm):
        assert client.get(f"/experiments/{exp1_id}/draft", headers=headers).status_code == 403
        assert client.put(f"/experiments/{exp1_id}/draft", headers=headers, json={"code": "x=1"}).status_code == 403

    # Cross-batch isolation: stu2 (CSE-B) cannot read/write Exp 1 (CSE-A) draft
    assert client.get(f"/experiments/{exp1_id}/draft", headers=stu2).status_code == 403
    assert client.put(f"/experiments/{exp1_id}/draft", headers=stu2, json={"code": "hack"}).status_code == 403

    # Initial GET returns null before any draft is saved
    assert client.get(f"/experiments/{exp1_id}/draft", headers=stu1).json() is None

    # Autosave-friendly PUT (partial/empty code & result allowed) creates draft with timestamps
    from datetime import datetime, timedelta
    import models

    t1 = datetime(2026, 7, 1, 10, 0, 0)
    t2 = t1 + timedelta(minutes=5)
    ticks = iter([t1, t2])
    monkeypatch.setattr(main, "utc_now", lambda: next(ticks))

    d1 = client.put(
        f"/experiments/{exp1_id}/draft",
        headers=stu1,
        json={"code": "x = 1\n", "result": ""},
    )
    assert d1.status_code == 200, d1.text
    d1_json = d1.json()
    assert d1_json["code"] == "x = 1\n"
    assert d1_json["result"] == ""
    assert d1_json["created_at"] == d1_json["updated_at"]

    # Second PUT updates code/result and advances updated_at while preserving created_at
    d2 = client.put(
        f"/experiments/{exp1_id}/draft",
        headers=stu1,
        json={"code": "print('DRAFT_ONLY')", "result": "Draft notes"},
    )
    assert d2.status_code == 200, d2.text
    d2_json = d2.json()
    assert d2_json["id"] == d1_json["id"]
    assert d2_json["code"] == "print('DRAFT_ONLY')"
    assert d2_json["result"] == "Draft notes"
    assert d2_json["created_at"] == d1_json["created_at"]
    assert d2_json["updated_at"] > d1_json["updated_at"]
    monkeypatch.setattr(main, "utc_now", models.utc_now)

    # Persisted on subsequent GET
    fetched = client.get(f"/experiments/{exp1_id}/draft", headers=stu1)
    assert fetched.status_code == 200
    assert fetched.json()["code"] == "print('DRAFT_ONLY')"

    # Drafts remain completely separate from submissions & submission_versions
    assert client.get(f"/experiments/{exp1_id}", headers=stu1).json()["my_submission"] is None
    assert client.get(f"/experiments/{exp1_id}/versions", headers=stu1).json() == []
    assert client.get("/submissions", headers=fac).json() == []

    # Same-batch ownership isolation: enroll stu2 in CSE-A too and verify stu2 has no access to stu1's draft
    _assign_student_to_faculty(client, "24091A0502", "FAC001", lab_code="CS301", batch_name="CSE-A")
    assert client.get(f"/experiments/{exp1_id}/draft", headers=stu2).json() is None
    client.put(
        f"/experiments/{exp1_id}/draft",
        headers=stu2,
        json={"code": "print('STU2_PRIVATE')", "result": "S2"},
    )
    assert client.get(f"/experiments/{exp1_id}/draft", headers=stu1).json()["code"] == "print('DRAFT_ONLY')"
    assert client.get(f"/experiments/{exp1_id}/draft", headers=stu2).json()["code"] == "print('STU2_PRIVATE')"

    # Official submission does not overwrite draft, and later draft edits do not alter submission/versions
    monkeypatch.setattr(main, "utc_now", models.utc_now)
    sub = client.post(
        f"/experiments/{exp1_id}/submit",
        headers=stu1,
        json={"code": "print('OFFICIAL_SUBMIT')", "result": "Official result."},
    )
    assert sub.status_code == 200
    assert client.get(f"/experiments/{exp1_id}/draft", headers=stu1).json()["code"] == "print('DRAFT_ONLY')"

    client.put(
        f"/experiments/{exp1_id}/draft",
        headers=stu1,
        json={"code": "print('NEW_WIP_DRAFT')", "result": "WIP"},
    )
    assert client.get(f"/experiments/{exp1_id}", headers=stu1).json()["my_submission"]["code"] == "print('OFFICIAL_SUBMIT')"
    assert client.get(f"/experiments/{exp1_id}/versions", headers=stu1).json()[0]["code"] == "print('OFFICIAL_SUBMIT')"

    # Oversized draft rejected with 422
    assert (
        client.put(
            f"/experiments/{exp1_id}/draft",
            headers=stu1,
            json={"code": "x" * 100_001, "result": ""},
        ).status_code
        == 422
    )
    assert (
        client.put(
            f"/experiments/{exp1_id}/draft",
            headers=stu1,
            json={"code": "print(1)", "result": "r" * 20_001},
        ).status_code
        == 422
    )

    # Deactivating enrollment revokes draft access
    client.patch(
        f"/admin/enrollments/{info_a['enrollment']['id']}",
        headers=adm,
        json={"is_active": False},
    )
    assert client.get(f"/experiments/{exp1_id}/draft", headers=stu1).status_code == 403
    assert client.put(f"/experiments/{exp1_id}/draft", headers=stu1, json={"code": "x=1"}).status_code == 403


# --- Backend Milestone 2G Tests: Dataset Management ---


def test_dataset_validation_limits_and_zip_traversal(client: TestClient, tmp_path, monkeypatch):
    import io
    import zipfile

    monkeypatch.setenv("DATASETS_DIR", str(tmp_path / "datasets"))
    stu = _auth_header(client, "24091A0501", "student123")

    # Unauthenticated blocked
    assert client.get("/datasets").status_code in (401, 403)
    assert client.post("/datasets", files={"file": ("a.csv", b"x,y\n1,2\n", "text/csv")}).status_code in (401, 403)

    # Unsupported extension, empty file, invalid JSON, invalid CSV
    assert client.post("/datasets", headers=stu, files={"file": ("bad.exe", b"mz", "application/octet-stream")}).status_code == 400
    assert client.post("/datasets", headers=stu, files={"file": ("empty.csv", b"", "text/csv")}).status_code == 400
    assert client.post("/datasets", headers=stu, files={"file": ("bad.json", b"{not-json", "application/json")}).status_code == 400

    # Oversized (> 10 MB) rejected
    oversized = b"a,b\n" + (b"1,2\n" * 2_700_000)
    assert len(oversized) > 10 * 1024 * 1024
    assert client.post("/datasets", headers=stu, files={"file": ("big.csv", oversized, "text/csv")}).status_code == 400

    # ZIP path-traversal rejected
    trav_buf = io.BytesIO()
    with zipfile.ZipFile(trav_buf, "w") as zf:
        zf.writestr("../../evil.txt", "pwn")
    assert client.post("/datasets", headers=stu, files={"file": ("trav.zip", trav_buf.getvalue(), "application/zip")}).status_code == 400

    # ZIP absolute path rejected
    abs_buf = io.BytesIO()
    with zipfile.ZipFile(abs_buf, "w") as zf:
        zf.writestr("/etc/passwd", "x")
    assert client.post("/datasets", headers=stu, files={"file": ("abs.zip", abs_buf.getvalue(), "application/zip")}).status_code == 400


def test_dataset_crud_preview_download_mount_and_permissions(client: TestClient, tmp_path, monkeypatch):
    import io
    import zipfile
    from openpyxl import Workbook
    import datasets as ds_mod

    monkeypatch.setenv("DATASETS_DIR", str(tmp_path / "datasets"))

    info_a = _assign_student_to_faculty(client, "24091A0501", "FAC001", lab_code="CS301", batch_name="CSE-A")
    info_b = _assign_student_to_faculty(client, "24091A0502", "FAC001", lab_code="CS301", batch_name="CSE-B")
    adm = _auth_header(client, "ADMIN001", "admin123")
    fac = _auth_header(client, "FAC001", "faculty123")
    stu1 = _auth_header(client, "24091A0501", "student123")
    stu2 = _auth_header(client, "24091A0502", "student123")

    exps = client.get("/experiments", headers=adm).json()
    exp1_id, exp2_id = exps[0]["id"], exps[1]["id"]
    _scope_experiment(client, exp1_id, info_a["lab"]["id"], info_a["batch"]["id"])
    _scope_experiment(client, exp2_id, info_b["lab"]["id"], info_b["batch"]["id"])

    # 1. Personal CSV dataset for stu1 (with unsafe path in filename -> sanitized)
    csv_bytes = b"col1,col2\n1,a\n2,b\n"
    up_p = client.post(
        "/datasets",
        headers=stu1,
        files={"file": ("../../my data?.csv", csv_bytes, "text/csv")},
    )
    assert up_p.status_code == 201, up_p.text
    p_ds = up_p.json()
    assert p_ds["scope"] == "personal"
    assert p_ds["original_filename"] == "my_data_.csv"

    # Personal dataset is strictly private to stu1
    assert [d["id"] for d in client.get("/datasets?scope=personal", headers=stu1).json()] == [p_ds["id"]]
    assert client.get("/datasets?scope=personal", headers=stu2).json() == []
    assert client.get("/datasets?scope=personal", headers=fac).json() == []
    assert client.get(f"/datasets/{p_ds['id']}/preview", headers=stu2).status_code == 403
    assert client.get(f"/datasets/{p_ds['id']}/download", headers=fac).status_code == 403
    assert client.delete(f"/datasets/{p_ds['id']}", headers=stu2).status_code == 403

    # Preview & download work for owner
    prev_csv = client.get(f"/datasets/{p_ds['id']}/preview", headers=stu1)
    assert prev_csv.status_code == 200
    assert prev_csv.json()["preview"]["headers"] == ["col1", "col2"]
    assert prev_csv.json()["preview"]["total_rows"] == 2
    dl_csv = client.get(f"/datasets/{p_ds['id']}/download", headers=stu1)
    assert dl_csv.status_code == 200
    assert dl_csv.content == csv_bytes

    # 2. Faculty uploads experiment-specific XLSX, JSON, and ZIP datasets for Exp 1 (CSE-A)
    wb = Workbook()
    ws = wb.active
    ws.append(["x", "y"])
    ws.append([1, 2])
    xlsx_buf = io.BytesIO()
    wb.save(xlsx_buf)

    up_xlsx = client.post(
        "/datasets",
        headers=fac,
        data={"experiment_id": str(exp1_id)},
        files={"file": ("train.xlsx", xlsx_buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert up_xlsx.status_code == 201, up_xlsx.text
    xlsx_id = up_xlsx.json()["id"]

    up_json = client.post(
        "/datasets",
        headers=fac,
        data={"experiment_id": str(exp1_id)},
        files={"file": ("config.json", b'[{"k": 1}, {"k": 2}]', "application/json")},
    )
    assert up_json.status_code == 201
    json_id = up_json.json()["id"]

    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w") as zf:
        zf.writestr("data/sample.csv", "a,b\n1,2\n")
    up_zip = client.post(
        "/datasets",
        headers=fac,
        data={"experiment_id": str(exp1_id)},
        files={"file": ("bundle.zip", zip_buf.getvalue(), "application/zip")},
    )
    assert up_zip.status_code == 201
    zip_id = up_zip.json()["id"]

    assert client.get(f"/datasets/{xlsx_id}/preview", headers=stu1).json()["preview"]["format"] == "xlsx"
    assert client.get(f"/datasets/{json_id}/preview", headers=stu1).json()["preview"]["total_items"] == 2
    assert client.get(f"/datasets/{zip_id}/preview", headers=stu1).json()["preview"]["total_entries"] == 1

    # Enrolled student (stu1) can read faculty-shared experiment datasets, but CANNOT delete them (403)
    exp1_list = client.get(f"/datasets?experiment_id={exp1_id}", headers=stu1).json()
    assert {d["id"] for d in exp1_list} == {xlsx_id, json_id, zip_id}
    assert client.delete(f"/datasets/{xlsx_id}", headers=stu1).status_code == 403

    # Cross-batch student (stu2 in CSE-B) cannot upload to or read Exp 1 (CSE-A) datasets
    assert (
        client.post(
            "/datasets",
            headers=stu2,
            data={"experiment_id": str(exp1_id)},
            files={"file": ("s2.csv", csv_bytes, "text/csv")},
        ).status_code
        == 403
    )
    assert client.get(f"/datasets?experiment_id={exp1_id}", headers=stu2).status_code == 403
    assert client.get(f"/datasets/{xlsx_id}/preview", headers=stu2).status_code == 403

    # Stu1 uploads own experiment dataset to Exp 1 -> faculty can read it, stu2 (even if in CSE-A) cannot
    up_s1_exp = client.post(
        "/datasets",
        headers=stu1,
        data={"experiment_id": str(exp1_id)},
        files={"file": ("my_exp_data.csv", csv_bytes, "text/csv")},
    )
    assert up_s1_exp.status_code == 201
    s1_exp_ds_id = up_s1_exp.json()["id"]
    assert client.get(f"/datasets/{s1_exp_ds_id}/preview", headers=fac).status_code == 200

    # Verify read-only Docker mount spec helper
    session = client.test_session_local()
    try:
        from models import Dataset

        ds_row = session.query(Dataset).filter(Dataset.id == s1_exp_ds_id).first()
        host_path, mount_arg = ds_mod.get_dataset_mount_spec(ds_row.stored_rel_path, ds_row.original_filename)
        assert host_path.exists()
        assert mount_arg.endswith(":/datasets/my_exp_data.csv:ro")
    finally:
        session.close()

    # Owner deletes dataset -> removed from DB and disk
    assert client.delete(f"/datasets/{s1_exp_ds_id}", headers=stu1).status_code == 204
    assert not host_path.exists()
    assert client.get(f"/datasets/{s1_exp_ds_id}/preview", headers=stu1).status_code == 404


# --- Backend Milestone 2H Tests: Dataset Execution Integration ---


def test_runner_rejects_unsafe_dataset_mount_args(tmp_path, monkeypatch):
    import runner

    datasets_dir = tmp_path / "datasets"
    datasets_dir.mkdir()
    monkeypatch.setenv("DATASETS_DIR", str(datasets_dir))

    outside_file = tmp_path / "secret.txt"
    outside_file.write_text("secret", encoding="utf-8")

    inside_file = datasets_dir / "ok.csv"
    inside_file.write_text("a\n1\n", encoding="utf-8")

    # Outside DATASETS_DIR rejected
    with pytest.raises(ValueError, match="DATASETS_DIR"):
        runner._validate_dataset_mount_arg(f"{outside_file}:/datasets/secret.txt:ro")

    # Writable (:rw) rejected
    with pytest.raises(ValueError, match="read-only"):
        runner._validate_dataset_mount_arg(f"{inside_file}:/datasets/ok.csv:rw")

    # Path traversal in container target rejected
    with pytest.raises(ValueError):
        runner._validate_dataset_mount_arg(f"{inside_file}:/datasets/../ok.csv:ro")


def test_dataset_execution_mounts_permissions_and_cleanup(client: TestClient, tmp_path, monkeypatch):
    monkeypatch.setenv("DATASETS_DIR", str(tmp_path / "datasets"))

    info_a = _assign_student_to_faculty(client, "24091A0501", "FAC001", lab_code="CS301", batch_name="CSE-A")
    info_b = _assign_student_to_faculty(client, "24091A0502", "FAC001", lab_code="CS301", batch_name="CSE-B")
    adm = _auth_header(client, "ADMIN001", "admin123")
    fac = _auth_header(client, "FAC001", "faculty123")
    stu1 = _auth_header(client, "24091A0501", "student123")
    stu2 = _auth_header(client, "24091A0502", "student123")

    exps = client.get("/experiments", headers=adm).json()
    exp1_id, exp2_id = exps[0]["id"], exps[1]["id"]
    _scope_experiment(client, exp1_id, info_a["lab"]["id"], info_a["batch"]["id"])
    _scope_experiment(client, exp2_id, info_b["lab"]["id"], info_b["batch"]["id"])

    # Faculty uploads train.csv to Exp 1 (CSE-A) and other.csv to Exp 2 (CSE-B)
    ds_exp1 = client.post(
        "/datasets",
        headers=fac,
        data={"experiment_id": str(exp1_id)},
        files={"file": ("train.csv", b"x,y\n1,10\n2,20\n", "text/csv")},
    ).json()
    ds_exp2 = client.post(
        "/datasets",
        headers=fac,
        data={"experiment_id": str(exp2_id)},
        files={"file": ("other.csv", b"x\n9\n", "text/csv")},
    ).json()

    # Stu1 uploads personal meta.json and a colliding personal train.csv
    ds_p_json = client.post(
        "/datasets",
        headers=stu1,
        files={"file": ("meta.json", b'{"scale": 3}', "application/json")},
    ).json()
    ds_p_dup = client.post(
        "/datasets",
        headers=stu1,
        files={"file": ("train.csv", b"x\n1\n", "text/csv")},
    ).json()

    # Stu2 uploads private personal.csv
    ds_s2 = client.post(
        "/datasets",
        headers=stu2,
        files={"file": ("secret.csv", b"k\n1\n", "text/csv")},
    ).json()

    # 1. Missing dataset -> 404; unauthorized/cross-batch dataset -> 403; duplicate filename -> 400
    assert client.post("/run", headers=stu1, json={"language": "python", "code": "print(1)", "dataset_ids": [99999]}).status_code == 404
    assert client.post("/run", headers=stu1, json={"language": "python", "code": "print(1)", "dataset_ids": [ds_s2["id"]]}).status_code == 403
    assert client.post("/run", headers=stu1, json={"language": "python", "code": "print(1)", "dataset_ids": [ds_exp2["id"]]}).status_code == 403
    assert client.post("/run", headers=stu1, json={"language": "python", "code": "print(1)", "dataset_ids": [ds_exp1["id"], ds_p_dup["id"]]}).status_code == 400

    # Submitting Exp 1 with a dataset from Exp 2 (even if student were enrolled in both) is blocked
    _assign_student_to_faculty(client, "24091A0501", "FAC001", lab_code="CS301", batch_name="CSE-B")
    assert (
        client.post(
            f"/experiments/{exp1_id}/submit",
            headers=stu1,
            json={"code": "print(1)", "result": "ok", "dataset_ids": [ds_exp2["id"]]},
        ).status_code
        == 403
    )

    # 2. Valid multiple-dataset mount on /run: readable, read-only, host storage hidden
    code = (
        "import json, os\n"
        "import pandas as pd\n"
        "df = pd.read_csv('/datasets/train.csv')\n"
        "meta = json.load(open('/datasets/meta.json'))\n"
        "print('SUM_Y=' + str(int(df['y'].sum()) * meta['scale']))\n"
        "print('LIST=' + ','.join(sorted(os.listdir('/datasets'))))\n"
        "try:\n"
        "    open('/datasets/train.csv', 'a').write('x')\n"
        "    print('WRITABLE')\n"
        "except OSError:\n"
        "    print('READONLY')\n"
    )
    run_resp = client.post(
        "/run",
        headers=stu1,
        json={"language": "python", "code": code, "dataset_ids": [ds_exp1["id"], ds_p_json["id"]]},
    )
    assert run_resp.status_code == 200, run_resp.text
    run_data = run_resp.json()
    assert run_data["exit_code"] == 0, run_data["stderr"]
    assert "SUM_Y=90" in run_data["stdout"]
    assert "LIST=meta.json,train.csv" in run_data["stdout"]
    assert "READONLY" in run_data["stdout"] and "WRITABLE" not in run_data["stdout"]

    # 3. Valid mount on /experiments/{id}/submit
    sub_resp = client.post(
        f"/experiments/{exp1_id}/submit",
        headers=stu1,
        json={"code": code, "result": "Verified with mounted datasets.", "dataset_ids": [ds_exp1["id"], ds_p_json["id"]]},
    )
    assert sub_resp.status_code == 200, sub_resp.text
    assert sub_resp.json()["exit_code"] == 0
    assert "SUM_Y=90" in sub_resp.json()["output"]

    # 4. Container cleanup: no leftover lab-run-* containers
    leftover = subprocess.check_output(
        ["docker", "ps", "-a", "--filter", "name=lab-run-", "--format", "{{.Names}}"],
        text=True,
    ).strip()
    assert leftover == "", f"Leftover sandbox containers: {leftover}"


# --- Backend Milestone 2I Tests: Execution Queue & Concurrency ---


def test_execution_queue_concurrency_capacity_fairness_and_exactly_once():
    import threading
    import time
    from exec_queue import (
        ExecutionQueue,
        JobConflictError,
        QueueFullError,
        UserConcurrencyLimitError,
    )
    from runner import SandboxUnavailableError

    active_lock = threading.Lock()
    active_now = 0
    max_observed = 0
    execution_counts: dict[str, int] = {}
    start_order: list[str] = []
    release_gate = threading.Event()
    two_running = threading.Event()

    def fake_executor(code, dataset_mounts=None, container_name=None, cancel_event=None):
        nonlocal active_now, max_observed
        if code == "FAIL_INFRA":
            raise SandboxUnavailableError("Docker down")
        with active_lock:
            active_now += 1
            max_observed = max(max_observed, active_now)
            execution_counts[code] = execution_counts.get(code, 0) + 1
            start_order.append(code)
            if active_now == 2:
                two_running.set()
        try:
            release_gate.wait(timeout=5)
            return {"stdout": code, "stderr": "", "exit_code": 0}
        finally:
            with active_lock:
                active_now -= 1

    q = ExecutionQueue(
        max_concurrent=2,
        max_queue_size=3,
        max_active_per_user=2,
        executor=fake_executor,
    )
    try:
        # Fill 2 concurrent slots (user 1 & user 2)
        j1 = q.submit(user_id=1, code="u1_a")
        j2 = q.submit(user_id=2, code="u2_a")
        assert two_running.wait(timeout=2)
        assert max_observed == 2

        # Enqueue waiting jobs: user 1 (1st queued), user 3 (1st queued), user 4 (1st queued) -> queue full (3)
        j3 = q.submit(user_id=1, code="u1_b")
        assert j3.status == "queued"
        assert q.get_queue_position(j3.job_id) == 1

        # User 1 already has 2 active (j1 running + j3 queued) -> per-user limit blocks 3rd
        with pytest.raises(UserConcurrencyLimitError):
            q.submit(user_id=1, code="u1_c")

        j4 = q.submit(user_id=3, code="u3_a")
        j5 = q.submit(user_id=4, code="u4_a")

        # Waiting queue now has 3 jobs -> global queue full blocks user 5
        with pytest.raises(QueueFullError):
            q.submit(user_id=5, code="u5_a")

        # Cancel j5 while queued -> never executes
        cancelled = q.cancel_job(j5.job_id)
        assert cancelled is not None and cancelled.status == "cancelled"

        # Release running jobs and wait for remaining queued jobs
        release_gate.set()
        for job in (j1, j2, j3, j4):
            assert job.done_event.wait(timeout=3)
            assert job.status == "completed"
            assert job.result == {"stdout": job.code, "stderr": "", "exit_code": 0}

        # Exactly-once guarantee & cancelled job never executed
        assert execution_counts == {"u1_a": 1, "u2_a": 1, "u1_b": 1, "u3_a": 1, "u4_a": 0} or execution_counts == {
            "u1_a": 1,
            "u2_a": 1,
            "u1_b": 1,
            "u3_a": 1,
        }
        assert "u4_a" not in execution_counts

        # Cancelling an already-completed job raises JobConflictError
        with pytest.raises(JobConflictError):
            q.cancel_job(j1.job_id)

        # Infrastructure failure marks job failed without retrying
        j_fail = q.submit(user_id=6, code="FAIL_INFRA")
        assert j_fail.done_event.wait(timeout=3)
        assert j_fail.status == "failed"
        assert "Docker down" in (j_fail.error or "")

        # Round-robin fairness: when slot is blocked, u10 queues 2 jobs, u20 queues 1 job;
        # after u10's 1st queued job runs, u20 runs before u10's 2nd queued job
        release_gate.clear()
        two_running.clear()
        start_order.clear()
        b1 = q.submit(user_id=98, code="blk1")
        b2 = q.submit(user_id=99, code="blk2")
        assert two_running.wait(timeout=2)
        f1 = q.submit(user_id=10, code="u10_1")
        f2 = q.submit(user_id=10, code="u10_2")
        f3 = q.submit(user_id=20, code="u20_1")
        release_gate.set()
        for job in (b1, b2, f1, f2, f3):
            assert job.done_event.wait(timeout=3)
        assert start_order.index("u20_1") < start_order.index("u10_2")
    finally:
        q.shutdown()


def test_execution_queue_endpoints_cancellation_and_cleanup(client: TestClient):
    import threading
    import time

    stu1 = _auth_header(client, "24091A0501", "student123")
    stu2 = _auth_header(client, "24091A0502", "student123")

    # Queue status endpoint
    qs = client.get("/queue/status", headers=stu1)
    assert qs.status_code == 200
    assert qs.json()["max_concurrent"] >= 1
    assert qs.json()["max_queue_size"] >= 1
    assert qs.json()["max_active_per_user"] >= 1

    # Unknown job -> 404
    assert client.get("/jobs/nonexistent", headers=stu1).status_code == 404
    assert client.post("/jobs/nonexistent/cancel", headers=stu1).status_code == 404

    # Start a real long-running container via execution_queue, inspect status, and cancel it
    stu1_id = client.get("/me", headers=stu1).json()["id"]
    job = main.execution_queue.submit(
        user_id=stu1_id,
        code="import time\nprint('started', flush=True)\ntime.sleep(10)\n",
    )
    # Wait briefly until running
    deadline = time.monotonic() + 5
    while job.status == "queued" and time.monotonic() < deadline:
        time.sleep(0.05)

    # Other student cannot inspect or cancel stu1's job
    assert client.get(f"/jobs/{job.job_id}", headers=stu2).status_code == 403
    assert client.post(f"/jobs/{job.job_id}/cancel", headers=stu2).status_code == 403

    # Owner inspects and cancels running job
    st_resp = client.get(f"/jobs/{job.job_id}", headers=stu1)
    assert st_resp.status_code == 200
    assert st_resp.json()["status"] in ("queued", "running")

    cancel_resp = client.post(f"/jobs/{job.job_id}/cancel", headers=stu1)
    assert cancel_resp.status_code == 200
    assert job.done_event.wait(timeout=5)
    assert job.status == "cancelled"
    assert client.get(f"/jobs/{job.job_id}", headers=stu1).json()["status"] == "cancelled"

    # Cancelling again returns 409 Conflict
    assert client.post(f"/jobs/{job.job_id}/cancel", headers=stu1).status_code == 409

    # No leftover lab-run-* containers remain after cancellation
    leftover = subprocess.check_output(
        ["docker", "ps", "-a", "--filter", "name=lab-run-", "--format", "{{.Names}}"],
        text=True,
    ).strip()
    assert leftover == "", f"Leftover sandbox containers: {leftover}"


# --- Auth Upgrade Tests ---


def test_auth_activation_password_policy_and_cli_script(client: TestClient, monkeypatch):
    from datetime import timedelta
    import issue_auth_code
    from auth_models import AuthCode
    from models import utc_now

    adm = _auth_header(client, "ADMIN001", "admin123")

    # 1. Admin API issues activation code; stored bcrypt-hashed, never plaintext
    issued = client.post(
        "/admin/auth/codes",
        headers=adm,
        json={"reg_no": "24091A0501", "purpose": "activation", "ttl_minutes": 60},
    )
    assert issued.status_code == 201, issued.text
    code1 = issued.json()["code"]

    session = client.test_session_local()
    try:
        rows = session.query(AuthCode).filter(AuthCode.purpose == "activation").all()
        assert len(rows) == 1
        assert code1 not in rows[0].code_hash
        assert rows[0].code_hash.startswith("$2")
    finally:
        session.close()

    # 2. Password policy rejects short, reg_no-containing, and common passwords
    for weak in ("short123", "My24091A0501Pass!", "password123", "aaaaaaaaaa"):
        r_weak = client.post(
            "/auth/activate",
            json={"identifier": "24091A0501", "code": code1, "new_password": weak},
        )
        assert r_weak.status_code == 422, f"Expected 422 for weak password {weak}: {r_weak.text}"

    # 3. Wrong code rejected
    assert (
        client.post(
            "/auth/activate",
            json={"identifier": "24091A0501", "code": "WRONG-CODE-0000", "new_password": "Strong#Password2026"},
        ).status_code
        == 400
    )

    # 4. Expired code rejected
    session = client.test_session_local()
    try:
        row = session.query(AuthCode).first()
        row.expires_at = utc_now() - timedelta(minutes=1)
        session.commit()
    finally:
        session.close()

    assert (
        client.post(
            "/auth/activate",
            json={"identifier": "24091A0501", "code": code1, "new_password": "Strong#Password2026"},
        ).status_code
        == 400
    )

    # 5. CLI script issues fresh code (revoking prior unused ones)
    monkeypatch.setattr(issue_auth_code, "engine", main.engine)
    monkeypatch.setattr(issue_auth_code, "SessionLocal", main.SessionLocal)
    code2, _ = issue_auth_code.issue_code_for_reg_no("24091A0501", "activation")

    # Valid activation succeeds
    act = client.post(
        "/auth/activate",
        json={"identifier": "24091A0501", "code": code2, "new_password": "Strong#Password2026"},
    )
    assert act.status_code == 200, act.text

    # Single-use: replaying code2 fails
    assert (
        client.post(
            "/auth/activate",
            json={"identifier": "24091A0501", "code": code2, "new_password": "Another#Password2026"},
        ).status_code
        == 400
    )

    # Login works with new password and reports is_activated=True
    tok = client.post("/login", json={"identifier": "24091A0501", "password": "Strong#Password2026"})
    assert tok.status_code == 200
    me = client.get("/me", headers={"Authorization": f"Bearer {tok.json()['access_token']}"})
    assert me.status_code == 200
    assert me.json()["is_activated"] is True


def test_auth_multi_identifier_login_and_contact(client: TestClient):
    adm = _auth_header(client, "ADMIN001", "admin123")
    users = client.get("/admin/users", headers=adm).json()
    fac_id = next(u["id"] for u in users if u["reg_no"] == "FAC001")
    stu_id = next(u["id"] for u in users if u["reg_no"] == "24091A0501")

    # Set faculty email & phone
    upd = client.patch(
        f"/admin/users/{fac_id}/contact",
        headers=adm,
        json={"email": "priya.nair@rgmcet.edu.in", "phone": "+91 98765-43210"},
    )
    assert upd.status_code == 200
    assert upd.json()["email"] == "priya.nair@rgmcet.edu.in"
    assert upd.json()["phone"] == "9876543210"

    # Set student email/phone too — student still may NOT log in with non-reg_no email or phone
    client.patch(
        f"/admin/users/{stu_id}/contact",
        headers=adm,
        json={"email": "personal.stu@gmail.com", "phone": "9123456789"},
    )

    # Student: reg_no (case-insensitive) and reg_no@rgmcet.edu.in succeed
    assert client.post("/login", json={"identifier": "24091a0501", "password": "student123"}).status_code == 200
    assert client.post("/login", json={"identifier": "24091A0501@rgmcet.edu.in", "password": "student123"}).status_code == 200
    assert client.post("/login", json={"identifier": "personal.stu@gmail.com", "password": "student123"}).status_code == 401
    assert client.post("/login", json={"identifier": "9123456789", "password": "student123"}).status_code == 401

    # Faculty: reg_no, reg_no@rgmcet.edu.in, email, and phone all succeed
    for ident in ("FAC001", "fac001@rgmcet.edu.in", "PRIYA.NAIR@rgmcet.edu.in", "+91 98765 43210", "9876543210"):
        r = client.post("/login", json={"identifier": ident, "password": "faculty123"})
        assert r.status_code == 200, f"Faculty login failed for {ident}: {r.text}"


def test_auth_totp_2fa_recovery_codes_and_strict_mode(client: TestClient, monkeypatch):
    from auth_models import RecoveryCode
    from auth_security import compute_totp

    adm = _auth_header(client, "ADMIN001", "admin123")
    stu = _auth_header(client, "24091A0501", "student123")

    # Students blocked from 2FA setup
    assert client.post("/auth/2fa/setup", headers=stu).status_code == 403

    # Activate FAC001 so we can test AUTH_STRICT=true
    c_fac = client.post(
        "/admin/auth/codes",
        headers=adm,
        json={"reg_no": "FAC001", "purpose": "activation"},
    ).json()["code"]
    assert (
        client.post(
            "/auth/activate",
            json={"identifier": "FAC001", "code": c_fac, "new_password": "Faculty#Strong2026"},
        ).status_code
        == 200
    )

    monkeypatch.setenv("AUTH_STRICT", "true")

    # Unactivated student blocked under AUTH_STRICT=true
    blocked_stu = client.post("/login", json={"identifier": "24091A0501", "password": "student123"})
    assert blocked_stu.status_code == 403
    assert "activation" in blocked_stu.json()["detail"].lower()

    # Activated faculty without 2FA receives restricted 2fa_setup token
    fac_setup_login = client.post(
        "/login",
        json={"identifier": "FAC001", "password": "Faculty#Strong2026"},
    )
    assert fac_setup_login.status_code == 200
    assert fac_setup_login.json()["requires_2fa_setup"] is True
    setup_headers = {"Authorization": f"Bearer {fac_setup_login.json()['access_token']}"}

    # Restricted token cannot access /me or /experiments
    assert client.get("/me", headers=setup_headers).status_code == 403
    assert client.get("/experiments", headers=setup_headers).status_code == 403

    # Restricted token CAN run /auth/2fa/setup and /auth/2fa/confirm
    setup_resp = client.post("/auth/2fa/setup", headers=setup_headers)
    assert setup_resp.status_code == 200, setup_resp.text
    secret = setup_resp.json()["secret"]
    assert "otpauth://totp/" in setup_resp.json()["otpauth_uri"]

    # Wrong TOTP fails confirm
    assert client.post("/auth/2fa/confirm", headers=setup_headers, json={"totp_code": "000000"}).status_code == 400

    # Valid TOTP enables 2FA and returns 8 single-use recovery codes (stored hashed)
    totp_now = compute_totp(secret)
    conf = client.post("/auth/2fa/confirm", headers=setup_headers, json={"totp_code": totp_now})
    assert conf.status_code == 200, conf.text
    rec_codes = conf.json()["recovery_codes"]
    assert len(rec_codes) == 8

    session = client.test_session_local()
    try:
        db_recs = session.query(RecoveryCode).all()
        assert len(db_recs) == 8
        assert all(rc not in r.code_hash for r in db_recs for rc in rec_codes)
    finally:
        session.close()

    # Login now requires 2FA code
    assert client.post("/login", json={"identifier": "FAC001", "password": "Faculty#Strong2026"}).status_code == 401
    # Login succeeds with valid TOTP
    ok_totp = client.post(
        "/login",
        json={"identifier": "FAC001", "password": "Faculty#Strong2026", "totp_code": compute_totp(secret)},
    )
    assert ok_totp.status_code == 200
    assert ok_totp.json()["requires_2fa_setup"] is False
    fac_headers = {"Authorization": f"Bearer {ok_totp.json()['access_token']}"}
    assert client.get("/me", headers=fac_headers).json()["totp_enabled"] is True

    # Login succeeds with a single-use recovery code, and replaying the same code fails
    ok_rec = client.post(
        "/login",
        json={"identifier": "FAC001", "password": "Faculty#Strong2026", "recovery_code": rec_codes[0]},
    )
    assert ok_rec.status_code == 200
    assert (
        client.post(
            "/login",
            json={"identifier": "FAC001", "password": "Faculty#Strong2026", "recovery_code": rec_codes[0]},
        ).status_code
        == 401
    )

    # Disable 2FA
    dis = client.post(
        "/auth/2fa/disable",
        headers=fac_headers,
        json={"current_password": "Faculty#Strong2026", "totp_code": compute_totp(secret)},
    )
    assert dis.status_code == 200
    assert client.get("/me", headers=fac_headers).json()["totp_enabled"] is False


def test_auth_logout_password_change_reset_rate_limit_and_security_events(client: TestClient, monkeypatch):
    from auth import decode_access_token

    adm = _auth_header(client, "ADMIN001", "admin123")

    # 1. Role-based default token lifetimes (student 5h, faculty 4h, admin 30m) & logout revocation
    login1 = client.post("/login", json={"identifier": "24091A0501", "password": "student123"})
    assert login1.status_code == 200
    assert login1.json()["expires_in"] == 18000
    stu_claims = decode_access_token(login1.json()["access_token"])
    assert stu_claims["exp"] - stu_claims["iat"] == 18000

    fac_login = client.post("/login", json={"identifier": "FAC001", "password": "faculty123"})
    assert fac_login.status_code == 200
    assert fac_login.json()["expires_in"] == 14400
    fac_claims = decode_access_token(fac_login.json()["access_token"])
    assert fac_claims["exp"] - fac_claims["iat"] == 14400

    adm_login = client.post("/login", json={"identifier": "ADMIN001", "password": "admin123"})
    assert adm_login.status_code == 200
    assert adm_login.json()["expires_in"] == 1800
    adm_claims = decode_access_token(adm_login.json()["access_token"])
    assert adm_claims["exp"] - adm_claims["iat"] == 1800

    h1 = {"Authorization": f"Bearer {login1.json()['access_token']}"}
    assert client.get("/me", headers=h1).status_code == 200
    assert client.post("/auth/logout", headers=h1).status_code == 200
    assert client.get("/me", headers=h1).status_code == 401

    # 2. Password change revokes ALL active tokens (token_version bump)
    h2 = _auth_header(client, "24091A0501", "student123")
    h3 = _auth_header(client, "24091A0501", "student123")
    chg = client.post(
        "/auth/change-password",
        headers=h2,
        json={"current_password": "student123", "new_password": "Changed#Password2026"},
    )
    assert chg.status_code == 200
    assert client.get("/me", headers=h2).status_code == 401
    assert client.get("/me", headers=h3).status_code == 401

    # 3. Persistent lockout + admin password reset clears lockout & revokes old tokens
    h_before_reset = _auth_header(client, "24091A0501", "Changed#Password2026")
    for _ in range(5):
        client.post("/login", json={"identifier": "24091A0501", "password": "wrong"})
    assert client.post("/login", json={"identifier": "24091A0501", "password": "Changed#Password2026"}).status_code == 429

    reset_code = client.post(
        "/admin/auth/codes",
        headers=adm,
        json={"reg_no": "24091A0501", "purpose": "password_reset"},
    ).json()["code"]
    rst = client.post(
        "/auth/password-reset",
        json={"identifier": "24091A0501", "code": reset_code, "new_password": "Reset#Password2026"},
    )
    assert rst.status_code == 200
    assert client.get("/me", headers=h_before_reset).status_code == 401
    assert client.post("/login", json={"identifier": "24091A0501", "password": "Reset#Password2026"}).status_code == 200

    # 4. Security events logged without leaking any secrets
    events = client.get("/admin/security-events?limit=100", headers=adm)
    assert events.status_code == 200
    event_types = {e["event_type"] for e in events.json()}
    assert {"login_success", "login_failed", "logout", "password_changed", "password_reset", "auth_code_issued"}.issubset(event_types)
    raw_dump = str(events.json())
    for secret_val in ("Changed#Password2026", "Reset#Password2026", reset_code, "student123"):
        assert secret_val not in raw_dump

    # 5. Auth rate limiting returns 429 when burst limit exceeded
    from auth_security import reset_rate_limits

    reset_rate_limits()
    monkeypatch.setenv("AUTH_RATE_LIMIT_PER_MIN", "3")
    for _ in range(3):
        r = client.post("/login", json={"identifier": "24091A0502", "password": "student123"})
        assert r.status_code == 200
    limited = client.post("/login", json={"identifier": "24091A0502", "password": "student123"})
    assert limited.status_code == 429


def test_setup_default_batch_auto_scope_password_rotation_and_record_flow(client: TestClient, tmp_path):
    import csv
    from auth_security import validate_password_strength
    from rotate_default_passwords import rotate_default_student_passwords
    from setup_default_batch import setup_default_batch

    csv_path = tmp_path / "students.csv"
    csv_path.write_text(
        "reg_no,name\n24091A0501,Student One\n24091A0599,New CSV Student\n",
        encoding="utf-8",
    )

    session = client.test_session_local()
    try:
        # 1. setup_default_batch is idempotent and places CSV students, FAC001, and experiments in CSE-III
        s1 = setup_default_batch(session, csv_path=csv_path, batch_name="CSE-III")
        assert s1["lab_code"] == "CS301"
        assert s1["batch_name"] == "CSE-III"
        assert s1["students_created"] == 1
        assert s1["enrollments_created"] == 2
        assert s1["experiments_scoped"] == 2

        s2 = setup_default_batch(session, csv_path=csv_path, batch_name="CSE-III")
        assert s2["students_created"] == 0
        assert s2["enrollments_created"] == 0
        assert s2["enrollments_existing"] == 2
        assert s2["experiments_scoped"] == 0

        # 2. Rotate default student passwords to unique strong random ones saved in passwords.csv
        pw_csv = tmp_path / "passwords.csv"
        rot1 = rotate_default_student_passwords(session, output_csv=pw_csv, max_workers=2)
        assert rot1["rotated_count"] == 3  # 24091A0501, 24091A0502, 24091A0599
        assert pw_csv.exists()

        with pw_csv.open("r", encoding="utf-8", newline="") as handle:
            pw_rows = {r["reg_no"]: r["password"] for r in csv.DictReader(handle)}
        assert set(pw_rows.keys()) == {"24091A0501", "24091A0502", "24091A0599"}
        assert len(set(pw_rows.values())) == 3
        for reg_no, pw in pw_rows.items():
            validate_password_strength(pw, reg_no)

        # Re-running rotation skips already-rotated accounts and preserves passwords.csv
        rot2 = rotate_default_student_passwords(session, output_csv=pw_csv, max_workers=2)
        assert rot2["rotated_count"] == 0
        with pw_csv.open("r", encoding="utf-8", newline="") as handle:
            pw_rows_after = {r["reg_no"]: r["password"] for r in csv.DictReader(handle)}
        assert pw_rows_after == pw_rows
    finally:
        session.close()

    # Old default password no longer works; new random password works
    assert client.post("/login", json={"reg_no": "24091A0501", "password": "student123"}).status_code == 401
    stu = _auth_header(client, "24091A0501", pw_rows["24091A0501"])
    fac = _auth_header(client, "FAC001", "faculty123")
    adm = _auth_header(client, "ADMIN001", "admin123")

    # 3. POST /experiments auto-uses single active assignment when lab_id and batch_id are omitted
    created = client.post(
        "/experiments",
        headers=fac,
        json={
            "number": 3,
            "title": "Auto Scoped Exp",
            "aim": "Test auto scope",
            "description": "Created without explicit lab_id/batch_id",
            "algorithm": "Step 1: print OK",
            "experiment_date": "2026-07-20",
        },
    )
    assert created.status_code == 201, created.text
    exp_id = created.json()["id"]
    assert created.json()["lab_id"] == s1["lab_id"]
    assert created.json()["batch_id"] == s1["batch_id"]

    # Partial scope (batch_id without lab_id, or lab_id without batch_id) -> 400
    assert (
        client.post(
            "/experiments",
            headers=fac,
            json={
                "number": 4,
                "title": "Partial Scope",
                "aim": "a",
                "description": "d",
                "algorithm": "alg",
                "experiment_date": "2026-07-21",
                "batch_id": s1["batch_id"],
            },
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/experiments",
            headers=fac,
            json={
                "number": 4,
                "title": "Lab Only Scope",
                "aim": "a",
                "description": "d",
                "algorithm": "alg",
                "experiment_date": "2026-07-21",
                "lab_id": s1["lab_id"],
            },
        ).status_code
        == 400
    )

    # With two active labs, omitting lab_id/batch_id -> 400
    l2 = client.post(
        "/admin/labs",
        headers=adm,
        json={"code": "CS302", "name": "Second Lab", "branch": "CSE", "year": "III", "semester": "II", "academic_year": "2026-27"},
    ).json()
    b2 = client.post(
        "/admin/batches",
        headers=adm,
        json={"name": "CSE-IV", "branch": "CSE", "year": "IV", "semester": "I", "academic_year": "2026-27"},
    ).json()
    fac_id = next(u["id"] for u in client.get("/admin/users?role=faculty", headers=adm).json() if u["reg_no"] == "FAC001")
    a2 = client.post(
        "/admin/assignments",
        headers=adm,
        json={"faculty_id": fac_id, "lab_id": l2["id"], "batch_id": b2["id"]},
    ).json()
    assert (
        client.post(
            "/experiments",
            headers=fac,
            json={
                "number": 5,
                "title": "Ambiguous Scope",
                "aim": "a",
                "description": "d",
                "algorithm": "alg",
                "experiment_date": "2026-07-22",
            },
        ).status_code
        == 400
    )
    client.patch(f"/admin/assignments/{a2['id']}", headers=adm, json={"is_active": False})

    # 4. Full student flow with rotated password: submit -> faculty approve -> record PDF download
    sub = client.post(
        f"/experiments/{exp_id}/submit",
        headers=stu,
        json={"code": "print('OK')", "result": "Printed OK."},
    )
    assert sub.status_code == 200, sub.text
    sub_id = sub.json()["id"]

    appr = client.patch(
        f"/submissions/{sub_id}/review",
        headers=fac,
        json={"status": "approved", "comment": "Approved."},
    )
    assert appr.status_code == 200, appr.text

    # Lock the other experiments in CS301 so Exp 3 is the only unlocked one, then download PDF
    for other_exp in client.get("/experiments", headers=fac).json():
        if other_exp["id"] != exp_id:
            assert (
                client.put(
                    f"/experiments/{other_exp['id']}/unlock",
                    headers=fac,
                    json={"batch_id": s1["batch_id"], "is_unlocked": False},
                ).status_code
                == 200
            )

    pdf = client.get("/record/pdf", headers=stu)
    assert pdf.status_code == 200, pdf.text
    assert pdf.content.startswith(b"%PDF")


def test_import_students_updates_only_names_and_seed_preserves_them(client: TestClient, tmp_path):
    from import_students import import_students
    from models import StudentEnrollment, Submission

    info = _assign_student_to_faculty(client, "24091A0501", "FAC001")
    adm = _auth_header(client, "ADMIN001", "admin123")
    exp_id = client.get("/experiments", headers=adm).json()[0]["id"]
    _scope_experiment(client, exp_id, info["lab"]["id"], info["batch"]["id"])

    session = client.test_session_local()
    try:
        # Insert demo-named 24091A0579 and 24091A0580 with custom password hashes, a submission, and an enrollment
        s79 = User(
            name="Arun Kumar",
            reg_no="24091A0579",
            password_hash="keep_hash_79",
            role="student",
        )
        s80 = User(
            name="Meera Devi",
            reg_no="24091A0580",
            password_hash="keep_hash_80",
            role="student",
        )
        session.add_all([s79, s80])
        session.flush()
        session.add(StudentEnrollment(student_id=s79.id, batch_id=info["batch"]["id"], is_active=True))
        session.add(
            Submission(
                experiment_id=exp_id,
                student_id=s79.id,
                code="print(1)",
                output="1\n",
                stderr="",
                exit_code=0,
                result="ok",
                status="approved",
                faculty_comment="good",
            )
        )
        session.commit()

        csv_path = tmp_path / "students.csv"
        csv_path.write_text(
            "reg_no,name\n"
            "24091A0579,MEKALA GANESH KUMAR\n"
            "24091A0580,MANDLA GANESH KUMAR\n"
            "24091A0501,Student One\n",
            encoding="utf-8",
        )

        created, updated, unchanged = import_students(csv_path=csv_path, db=session)
        assert (created, updated, unchanged) == (0, 2, 1)

        # seed_users must never restore demo names
        seed_users(session)

        session.refresh(s79)
        session.refresh(s80)
        assert s79.name == "MEKALA GANESH KUMAR"
        assert s80.name == "MANDLA GANESH KUMAR"
        assert s79.password_hash == "keep_hash_79"
        assert s80.password_hash == "keep_hash_80"
        assert session.query(Submission).filter(Submission.student_id == s79.id).count() == 1
        assert session.query(StudentEnrollment).filter(StudentEnrollment.student_id == s79.id).count() == 1
    finally:
        session.close()


def test_slice2_forced_password_change_shared_lab_experiments_and_loader(client: TestClient, tmp_path):
    from load_slice2_data import apply_slice2_reset_and_load
    from models import Batch, Experiment, FacultyAssignment, Lab, StudentEnrollment, Submission

    fac_csv = tmp_path / "faculty.csv"
    fac_csv.write_text(
        "name,email,initial_password\n"
        "Dr. Alpha,alpha@rgmcet.edu.in,alpha001\n"
        "Dr. Beta,beta@rgmcet.edu.in,beta002\n",
        encoding="utf-8",
    )
    stu_csv = tmp_path / "students.csv"
    stu_csv.write_text(
        "reg_no,name\n"
        "24091A0501,Student A\n"
        "24091A0502,Student B\n",
        encoding="utf-8",
    )
    alloc_csv = tmp_path / "alloc.csv"
    alloc_csv.write_text(
        "group,subject,faculty,reg_no\n"
        "A,Machine Learning,Dr. Alpha,24091A0501\n"
        "B,Machine Learning,Dr. Beta,24091A0502\n"
        "A,Cryptography & Network Security,Dr. Beta,24091A0501\n"
        "A,Cloud Computing,Dr. Alpha,24091A0501\n",  # ignored non-ML/CNS subject
        encoding="utf-8",
    )

    session = client.test_session_local()
    try:
        summary = apply_slice2_reset_and_load(
            session,
            faculty_csv=fac_csv,
            students_csv=stu_csv,
            alloc_csv=alloc_csv,
        )
        assert summary["faculty_imported"] == 2
        assert summary["students_imported"] == 2
        assert summary["labs_created"] == 2
        assert summary["sections_created"] == 3  # ML-A-1, ML-B-1, CNS-A-1
        assert summary["enrollments_created"] == 3
        assert summary["experiments_shared"] == 2  # seeded Exp 1 and Exp 2 kept & shared on ML

        # Admin kept; old submissions cleared; students unactivated
        assert session.query(User).filter(User.role == "admin").count() == 1
        assert session.query(Submission).count() == 0
        assert all(
            not s.is_activated
            for s in session.query(User).filter(User.role == "student").all()
        )
        assert session.query(Lab).filter(Lab.semester == "II").count() == 2
        assert session.query(Batch).filter(Batch.semester == "II").count() == 3
    finally:
        session.close()

    # 1. Faculty email login with temporary initial_password requires forced password change
    fac_login = client.post("/login", json={"identifier": "alpha@rgmcet.edu.in", "password": "alpha001"})
    assert fac_login.status_code == 200, fac_login.text
    assert fac_login.json()["requires_password_change"] is True
    temp_headers = {"Authorization": f"Bearer {fac_login.json()['access_token']}"}

    # Restricted token blocked from /experiments until password is changed
    assert client.get("/experiments", headers=temp_headers).status_code == 403

    chg = client.post(
        "/auth/change-password",
        headers=temp_headers,
        json={"current_password": "alpha001", "new_password": "StrongFaculty#Pass2026"},
    )
    assert chg.status_code == 200, chg.text

    # After password change, email login returns full access token
    fac_a = _auth_header(client, "alpha@rgmcet.edu.in", "StrongFaculty#Pass2026")
    # Update Beta's password too
    b_tmp = client.post("/login", json={"identifier": "beta@rgmcet.edu.in", "password": "beta002"}).json()["access_token"]
    assert (
        client.post(
            "/auth/change-password",
            headers={"Authorization": f"Bearer {b_tmp}"},
            json={"current_password": "beta002", "new_password": "SecondFaculty#Pass2026"},
        ).status_code
        == 200
    )
    fac_b = _auth_header(client, "beta@rgmcet.edu.in", "SecondFaculty#Pass2026")

    # 2. Both ML sections share the ML experiments; faculty sees only their own section's submissions
    exps_a = client.get("/experiments", headers=fac_a).json()
    exps_b = client.get("/experiments", headers=fac_b).json()
    assert len(exps_a) == 2
    assert len(exps_b) >= 2  # Beta has ML and CNS

    # Activate 24091A0501 and 24091A0502 via admin codes to test shared ML experiment submission isolation
    adm = _auth_header(client, "ADMIN001", "admin123")
    for reg, pw in (("24091A0501", "StudentOne#Strong2026"), ("24091A0502", "StudentTwo#Strong2026")):
        code = client.post("/admin/auth/codes", headers=adm, json={"reg_no": reg, "purpose": "activation"}).json()["code"]
        assert client.post("/auth/activate", json={"identifier": reg, "code": code, "new_password": pw}).status_code == 200

    stu1 = _auth_header(client, "24091A0501", "StudentOne#Strong2026")
    stu2 = _auth_header(client, "24091A0502", "StudentTwo#Strong2026")

    # Both students in different ML sections see the shared ML experiments
    s1_exps = client.get("/experiments", headers=stu1).json()
    s2_exps = client.get("/experiments", headers=stu2).json()
    assert len(s1_exps) == 2 and len(s2_exps) == 2

    exp1_id = s1_exps[0]["id"]
    sub1 = client.post(f"/experiments/{exp1_id}/submit", headers=stu1, json={"code": "print('A')", "result": "A"}).json()
    sub2 = client.post(f"/experiments/{exp1_id}/submit", headers=stu2, json={"code": "print('B')", "result": "B"}).json()

    # Alpha (ML-A) sees only Student A; Beta (ML-B + CNS-A) sees Student B (and Student A because Beta also has CNS-A)
    alpha_subs = client.get("/submissions", headers=fac_a).json()
    assert [s["student_reg_no"] for s in alpha_subs] == ["24091A0501"]
    assert client.patch(f"/submissions/{sub2['id']}/review", headers=fac_a, json={"status": "approved", "comment": "no"}).status_code == 403
    assert client.patch(f"/submissions/{sub1['id']}/review", headers=fac_a, json={"status": "approved", "comment": "ok"}).status_code == 200


def test_student_email_otc_limits_cooldown_and_security(client: TestClient, monkeypatch):
    import re
    import auth_security
    from auth_models import AuthCode

    sent_emails = []

    class FakeSmtpSsl:
        def __init__(self, host, port, timeout=10):
            self.host = host
            self.port = port

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def login(self, user, password):
            assert user == "noreply@rgmcet.edu.in"
            assert password == "gmail-app-secret"

        def send_message(self, msg):
            sent_emails.append(
                {
                    "to": msg["To"],
                    "subject": msg["Subject"],
                    "body": msg.get_content(),
                }
            )

    monkeypatch.setenv("SMTP_USER", "noreply@rgmcet.edu.in")
    monkeypatch.setenv("SMTP_PASSWORD", "gmail-app-secret")
    monkeypatch.setattr(auth_security.smtplib, "SMTP_SSL", FakeSmtpSsl)

    # Non-student (faculty/admin) and unknown user rejected
    assert client.post("/auth/otc", json={"identifier": "FAC001", "purpose": "activation"}).status_code == 400
    assert client.post("/auth/otc", json={"identifier": "ADMIN001", "purpose": "password_reset"}).status_code == 400
    assert client.post("/auth/otc", json={"identifier": "NOPE999", "purpose": "activation"}).status_code == 400

    # Student OTC sent ONLY to <reg_no>@rgmcet.edu.in; code never returned in response
    r1 = client.post("/auth/otc", json={"identifier": "24091A0501", "purpose": "activation"})
    assert r1.status_code == 200, r1.text
    assert "24091A0501@rgmcet.edu.in" in r1.json()["detail"]
    assert len(sent_emails) == 1
    assert sent_emails[0]["to"] == "24091A0501@rgmcet.edu.in"

    m = re.search(r"([A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4})", sent_emails[0]["body"])
    assert m is not None
    otc_code = m.group(1)
    assert otc_code not in r1.json()["detail"]

    # 60s resend cooldown blocks immediate retry (429)
    r_cool = client.post("/auth/otc", json={"identifier": "24091A0501@rgmcet.edu.in", "purpose": "activation"})
    assert r_cool.status_code == 429

    # Security events never log the OTC or SMTP password
    adm = _auth_header(client, "ADMIN001", "admin123")
    events_dump = str(client.get("/admin/security-events?limit=50", headers=adm).json())
    assert otc_code not in events_dump
    assert "gmail-app-secret" not in events_dump

    # Stored hashed with 10-minute expiry
    session = client.test_session_local()
    try:
        row = session.query(AuthCode).filter(AuthCode.purpose == "activation").first()
        assert row is not None
        assert row.code_hash.startswith("$2")
        ttl_secs = (row.expires_at - row.created_at).total_seconds()
        assert 595 <= ttl_secs <= 605
    finally:
        session.close()

    # 5 wrong attempts lock out the OTC (6th attempt with the CORRECT code fails)
    for _ in range(5):
        bad = client.post(
            "/auth/activate",
            json={"identifier": "24091A0501", "code": "ZZZZ-ZZZZ-ZZZZ", "new_password": "Strong#Password2026"},
        )
        assert bad.status_code == 400

    locked_out = client.post(
        "/auth/activate",
        json={"identifier": "24091A0501", "code": otc_code, "new_password": "Strong#Password2026"},
    )
    assert locked_out.status_code == 400

    # Password reset OTC also works end-to-end
    r_rst = client.post("/auth/otc", json={"identifier": "24091A0502", "purpose": "password_reset"})
    assert r_rst.status_code == 200
    assert sent_emails[-1]["to"] == "24091A0502@rgmcet.edu.in"
    rst_code = re.search(r"([A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4})", sent_emails[-1]["body"]).group(1)
    assert (
        client.post(
            "/auth/password-reset",
            json={"identifier": "24091A0502@rgmcet.edu.in", "code": rst_code, "new_password": "ResetStrong#Pass2026"},
        ).status_code
        == 200
    )
    # Single-use: replaying reset code fails
    assert (
        client.post(
            "/auth/password-reset",
            json={"identifier": "24091A0502", "code": rst_code, "new_password": "ResetStrong#Pass2027"},
        ).status_code
        == 400
    )


def test_experiment_number_scoped_per_lab(client):
    """Experiment number 1 can exist in multiple labs, but not twice in the same lab/batch."""
    adm = _auth_header(client, "ADMIN001", "admin123")
    fac = _auth_header(client, "FAC001", "faculty123")

    # Create a second lab (CNS) and assign FAC001 to it
    lab2 = client.post(
        "/admin/labs",
        headers=adm,
        json={
            "code": "CNS99",
            "name": "Cryptography & Network Security",
            "branch": "CSE",
            "year": "III",
            "semester": "II",
            "academic_year": "2026-27",
        },
    )
    assert lab2.status_code == 201
    lab2_id = lab2.json()["id"]

    batch = client.post(
        "/admin/batches",
        headers=adm,
        json={
            "name": "CSE-CNS-A",
            "branch": "CSE",
            "year": "III",
            "semester": "II",
            "academic_year": "2026-27",
        },
    )
    assert batch.status_code == 201
    batch_id = batch.json()["id"]

    session = client.test_session_local()
    try:
        fac_user = session.query(User).filter(User.reg_no == "FAC001").first()
        fac_id = fac_user.id
    finally:
        session.close()

    assign = client.post(
        "/admin/assignments",
        headers=adm,
        json={"faculty_id": fac_id, "lab_id": lab2_id, "batch_id": batch_id},
    )
    assert assign.status_code == 201

    # Lab 1 already has Experiment 1; Lab 2 can also create Experiment 1
    exp_cns = client.post(
        "/experiments",
        headers=fac,
        json={
            "number": 1,
            "title": "Caesar Cipher",
            "aim": "Implement Caesar cipher",
            "description": "Encrypt and decrypt text",
            "algorithm": "Shift letters by key",
            "experiment_date": "2026-12-17",
            "lab_id": lab2_id,
            "batch_id": batch_id,
        },
    )
    assert exp_cns.status_code == 201

    # Duplicate Experiment 1 in the same (lab_id, batch_id) is still rejected
    dup = client.post(
        "/experiments",
        headers=fac,
        json={
            "number": 1,
            "title": "Duplicate",
            "aim": "Dup",
            "description": "Dup",
            "algorithm": "Dup",
            "experiment_date": "2026-12-17",
            "lab_id": lab2_id,
            "batch_id": batch_id,
        },
    )
    assert dup.status_code == 400
    assert "already exists" in dup.json()["detail"]


def test_slice3_timetable_unlocks_error_free_submit_lock_and_record_pdf(client, monkeypatch):
    """Verify Slice 3: timetable/holiday gating, unlocks, error-free run before submit, approved lock, and all-approved dynamic PDF."""
    from datetime import datetime, timedelta
    import main as main_mod

    info = _assign_student_to_faculty(client, "24091A0501", "FAC001")
    lab_id = info["lab"]["id"]
    batch_id = info["batch"]["id"]

    adm = _auth_header(client, "ADMIN001", "admin123")
    fac = _auth_header(client, "FAC001", "faculty123")
    stu = _auth_header(client, "24091A0501", "student123")

    # Create 2 experiments in this lab
    exps = client.get("/experiments", headers=adm).json()
    exp1_id = exps[0]["id"]
    _scope_experiment(client, exp1_id, lab_id, batch_id)
    assert client.patch(f"/experiments/{exp1_id}", headers=fac, json={"experiment_date": "2026-12-17"}).status_code == 200

    exp2 = client.post(
        "/experiments",
        headers=fac,
        json={
            "number": 2,
            "title": "Exp Two",
            "aim": "Aim 2",
            "description": "Desc 2",
            "algorithm": "Alg 2",
            "experiment_date": "2026-12-18",
            "lab_id": lab_id,
            "batch_id": batch_id,
        },
    )
    assert exp2.status_code == 201
    exp2_id = exp2.json()["id"]

    # 1. Unlock/lock filtering: locking exp2 hides it from the student
    assert client.put(f"/experiments/{exp2_id}/unlock", headers=fac, json={"batch_id": batch_id, "is_unlocked": False}).status_code == 200
    assert [e["id"] for e in client.get("/experiments", headers=stu).json()] == [exp1_id]
    assert client.get(f"/experiments/{exp2_id}", headers=stu).status_code == 403
    assert client.put(f"/experiments/{exp2_id}/unlock", headers=fac, json={"batch_id": batch_id, "is_unlocked": True}).status_code == 200
    assert len(client.get("/experiments", headers=stu).json()) == 2

    # 2. Timetable gating: active slot opens lab and returns period_end_at; holiday closes it
    now_local = datetime.now()
    start_dt = (now_local - timedelta(minutes=10)).strftime("%H:%M")
    end_dt = (now_local + timedelta(minutes=50)).strftime("%H:%M")
    if end_dt <= start_dt:
        start_dt, end_dt = "00:00", "23:59"
    tt = client.post(
        "/admin/timetable",
        headers=adm,
        json={
            "lab_id": lab_id,
            "batch_id": batch_id,
            "day_of_week": now_local.weekday(),
            "start_time": start_dt,
            "end_time": end_dt,
        },
    )
    assert tt.status_code == 201
    sess = client.get("/student/session-status", headers=stu).json()
    assert sess["timetable_configured"] is True
    assert len(sess["open_labs"]) == 1
    assert sess["period_end_at"] is not None

    hol = client.post(
        "/admin/holidays",
        headers=adm,
        json={"holiday_date": now_local.date().isoformat(), "name": "Test Holiday"},
    )
    assert hol.status_code == 201
    sess_hol = client.get("/student/session-status", headers=stu).json()
    assert sess_hol["is_holiday"] is True
    assert sess_hol["open_labs"] == []
    assert client.get("/experiments", headers=stu).json() == []

    # Remove holiday so lab is open again
    session = client.test_session_local()
    try:
        from models import Holiday
        session.query(Holiday).delete()
        session.commit()
    finally:
        session.close()

    # 3. Error-free run required before submit (mock queue execution so test works without Docker)
    async def _fake_exec(request, user_id, code, dataset_mounts=None):
        if "raise" in code:
            return {"stdout": "", "stderr": "RuntimeError", "exit_code": 1}
        return {"stdout": "ok\n", "stderr": "", "exit_code": 0}

    monkeypatch.setattr(main_mod, "_execute_via_queue", _fake_exec)

    r_bad = client.post("/run", headers=stu, json={"language": "python", "code": "raise ValueError()", "experiment_id": exp1_id})
    assert r_bad.status_code == 200 and r_bad.json()["exit_code"] == 1
    sub_fail = client.post(f"/experiments/{exp1_id}/submit", headers=stu, json={"code": "raise ValueError()", "result": "bad"})
    assert sub_fail.status_code == 400

    r_ok = client.post("/run", headers=stu, json={"language": "python", "code": "print('ok')", "experiment_id": exp1_id})
    assert r_ok.status_code == 200 and r_ok.json()["exit_code"] == 0
    sub1 = client.post(f"/experiments/{exp1_id}/submit", headers=stu, json={"code": "print('ok')", "result": "done"})
    assert sub1.status_code == 200
    assert client.patch(f"/submissions/{sub1.json()['id']}/review", headers=fac, json={"status": "approved", "comment": "ok"}).status_code == 200

    # 4. Approved submission is locked (cannot edit draft or resubmit)
    assert client.put(f"/experiments/{exp1_id}/draft", headers=stu, json={"code": "print(2)", "result": "edit"}).status_code == 400
    assert client.post(f"/experiments/{exp1_id}/submit", headers=stu, json={"code": "print(2)", "result": "edit"}).status_code == 400

    # 5. Record PDF blocked until ALL experiments in the lab are approved
    pdf_partial = client.get(f"/record/pdf?lab_id={lab_id}", headers=stu)
    assert pdf_partial.status_code == 400
    assert "all experiments" in pdf_partial.json()["detail"].lower()

    assert client.post("/run", headers=stu, json={"language": "python", "code": "print('2')", "experiment_id": exp2_id}).status_code == 200
    sub2 = client.post(f"/experiments/{exp2_id}/submit", headers=stu, json={"code": "print('2')", "result": "done2"})
    assert sub2.status_code == 200
    assert client.patch(f"/submissions/{sub2.json()['id']}/review", headers=fac, json={"status": "approved", "comment": "ok"}).status_code == 200

    pdf_ok = client.get(f"/record/pdf?lab_id={lab_id}", headers=stu)
    assert pdf_ok.status_code == 200
    assert pdf_ok.content.startswith(b"%PDF")


def test_slice4_faculty_marks_audit_reopen_similarity_reschedule_and_file(client, monkeypatch):
    """Verify Slice 4: file experiment create, sections/students, marks+audit log, reopen, similar-code warning, and reschedules."""
    import main as main_mod

    info = _assign_student_to_faculty(client, "24091A0501", "FAC001")
    _assign_student_to_faculty(client, "24091A0502", "FAC001", lab_code=info["lab"]["code"], batch_name=info["batch"]["name"])
    lab_id = info["lab"]["id"]
    batch_id = info["batch"]["id"]

    fac = _auth_header(client, "FAC001", "faculty123")
    stu1 = _auth_header(client, "24091A0501", "student123")
    stu2 = _auth_header(client, "24091A0502", "student123")

    # 1. Faculty sections & students
    secs = client.get("/faculty/sections", headers=fac)
    assert secs.status_code == 200 and len(secs.json()) >= 1
    stus = client.get("/faculty/students", headers=fac)
    assert stus.status_code == 200
    assert {s["reg_no"] for s in stus.json()} == {"24091A0501", "24091A0502"}

    # 2. Create experiment from uploaded file
    exp_file = client.post(
        "/experiments/from-file",
        headers=fac,
        data={
            "number": "10",
            "title": "File Exp",
            "aim": "Faculty Aim",
            "description": "Faculty Description",
            "algorithm": "Faculty Algorithm",
            "experiment_date": "2026-12-20",
            "lab_id": str(lab_id),
            "batch_id": str(batch_id),
        },
        files={"file": ("notes.txt", b"Reference problem statement", "text/plain")},
    )
    assert exp_file.status_code == 201
    exp_id = exp_file.json()["id"]

    # 3. Mock execution, submit nearly identical code from two students -> similar-code warning
    async def _fake_exec(request, user_id, code, dataset_mounts=None):
        return {"stdout": "42\n", "stderr": "", "exit_code": 0}

    monkeypatch.setattr(main_mod, "_execute_via_queue", _fake_exec)
    shared_code = "def solve(n):\n    total = 0\n    for i in range(n):\n        total += i\n    return total\nprint(solve(10))\n"
    assert client.post("/run", headers=stu1, json={"language": "python", "code": shared_code, "experiment_id": exp_id}).status_code == 200
    s1 = client.post(f"/experiments/{exp_id}/submit", headers=stu1, json={"code": shared_code, "result": "45"}).json()

    assert client.post("/run", headers=stu2, json={"language": "python", "code": shared_code, "experiment_id": exp_id}).status_code == 200
    client.post(f"/experiments/{exp_id}/submit", headers=stu2, json={"code": shared_code, "result": "45"})

    subs = client.get(f"/submissions?experiment_id={exp_id}", headers=fac).json()
    assert len(subs) == 2
    assert all(len(s["similar_matches"]) == 1 and s["similar_matches"][0]["similarity_percent"] >= 80 for s in subs)

    # 4. Approve with marks -> mark change logged -> update marks -> logged again
    r1 = client.patch(
        f"/submissions/{s1['id']}/review",
        headers=fac,
        json={"status": "approved", "comment": "Well done", "marks": 90},
    )
    assert r1.status_code == 200 and r1.json()["marks"] == 90

    r2 = client.patch(
        f"/submissions/{s1['id']}/review",
        headers=fac,
        json={"status": "approved", "comment": "Adjusted", "marks": 95},
    )
    assert r2.status_code == 200 and r2.json()["marks"] == 95

    logs = client.get(f"/submissions/{s1['id']}/mark-logs", headers=fac).json()
    assert len(logs) == 2
    assert logs[0]["old_marks"] == 90 and logs[0]["new_marks"] == 95
    assert logs[1]["old_marks"] is None and logs[1]["new_marks"] == 90

    # 5. Reopen locked approved submission -> student can resubmit
    reopen = client.post(f"/submissions/{s1['id']}/reopen", headers=fac, json={"comment": "Add edge case"})
    assert reopen.status_code == 200 and reopen.json()["status"] == "changes_requested"
    assert client.post(f"/experiments/{exp_id}/submit", headers=stu1, json={"code": shared_code, "result": "45 updated"}).status_code == 200

    # 6. Faculty reschedule / makeup session
    resched = client.post(
        "/faculty/reschedules",
        headers=fac,
        json={
            "lab_id": lab_id,
            "batch_id": batch_id,
            "override_date": "2026-12-31",
            "start_time": "14:00",
            "end_time": "16:00",
            "override_type": "makeup",
            "note": "Holiday makeup",
        },
    )
    assert resched.status_code == 201
    assert len(client.get("/faculty/reschedules", headers=fac).json()) >= 1


def test_slice5_admin_users_substitutes_assignment_import_progress_and_activity_log(client):
    """Verify Slice 5: admin user create, substitutes, assignment CSV import, timetable/holiday delete, progress, and activity log."""
    from datetime import datetime

    adm = _auth_header(client, "ADMIN001", "admin123")

    # 1. Create individual student and faculty users
    u_stu = client.post(
        "/admin/users",
        headers=adm,
        json={"reg_no": "24091A0599", "name": "New Student", "role": "student", "email": "24091a0599@rgmcet.edu.in"},
    )
    assert u_stu.status_code == 201
    u_fac = client.post(
        "/admin/users",
        headers=adm,
        json={"reg_no": "FAC099", "name": "Substitute Prof", "role": "faculty", "email": "subprof@rgmcet.edu.in"},
    )
    assert u_fac.status_code == 201
    fac99_id = u_fac.json()["id"]

    # 2. Create lab & batch, then import faculty assignment via CSV
    lab = client.post(
        "/admin/labs",
        headers=adm,
        json={"code": "CNS55", "name": "CNS Lab", "branch": "CSE", "year": "III", "semester": "II", "academic_year": "2026-27"},
    ).json()
    batch = client.post(
        "/admin/batches",
        headers=adm,
        json={"name": "CSE-S5", "branch": "CSE", "year": "III", "semester": "II", "academic_year": "2026-27"},
    ).json()

    csv_bytes = b"faculty_email,lab_code,batch_name\nsubprof@rgmcet.edu.in,CNS55,CSE-S5\n"
    imp = client.post(
        "/admin/assignments/import",
        headers=adm,
        files={"file": ("assign.csv", csv_bytes, "text/csv")},
    )
    assert imp.status_code == 200
    assert imp.json()["created"] == 1

    # 3. Assign substitute and verify faculty_sections includes it for today
    today_str = datetime.now().date().isoformat()
    sub_res = client.post(
        "/admin/substitutes",
        headers=adm,
        json={
            "lab_id": lab["id"],
            "batch_id": batch["id"],
            "substitute_faculty_id": fac99_id,
            "override_date": today_str,
            "start_time": "09:00",
            "end_time": "12:00",
            "note": "Cover class",
        },
    )
    assert sub_res.status_code == 201
    sub_id = sub_res.json()["id"]
    assert len(client.get("/admin/substitutes", headers=adm).json()) >= 1

    # 4. Progress & unified activity log
    prog = client.get("/admin/progress", headers=adm)
    assert prog.status_code == 200
    assert any(p["lab_code"] == "CNS55" and p["batch_name"] == "CSE-S5" for p in prog.json())

    act = client.get("/admin/activity-log?limit=20", headers=adm)
    assert act.status_code == 200 and len(act.json()) >= 1

    # 5. Cleanup delete endpoints (substitute, timetable, holiday)
    assert client.delete(f"/admin/substitutes/{sub_id}", headers=adm).status_code == 204
    tt = client.post(
        "/admin/timetable",
        headers=adm,
        json={"lab_id": lab["id"], "batch_id": batch["id"], "day_of_week": 0, "start_time": "09:00", "end_time": "12:00"},
    )
    assert tt.status_code == 201
    assert client.delete(f"/admin/timetable/{tt.json()['id']}", headers=adm).status_code == 204
    hol = client.post("/admin/holidays", headers=adm, json={"holiday_date": "2026-12-25", "name": "Christmas"})
    assert hol.status_code == 201
    assert client.delete(f"/admin/holidays/{hol.json()['id']}", headers=adm).status_code == 204


def test_section_scoped_experiments_same_number_and_section_record_pdf(client, monkeypatch):
    """Faculty-created experiments belong to one section, allow same number across sections, and record PDF counts only own section."""
    import main as main_mod

    adm = _auth_header(client, "ADMIN001", "admin123")
    lab = client.post(
        "/admin/labs",
        headers=adm,
        json={"code": "SECLAB", "name": "Section Scoped Lab", "branch": "CSE", "year": "III", "semester": "II", "academic_year": "2026-27"},
    ).json()
    b_a = client.post(
        "/admin/batches",
        headers=adm,
        json={"name": "SEC-A", "branch": "CSE", "year": "III", "semester": "II", "academic_year": "2026-27"},
    ).json()
    b_b = client.post(
        "/admin/batches",
        headers=adm,
        json={"name": "SEC-B", "branch": "CSE", "year": "III", "semester": "II", "academic_year": "2026-27"},
    ).json()

    fac_a_user = client.post("/admin/users", headers=adm, json={"reg_no": "SECFAC1", "name": "Fac A", "role": "faculty", "initial_password": "FacA#Strong2026"}).json()
    fac_b_user = client.post("/admin/users", headers=adm, json={"reg_no": "SECFAC2", "name": "Fac B", "role": "faculty", "initial_password": "FacB#Strong2026"}).json()
    stu_a_user = client.post("/admin/users", headers=adm, json={"reg_no": "SECSTU1", "name": "Stu A", "role": "student", "initial_password": "StuA#Strong2026"}).json()
    stu_b_user = client.post("/admin/users", headers=adm, json={"reg_no": "SECSTU2", "name": "Stu B", "role": "student", "initial_password": "StuB#Strong2026"}).json()

    # Complete forced password change
    for reg, pw in (("SECFAC1", "FacA#Strong2026"), ("SECFAC2", "FacB#Strong2026"), ("SECSTU1", "StuA#Strong2026"), ("SECSTU2", "StuB#Strong2026")):
        tok = client.post("/login", json={"identifier": reg, "password": pw}).json()["access_token"]
        assert client.post("/auth/change-password", headers={"Authorization": f"Bearer {tok}"}, json={"current_password": pw, "new_password": pw + "!"}).status_code == 200

    fac_a = _auth_header(client, "SECFAC1", "FacA#Strong2026!")
    fac_b = _auth_header(client, "SECFAC2", "FacB#Strong2026!")
    stu_a = _auth_header(client, "SECSTU1", "StuA#Strong2026!")
    stu_b = _auth_header(client, "SECSTU2", "StuB#Strong2026!")

    # Assign FAC_A to both SEC-A and SEC-B; FAC_B to SEC-B only
    client.post("/admin/assignments", headers=adm, json={"faculty_id": fac_a_user["id"], "lab_id": lab["id"], "batch_id": b_a["id"]})
    client.post("/admin/assignments", headers=adm, json={"faculty_id": fac_a_user["id"], "lab_id": lab["id"], "batch_id": b_b["id"]})
    client.post("/admin/assignments", headers=adm, json={"faculty_id": fac_b_user["id"], "lab_id": lab["id"], "batch_id": b_b["id"]})
    client.post("/admin/enrollments", headers=adm, json={"student_id": stu_a_user["id"], "batch_id": b_a["id"]})
    client.post("/admin/enrollments", headers=adm, json={"student_id": stu_b_user["id"], "batch_id": b_b["id"]})

    # Multi-section faculty must specify section (batch_id)
    assert client.post("/experiments", headers=fac_a, json={"number": 1, "title": "T", "aim": "A", "description": "D", "algorithm": "Alg", "experiment_date": "2026-12-30", "lab_id": lab["id"]}).status_code == 400

    # FAC_A creates Exp 1 in SEC-A; FAC_B creates Exp 1 in SEC-B (same number allowed in different sections)
    e_a = client.post("/experiments", headers=fac_a, json={"number": 1, "title": "Sec A Exp 1", "aim": "A", "description": "D", "algorithm": "Alg", "experiment_date": "2026-12-30", "lab_id": lab["id"], "batch_id": b_a["id"]})
    assert e_a.status_code == 201
    e_b1 = client.post("/experiments", headers=fac_b, json={"number": 1, "title": "Sec B Exp 1", "aim": "A", "description": "D", "algorithm": "Alg", "experiment_date": "2026-12-30", "lab_id": lab["id"], "batch_id": b_b["id"]})
    assert e_b1.status_code == 201
    e_b2 = client.post("/experiments", headers=fac_b, json={"number": 2, "title": "Sec B Exp 2", "aim": "A", "description": "D", "algorithm": "Alg", "experiment_date": "2026-12-30", "lab_id": lab["id"], "batch_id": b_b["id"]})
    assert e_b2.status_code == 201

    # Visibility: FAC_A sees only e_a (not FAC_B's experiments even in SEC-B); Stu A sees only e_a with lab_code
    assert [e["id"] for e in client.get("/experiments", headers=fac_a).json()] == [e_a.json()["id"]]
    assert {e["id"] for e in client.get("/experiments", headers=fac_b).json()} == {e_b1.json()["id"], e_b2.json()["id"]}
    assert client.get(f"/experiments/{e_b1.json()['id']}", headers=fac_a).status_code == 403
    stu_a_exps = client.get("/experiments", headers=stu_a).json()
    assert [e["id"] for e in stu_a_exps] == [e_a.json()["id"]]
    assert stu_a_exps[0]["lab_code"] == "SECLAB"
    assert client.get(f"/experiments/{e_b1.json()['id']}", headers=stu_a).status_code == 403
    assert [e["id"] for e in client.get("/experiments", headers=stu_b).json()] == [e_b1.json()["id"], e_b2.json()["id"]]

    # Record PDF for Stu A succeeds when SEC-A's Exp 1 is approved, ignoring SEC-B's unapproved Exp 1 & 2
    async def _fake_exec(request, user_id, code, dataset_mounts=None):
        return {"stdout": "ok\n", "stderr": "", "exit_code": 0}

    monkeypatch.setattr(main_mod, "_execute_via_queue", _fake_exec)
    sub = client.post(f"/experiments/{e_a.json()['id']}/submit", headers=stu_a, json={"code": "print('ok')", "result": "ok"}).json()
    assert client.patch(f"/submissions/{sub['id']}/review", headers=fac_a, json={"status": "approved", "comment": "ok"}).status_code == 200
    pdf = client.get(f"/record/pdf?lab_id={lab['id']}", headers=stu_a)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")


def test_approved_experiment_stays_in_record_even_if_later_locked(client, monkeypatch):
    """Approved experiments remain included in the student's record PDF even if later locked."""
    import main as main_mod

    info = _assign_student_to_faculty(client, "24091A0501", "FAC001")
    lab_id = info["lab"]["id"]
    batch_id = info["batch"]["id"]

    adm = _auth_header(client, "ADMIN001", "admin123")
    fac = _auth_header(client, "FAC001", "faculty123")
    stu = _auth_header(client, "24091A0501", "student123")

    exp_id = client.get("/experiments", headers=adm).json()[0]["id"]
    _scope_experiment(client, exp_id, lab_id, batch_id)
    assert client.patch(f"/experiments/{exp_id}", headers=fac, json={"experiment_date": "2026-12-30"}).status_code == 200

    async def _fake_exec(request, user_id, code, dataset_mounts=None):
        return {"stdout": "ok\n", "stderr": "", "exit_code": 0}

    monkeypatch.setattr(main_mod, "_execute_via_queue", _fake_exec)
    sub = client.post(f"/experiments/{exp_id}/submit", headers=stu, json={"code": "print('ok')", "result": "ok"}).json()
    assert client.patch(f"/submissions/{sub['id']}/review", headers=fac, json={"status": "approved", "comment": "ok"}).status_code == 200

    # Lock the approved experiment; record PDF must still include it and succeed
    assert client.put(f"/experiments/{exp_id}/unlock", headers=fac, json={"batch_id": batch_id, "is_unlocked": False}).status_code == 200
    pdf = client.get(f"/record/pdf?lab_id={lab_id}", headers=stu)
    assert pdf.status_code == 200
    assert pdf.content.startswith(b"%PDF")
