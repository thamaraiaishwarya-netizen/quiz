"""Automated tests for Smart Quiz Management System."""

from __future__ import annotations

import concurrent.futures
import os

import pytest

from app import create_app
from storage import JSONStorage


@pytest.fixture()
def temp_env(tmp_path):
    data_dir = tmp_path / "data"
    store = JSONStorage(str(data_dir))
    app = create_app(custom_storage=store)
    app.config["TESTING"] = True
    return app, store, data_dir


def test_auto_created_json_files_and_no_static_exposure(temp_env):
    app, _store, data_dir = temp_env
    for fname in ("students.json", "questions.json", "results.json", "staff.json"):
        assert (data_dir / fname).exists()

    client = app.test_client()
    # Ensure JSON files in data/ are never exposed publicly via URLs
    assert client.get("/data/questions.json").status_code == 404
    assert client.get("/data/staff.json").status_code == 404
    assert client.get("/static/../data/questions.json").status_code in (400, 404)


def test_registration_quiz_answers_not_leaked_and_server_scoring(temp_env):
    app, store, _data_dir = temp_env
    client = app.test_client()

    # Load registration page to obtain form_token
    reg_get = client.get("/register")
    assert reg_get.status_code == 200
    html = reg_get.get_data(as_text=True)
    token_marker = 'name="form_token" value="'
    start = html.index(token_marker) + len(token_marker)
    end = html.index('"', start)
    form_token = html[start:end]

    # Submit registration
    reg_post = client.post(
        "/register",
        data={
            "student_name": "Arun",
            "student_id": "STU001",
            "staff_name": "Kumar",
            "domain": "Python",
            "date_time": "2026-12-02T10:30",
            "form_token": form_token,
        },
        follow_redirects=False,
    )
    assert reg_post.status_code == 302
    quiz_location = reg_post.headers["Location"]
    attempt_id = quiz_location.rstrip("/").split("/")[-1]
    assert attempt_id.startswith("QUIZ")

    # Duplicate form submission with same token should reuse the same attempt, not create a second
    dup_post = client.post(
        "/register",
        data={
            "student_name": "Arun",
            "student_id": "STU001",
            "staff_name": "Kumar",
            "domain": "Python",
            "date_time": "2026-12-02T10:30",
            "form_token": form_token,
        },
        follow_redirects=False,
    )
    assert dup_post.status_code == 302
    assert dup_post.headers["Location"].endswith(attempt_id)
    assert len(store.read_json("students.json")) == 1

    # Load quiz page and verify correct_answer is never sent to browser
    quiz_page = client.get(quiz_location)
    assert quiz_page.status_code == 200
    quiz_html = quiz_page.get_data(as_text=True)
    assert "correct_answer" not in quiz_html
    assert "Which keyword is used to define a function in Python?" in quiz_html

    # Answer 8 out of 10 Python questions correctly
    py_questions = store.read_json("questions.json")["Python"]
    answers = {}
    for idx, q in enumerate(py_questions):
        if idx < 8:
            answers[q["id"]] = q["correct_answer"]
        else:
            wrong_opt = next(opt for opt in q["options"] if opt != q["correct_answer"])
            answers[q["id"]] = wrong_opt

    submit_resp = client.post(
        f"/quiz/{attempt_id}/submit",
        json={"attempt_id": attempt_id, "answers": answers, "auto_submitted": False},
    )
    assert submit_resp.status_code == 200
    payload = submit_resp.get_json()
    assert payload["success"] is True

    # Duplicate quiz submission must NOT create a second result
    dup_submit = client.post(
        f"/quiz/{attempt_id}/submit",
        json={"attempt_id": attempt_id, "answers": {}, "auto_submitted": True},
    )
    assert dup_submit.status_code == 200
    results = store.read_json("results.json")
    assert len(results) == 1
    assert results[0]["obtained_marks"] == 8
    assert results[0]["total_marks"] == 10
    assert results[0]["percentage"] == 80
    assert results[0]["status"] == "Pass"

    # Visiting quiz URL again after completion redirects to result
    revisit = client.get(quiz_location, follow_redirects=False)
    assert revisit.status_code == 302
    assert f"/result/{attempt_id}" in revisit.headers["Location"]

    # Result HTML & PDF endpoints work
    res_page = client.get(f"/result/{attempt_id}")
    assert res_page.status_code == 200
    assert "Arun" in res_page.get_data(as_text=True)

    pdf_resp = client.get(f"/result/{attempt_id}/pdf")
    assert pdf_resp.status_code == 200
    assert pdf_resp.mimetype == "application/pdf"
    assert pdf_resp.data.startswith(b"%PDF")


def test_staff_auth_dashboard_filters_csv_and_persistence(temp_env):
    app, store, data_dir = temp_env
    py_questions = store.read_json("questions.json")["Python"]
    attempt, _ = store.register_student_attempt(
        student_name="Meera",
        student_id="STU002",
        staff_name="Priya",
        domain="Python",
        scheduled_datetime="2026-12-02 11:00",
        question_ids=[q["id"] for q in py_questions],
    )
    store.save_quiz_result_once(
        attempt["attempt_id"],
        {q["id"]: q["correct_answer"] for q in py_questions},
    )

    # Simulate server restart by creating a new storage + app instance on same data_dir
    restarted_store = JSONStorage(str(data_dir))
    restarted_app = create_app(custom_storage=restarted_store)
    restarted_app.config["TESTING"] = True
    client = restarted_app.test_client()

    # Unauthenticated access to staff routes redirects to login
    assert client.get("/staff/dashboard").status_code == 302
    assert client.get("/staff/records").status_code == 302
    assert client.get("/staff/export_csv").status_code == 302

    # Wrong password rejected
    bad_login = client.post(
        "/staff/login", data={"username": "priya", "password": "wrong"}
    )
    assert bad_login.status_code == 401

    # Valid login succeeds (passwords are hashed in staff.json)
    staff_json_raw = (data_dir / "staff.json").read_text(encoding="utf-8")
    assert "staff123" not in staff_json_raw
    good_login = client.post(
        "/staff/login",
        data={"username": "priya", "password": "staff123"},
        follow_redirects=True,
    )
    assert good_login.status_code == 200
    assert "Meera" in good_login.get_data(as_text=True)

    # Filter records
    filtered = client.get("/staff/records?q=STU002&staff_name=Priya&domain=Python")
    assert filtered.status_code == 200
    assert "Meera" in filtered.get_data(as_text=True)

    no_match = client.get("/staff/records?staff_name=Kumar")
    assert "Meera" not in no_match.get_data(as_text=True)

    # CSV export
    csv_resp = client.get("/staff/export_csv")
    assert csv_resp.status_code == 200
    csv_text = csv_resp.get_data(as_text=True)
    assert "STU002" in csv_text
    assert "Meera" in csv_text


def test_concurrent_student_registrations_and_submissions(temp_env):
    _app, store, data_dir = temp_env
    py_questions = store.read_json("questions.json")["Python"]
    q_ids = [q["id"] for q in py_questions]
    answers = {q["id"]: q["correct_answer"] for q in py_questions}

    def simulate_student(idx: int) -> str:
        attempt, created = store.register_student_attempt(
            student_name=f"Student {idx}",
            student_id=f"STU{idx:03d}",
            staff_name="Kumar",
            domain="Python",
            scheduled_datetime="2026-12-02 14:00",
            question_ids=q_ids,
        )
        assert created is True
        result, res_created = store.save_quiz_result_once(attempt["attempt_id"], answers)
        assert res_created is True
        return result["attempt_id"]

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
        attempt_ids = list(pool.map(simulate_student, range(1, 21)))

    assert len(attempt_ids) == 20
    assert len(set(attempt_ids)) == 20
    assert len(store.read_json("students.json")) == 20
    assert len(store.read_json("results.json")) == 20
    # Verify automatic backups were created
    backups = os.listdir(data_dir / "backups")
    assert any(b.startswith("results.json.") and b.endswith(".bak") for b in backups)
