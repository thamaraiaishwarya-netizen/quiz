"""Smart Quiz Management System - Flask Application."""

from __future__ import annotations

import csv
import io
import os
import re
import secrets
import time
from datetime import datetime
from functools import wraps
from typing import Any

from flask import (
    Flask,
    Response,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from fpdf import FPDF, XPos, YPos
from werkzeug.security import check_password_hash

from storage import QUIZ_DURATION_SECONDS, storage


def _load_or_create_secret_key(data_dir: str) -> str:
    """Persist a random Flask secret key inside data/ so sessions survive restarts."""
    env_key = os.environ.get("QUIZ_SECRET_KEY")
    if env_key:
        return env_key
    os.makedirs(data_dir, exist_ok=True)
    key_path = os.path.join(data_dir, ".secret_key")
    if os.path.exists(key_path):
        with open(key_path, "r", encoding="utf-8") as fh:
            key = fh.read().strip()
            if key:
                return key
    key = secrets.token_hex(32)
    with open(key_path, "w", encoding="utf-8") as fh:
        fh.write(key)
    return key


def create_app(custom_storage=None) -> Flask:
    """Application factory supporting custom storage for testing."""
    app = Flask(__name__)
    store = custom_storage or storage
    app.config["STORAGE"] = store
    app.secret_key = _load_or_create_secret_key(store.data_dir)
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

    def get_store():
        return app.config["STORAGE"]

    @app.after_request
    def apply_security_headers(response: Response) -> Response:
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        if request.path.startswith(("/quiz", "/staff", "/result")):
            response.headers["Cache-Control"] = (
                "no-store, no-cache, must-revalidate, max-age=0"
            )
        return response

    def staff_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if not session.get("staff_user"):
                flash("Please sign in with your staff account to continue.", "warning")
                return redirect(url_for("staff_login", next=request.path))
            return view(*args, **kwargs)

        return wrapped

    def _sanitize_questions(questions: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Strip answer keys before sending questions to the browser."""
        return [
            {
                "id": q["id"],
                "question": q["question"],
                "options": list(q["options"]),
                "marks": int(q.get("marks", 1)),
            }
            for q in questions
        ]

    def _filter_results(
        results: list[dict[str, Any]],
        query: str = "",
        staff_name: str = "",
        domain: str = "",
        date_filter: str = "",
    ) -> list[dict[str, Any]]:
        q_lower = query.strip().lower()
        staff_lower = staff_name.strip().lower()
        domain_lower = domain.strip().lower()
        date_clean = date_filter.strip()

        filtered = []
        for item in results:
            if q_lower:
                name_match = q_lower in str(item.get("student_name", "")).lower()
                id_match = q_lower in str(item.get("student_id", "")).lower()
                aid_match = q_lower in str(item.get("attempt_id", "")).lower()
                if not (name_match or id_match or aid_match):
                    continue
            if staff_lower and str(item.get("staff_name", "")).strip().lower() != staff_lower:
                continue
            if domain_lower and str(item.get("domain", "")).strip().lower() != domain_lower:
                continue
            if date_clean and str(item.get("date", "")).strip() != date_clean:
                continue
            filtered.append(item)

        # Most recent submissions first
        filtered.sort(key=lambda r: r.get("submitted_at", r.get("date", "")), reverse=True)
        return filtered

    def _compute_stats(results: list[dict[str, Any]]) -> dict[str, Any]:
        total_attempts = len(results)
        unique_students = len({r.get("student_id", "") for r in results if r.get("student_id")})
        if total_attempts == 0:
            return {
                "total_attempts": 0,
                "unique_students": 0,
                "average_marks": 0.0,
                "average_percentage": 0.0,
                "pass_count": 0,
                "fail_count": 0,
                "pass_rate": 0.0,
                "highest_percentage": 0.0,
            }

        total_obtained = sum(float(r.get("obtained_marks", 0)) for r in results)
        total_pct = sum(float(r.get("percentage", 0)) for r in results)
        pass_count = sum(1 for r in results if r.get("status") == "Pass")
        fail_count = total_attempts - pass_count
        highest_pct = max(float(r.get("percentage", 0)) for r in results)

        return {
            "total_attempts": total_attempts,
            "unique_students": unique_students,
            "average_marks": round(total_obtained / total_attempts, 2),
            "average_percentage": round(total_pct / total_attempts, 2),
            "pass_count": pass_count,
            "fail_count": fail_count,
            "pass_rate": round((pass_count / total_attempts) * 100, 1),
            "highest_percentage": round(highest_pct, 2),
        }

    # ------------------------------------------------------------------
    # Public & Student Routes
    # ------------------------------------------------------------------

    @app.route("/")
    def index():
        st = get_store()
        questions_by_domain = st.read_json("questions.json", default={})
        results = st.read_json("results.json", default=[])
        domains = [
            {
                "name": name,
                "question_count": len(qs),
                "total_marks": sum(int(q.get("marks", 1)) for q in qs),
            }
            for name, qs in questions_by_domain.items()
        ]
        return render_template(
            "index.html",
            domains=domains,
            total_attempts=len(results),
            duration_minutes=QUIZ_DURATION_SECONDS // 60,
        )

    @app.route("/register", methods=["GET", "POST"])
    def register():
        st = get_store()
        questions_by_domain = st.read_json("questions.json", default={})
        staff_list = st.read_json("staff.json", default=[])
        domains = list(questions_by_domain.keys())
        staff_names = sorted({s.get("name", "") for s in staff_list if s.get("name")})

        if request.method == "POST":
            student_name = request.form.get("student_name", "").strip()
            student_id = request.form.get("student_id", "").strip().upper()
            staff_name = request.form.get("staff_name", "").strip()
            domain = request.form.get("domain", "").strip()
            date_time = request.form.get("date_time", "").strip()
            form_token = request.form.get("form_token", "").strip()

            errors = []
            if not student_name or len(student_name) < 2 or len(student_name) > 80:
                errors.append("Student Name must be between 2 and 80 characters.")
            if not student_id or not re.fullmatch(r"[A-Za-z0-9_-]{2,32}", student_id):
                errors.append(
                    "Student ID must be 2-32 characters (letters, numbers, '-' or '_')."
                )
            if not staff_name or len(staff_name) < 2 or len(staff_name) > 60:
                errors.append("Please select or enter a valid Staff Name.")
            if domain not in questions_by_domain or not questions_by_domain[domain]:
                errors.append("Please select a valid Quiz Domain.")
            if not date_time:
                errors.append("Please specify the Quiz Date and Time.")

            if errors:
                for err in errors:
                    flash(err, "danger")
                return (
                    render_template(
                        "register.html",
                        domains=domains,
                        staff_names=staff_names,
                        questions_meta={k: len(v) for k, v in questions_by_domain.items()},
                        default_datetime=date_time
                        or datetime.now().strftime("%Y-%m-%dT%H:%M"),
                        form_token=form_token or secrets.token_urlsafe(16),
                        form_data=request.form,
                        duration_minutes=QUIZ_DURATION_SECONDS // 60,
                    ),
                    400,
                )

            formatted_dt = date_time.replace("T", " ")
            question_ids = [q["id"] for q in questions_by_domain[domain]]
            attempt_record, _created = st.register_student_attempt(
                student_name=student_name,
                student_id=student_id,
                staff_name=staff_name,
                domain=domain,
                scheduled_datetime=formatted_dt,
                question_ids=question_ids,
                form_token=form_token,
            )

            session["active_attempt_id"] = attempt_record["attempt_id"]
            session.pop("reg_form_token", None)
            return redirect(url_for("quiz_portal", attempt_id=attempt_record["attempt_id"]))

        new_token = secrets.token_urlsafe(16)
        session["reg_form_token"] = new_token
        return render_template(
            "register.html",
            domains=domains,
            staff_names=staff_names,
            questions_meta={k: len(v) for k, v in questions_by_domain.items()},
            default_datetime=datetime.now().strftime("%Y-%m-%dT%H:%M"),
            form_token=new_token,
            form_data={},
            duration_minutes=QUIZ_DURATION_SECONDS // 60,
        )

    @app.route("/quiz/<attempt_id>")
    def quiz_portal(attempt_id: str):
        st = get_store()
        students = st.read_json("students.json", default=[])
        attempt = next((s for s in students if s.get("attempt_id") == attempt_id), None)
        if attempt is None:
            flash("Invalid or unknown Attempt ID. Please register first.", "danger")
            return redirect(url_for("register"))

        results = st.read_json("results.json", default=[])
        existing_result = next(
            (r for r in results if r.get("attempt_id") == attempt_id), None
        )
        if existing_result or attempt.get("status") == "completed":
            flash("This quiz attempt has already been submitted.", "info")
            return redirect(url_for("view_result", attempt_id=attempt_id))

        questions_by_domain = st.read_json("questions.json", default={})
        domain_questions = questions_by_domain.get(attempt["domain"], [])
        q_lookup = {q["id"]: q for q in domain_questions}
        ordered_questions = [
            q_lookup[qid] for qid in attempt.get("question_ids", []) if qid in q_lookup
        ]
        if not ordered_questions:
            ordered_questions = domain_questions

        sanitized_questions = _sanitize_questions(ordered_questions)
        elapsed = time.time() - float(attempt.get("started_at_ts", time.time()))
        duration = int(attempt.get("duration_seconds", QUIZ_DURATION_SECONDS))
        remaining_seconds = max(0, int(round(duration - elapsed)))

        return render_template(
            "quiz.html",
            attempt=attempt,
            questions=sanitized_questions,
            remaining_seconds=remaining_seconds,
            total_duration=duration,
        )

    @app.route("/quiz/<attempt_id>/submit", methods=["POST"])
    def submit_quiz(attempt_id: str):
        st = get_store()
        is_json = request.is_json
        answers: dict[str, str] = {}
        auto_submitted = False

        if is_json:
            payload = request.get_json(silent=True) or {}
            raw_answers = payload.get("answers", {})
            if isinstance(raw_answers, dict):
                answers = {str(k): str(v) for k, v in raw_answers.items()}
            auto_submitted = bool(payload.get("auto_submitted", False))
        else:
            for key, value in request.form.items():
                if key.startswith("q_"):
                    answers[key[2:]] = str(value)
            auto_submitted = request.form.get("auto_submitted") == "true"

        try:
            result_record, _created = st.save_quiz_result_once(
                attempt_id=attempt_id,
                answers=answers,
                auto_submitted=auto_submitted,
            )
        except KeyError:
            if is_json:
                return jsonify({"success": False, "error": "Attempt not found."}), 404
            flash("Attempt ID not found.", "danger")
            return redirect(url_for("register"))

        redirect_url = url_for("view_result", attempt_id=result_record["attempt_id"])
        if is_json:
            return jsonify(
                {
                    "success": True,
                    "attempt_id": result_record["attempt_id"],
                    "redirect_url": redirect_url,
                }
            )
        return redirect(redirect_url)

    @app.route("/result/<attempt_id>")
    def view_result(attempt_id: str):
        st = get_store()
        results = st.read_json("results.json", default=[])
        result = next((r for r in results if r.get("attempt_id") == attempt_id), None)
        if result is None:
            flash("Quiz result not found.", "warning")
            return redirect(url_for("index"))

        from_staff = request.args.get("from") == "staff" and bool(session.get("staff_user"))
        return render_template("result.html", result=result, from_staff=from_staff)

    @app.route("/result/<attempt_id>/pdf")
    def download_result_pdf(attempt_id: str):
        st = get_store()
        results = st.read_json("results.json", default=[])
        result = next((r for r in results if r.get("attempt_id") == attempt_id), None)
        if result is None:
            flash("Quiz result not found.", "warning")
            return redirect(url_for("index"))

        pdf_bytes = _generate_result_pdf(result)
        return send_file(
            io.BytesIO(pdf_bytes),
            mimetype="application/pdf",
            as_attachment=True,
            download_name=f"{attempt_id}_result.pdf",
        )

    # ------------------------------------------------------------------
    # Staff Authentication & Dashboard Routes
    # ------------------------------------------------------------------

    @app.route("/staff/login", methods=["GET", "POST"])
    def staff_login():
        if session.get("staff_user"):
            return redirect(url_for("staff_dashboard"))

        if request.method == "POST":
            username = request.form.get("username", "").strip().lower()
            password = request.form.get("password", "")
            st = get_store()
            staff_list = st.read_json("staff.json", default=[])
            staff_member = next(
                (s for s in staff_list if str(s.get("username", "")).lower() == username),
                None,
            )

            if staff_member and check_password_hash(
                staff_member.get("password_hash", ""), password
            ):
                session["staff_user"] = {
                    "staff_id": staff_member.get("staff_id"),
                    "username": staff_member.get("username"),
                    "name": staff_member.get("name"),
                    "department": staff_member.get("department"),
                }
                flash(f"Welcome back, {staff_member.get('name')}!", "success")
                next_url = request.args.get("next")
                if next_url and next_url.startswith("/staff"):
                    return redirect(next_url)
                return redirect(url_for("staff_dashboard"))

            flash("Invalid username or password.", "danger")
            return render_template("staff_login.html", username=username), 401

        return render_template("staff_login.html", username="")

    @app.route("/staff/logout")
    def staff_logout():
        session.pop("staff_user", None)
        flash("You have been logged out securely.", "info")
        return redirect(url_for("staff_login"))

    def _staff_filter_context():
        st = get_store()
        all_results = st.read_json("results.json", default=[])
        questions_by_domain = st.read_json("questions.json", default={})
        staff_list = st.read_json("staff.json", default=[])

        query = request.args.get("q", "").strip()
        staff_filter = request.args.get("staff_name", "").strip()
        domain_filter = request.args.get("domain", "").strip()
        date_filter = request.args.get("date", "").strip()

        filtered = _filter_results(
            all_results,
            query=query,
            staff_name=staff_filter,
            domain=domain_filter,
            date_filter=date_filter,
        )

        # Build filter dropdown options from both config and recorded results
        domains = sorted(
            set(questions_by_domain.keys())
            | {r.get("domain", "") for r in all_results if r.get("domain")}
        )
        staff_names = sorted(
            {s.get("name", "") for s in staff_list if s.get("name")}
            | {r.get("staff_name", "") for r in all_results if r.get("staff_name")}
        )

        # Domain summary cards for dashboard
        domain_stats = []
        for dom in domains:
            dom_res = [r for r in all_results if r.get("domain") == dom]
            avg_pct = (
                round(sum(float(r.get("percentage", 0)) for r in dom_res) / len(dom_res), 1)
                if dom_res
                else 0.0
            )
            domain_stats.append(
                {
                    "domain": dom,
                    "attempts": len(dom_res),
                    "avg_percentage": avg_pct,
                }
            )

        return {
            "all_stats": _compute_stats(all_results),
            "filtered_stats": _compute_stats(filtered),
            "results": filtered,
            "domains": domains,
            "staff_names": staff_names,
            "domain_stats": domain_stats,
            "filters": {
                "q": query,
                "staff_name": staff_filter,
                "domain": domain_filter,
                "date": date_filter,
            },
        }

    @app.route("/staff/dashboard")
    @staff_required
    def staff_dashboard():
        ctx = _staff_filter_context()
        return render_template("dashboard.html", **ctx)

    @app.route("/staff/records")
    @staff_required
    def student_records():
        ctx = _staff_filter_context()
        return render_template("student_records.html", **ctx)

    @app.route("/staff/export_csv")
    @staff_required
    def export_csv():
        st = get_store()
        all_results = st.read_json("results.json", default=[])
        filtered = _filter_results(
            all_results,
            query=request.args.get("q", ""),
            staff_name=request.args.get("staff_name", ""),
            domain=request.args.get("domain", ""),
            date_filter=request.args.get("date", ""),
        )

        def safe_csv_cell(val: Any) -> str:
            text = str(val if val is not None else "")
            if text.startswith(("=", "+", "-", "@", "\t", "\r")):
                return "'" + text
            return text

        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(
            [
                "Attempt ID",
                "Student ID",
                "Student Name",
                "Staff Name",
                "Domain",
                "Total Questions",
                "Correct Answers",
                "Wrong Answers",
                "Total Marks",
                "Obtained Marks",
                "Percentage",
                "Status",
                "Date",
                "Quiz Date & Time",
                "Submitted At",
            ]
        )
        for r in filtered:
            writer.writerow(
                [
                    safe_csv_cell(r.get("attempt_id")),
                    safe_csv_cell(r.get("student_id")),
                    safe_csv_cell(r.get("student_name")),
                    safe_csv_cell(r.get("staff_name")),
                    safe_csv_cell(r.get("domain")),
                    r.get("total_questions", 0),
                    r.get("correct_answers", 0),
                    r.get("wrong_answers", 0),
                    r.get("total_marks", 0),
                    r.get("obtained_marks", 0),
                    f"{r.get('percentage', 0)}%",
                    safe_csv_cell(r.get("status")),
                    safe_csv_cell(r.get("date")),
                    safe_csv_cell(r.get("quiz_datetime")),
                    safe_csv_cell(r.get("submitted_at")),
                ]
            )

        csv_bytes = output.getvalue().encode("utf-8-sig")
        filename = f"quiz_records_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
        return Response(
            csv_bytes,
            mimetype="text/csv; charset=utf-8",
            headers={"Content-Disposition": f"attachment; filename={filename}"},
        )

    return app


def _pdf_safe(text: Any) -> str:
    """Ensure text renders cleanly with built-in Helvetica font in fpdf2."""
    return str(text if text is not None else "").encode("latin-1", "replace").decode("latin-1")


def _generate_result_pdf(result: dict[str, Any]) -> bytes:
    """Generate a clean Navy-Blue themed PDF scorecard for a quiz result."""
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    # Navy Blue header banner
    pdf.set_fill_color(15, 37, 71)
    pdf.rect(0, 0, 210, 34, style="F")
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 18)
    pdf.set_xy(12, 8)
    pdf.cell(
        0,
        8,
        "Smart Quiz Management System",
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.set_font("Helvetica", "", 11)
    pdf.set_x(12)
    pdf.cell(
        0,
        7,
        "Official Student Assessment Scorecard",
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )

    pdf.ln(14)
    pdf.set_x(pdf.l_margin)
    pdf.set_text_color(15, 37, 71)
    pdf.set_font("Helvetica", "B", 13)
    pdf.cell(
        0,
        8,
        f"Attempt ID: {_pdf_safe(result.get('attempt_id'))}",
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.ln(2)

    # Details table
    rows = [
        ("Student Name", result.get("student_name")),
        ("Student ID", result.get("student_id")),
        ("Staff Name", result.get("staff_name")),
        ("Domain", result.get("domain")),
        ("Quiz Date & Time", result.get("quiz_datetime")),
        ("Submitted At", result.get("submitted_at")),
        ("Total Questions", result.get("total_questions")),
        ("Correct Answers", result.get("correct_answers")),
        ("Wrong Answers", result.get("wrong_answers")),
        ("Total Marks", result.get("total_marks")),
        ("Obtained Marks", result.get("obtained_marks")),
        ("Percentage", f"{result.get('percentage')}%"),
        ("Result Status", result.get("status")),
    ]

    pdf.set_font("Helvetica", "", 10)
    for idx, (label, value) in enumerate(rows):
        fill = idx % 2 == 0
        if fill:
            pdf.set_fill_color(232, 241, 251)
        else:
            pdf.set_fill_color(255, 255, 255)

        pdf.set_x(pdf.l_margin)
        pdf.set_text_color(15, 37, 71)
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(65, 8, _pdf_safe(label), border=1, fill=True)

        if label == "Result Status":
            if value == "Pass":
                pdf.set_text_color(21, 128, 61)
            else:
                pdf.set_text_color(185, 28, 28)
        else:
            pdf.set_text_color(30, 41, 59)
        pdf.set_font("Helvetica", "", 10)
        pdf.cell(
            120,
            8,
            _pdf_safe(value),
            border=1,
            fill=True,
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )

    # Question-by-question breakdown if available
    breakdown = result.get("breakdown", [])
    if breakdown:
        pdf.ln(6)
        pdf.set_x(pdf.l_margin)
        pdf.set_text_color(15, 37, 71)
        pdf.set_font("Helvetica", "B", 12)
        pdf.cell(
            0,
            8,
            "Question-by-Question Summary",
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
        for i, item in enumerate(breakdown, start=1):
            status_tag = "CORRECT" if item.get("is_correct") else "WRONG"
            pdf.set_x(pdf.l_margin)
            pdf.set_text_color(15, 37, 71)
            pdf.set_font("Helvetica", "B", 9)
            pdf.multi_cell(
                pdf.epw,
                5,
                _pdf_safe(f"Q{i}. {item.get('question')} [{status_tag}]"),
                new_x=XPos.LMARGIN,
                new_y=YPos.NEXT,
            )
            pdf.set_x(pdf.l_margin)
            pdf.set_font("Helvetica", "", 9)
            pdf.set_text_color(51, 65, 85)
            pdf.multi_cell(
                pdf.epw,
                5,
                _pdf_safe(
                    f"   Your Answer: {item.get('selected_answer')} | "
                    f"Correct Answer: {item.get('correct_answer')}"
                ),
                new_x=XPos.LMARGIN,
                new_y=YPos.NEXT,
            )
            pdf.ln(1)

    return bytes(pdf.output())


app = create_app()


if __name__ == "__main__":
    print("=" * 60)
    print("Smart Quiz Management System")
    print("Running on http://0.0.0.0:5000 (Local: http://127.0.0.1:5000)")
    print("Data directory:", storage.data_dir)
    print("=" * 60)
    app.run(host="0.0.0.0", port=5000, debug=False, threaded=True)
