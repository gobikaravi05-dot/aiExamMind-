"""ExamMind Flask app - all routes prefixed with /api (platform routing requirement)."""
import os
import json
import re
from pathlib import Path
from datetime import datetime
from functools import wraps

from flask import (
    Flask, render_template, request, redirect, url_for, session, jsonify,
    send_file, flash
)
from werkzeug.security import check_password_hash
from werkzeug.utils import secure_filename
from dotenv import load_dotenv

from db import get_db, init_db
import ai_utils
import pdf_utils

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / ".env")

UPLOAD_DIR = ROOT_DIR / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)

flask_app = Flask(
    __name__,
    template_folder=str(ROOT_DIR / "templates"),
    static_folder=str(ROOT_DIR / "static"),
    static_url_path="/api/static",
)
flask_app.secret_key = os.environ.get("FLASK_SECRET_KEY", "exammind-dev-secret")
flask_app.config["MAX_CONTENT_LENGTH"] = 32 * 1024 * 1024  # 32 MB

# Ensure paths respect /api prefix when generating URLs
flask_app.config["APPLICATION_ROOT"] = "/api"

init_db()


# ---------- Auth helpers ----------
def login_required(role=None):
    def deco(f):
        @wraps(f)
        def wrapper(*a, **kw):
            if "user_id" not in session:
                return redirect(url_for("index"))
            if role and session.get("role") != role:
                return redirect(url_for("index"))
            return f(*a, **kw)
        return wrapper
    return deco


@flask_app.context_processor
def inject_globals():
    return {"session_user": {"role": session.get("role"), "name": session.get("name"), "id": session.get("user_id")},
            "now": datetime.now()}


# ---------- Routes ----------
@flask_app.route("/")
@flask_app.route("/api/")
def index():
    if session.get("role") == "faculty":
        return redirect(url_for("faculty_dashboard"))
    if session.get("role") == "student":
        return redirect(url_for("student_dashboard"))
    return render_template("index.html")


@flask_app.route("/api/faculty/login", methods=["GET", "POST"])
def faculty_login():
    if request.method == "POST":
        fid = request.form.get("faculty_id", "").strip()
        pw = request.form.get("password", "")
        conn = get_db()
        user = conn.execute("SELECT u.*, f.name, f.department FROM users u JOIN faculty f ON u.ref_id=f.id "
                            "WHERE u.username=? AND u.role='faculty'", (fid,)).fetchone()
        conn.close()
        if user and check_password_hash(user["password"], pw):
            session.clear()
            session["user_id"] = user["ref_id"]
            session["role"] = "faculty"
            session["name"] = user["name"]
            session["username"] = user["username"]
            return redirect(url_for("faculty_dashboard"))
        flash("Invalid faculty credentials", "danger")
    return render_template("faculty_login.html")


@flask_app.route("/api/student/login", methods=["GET", "POST"])
def student_login():
    if request.method == "POST":
        reg = request.form.get("reg_no", "").strip()
        pw = request.form.get("password", "")
        conn = get_db()
        user = conn.execute("SELECT u.*, s.name, s.department, s.year, s.reg_no FROM users u JOIN students s ON u.ref_id=s.id "
                            "WHERE u.username=? AND u.role='student'", (reg,)).fetchone()
        conn.close()
        if user and check_password_hash(user["password"], pw):
            session.clear()
            session["user_id"] = user["ref_id"]
            session["role"] = "student"
            session["name"] = user["name"]
            session["username"] = user["username"]
            session["reg_no"] = user["reg_no"]
            return redirect(url_for("student_dashboard"))
        flash("Invalid student credentials", "danger")
    return render_template("student_login.html")


@flask_app.route("/api/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


# ---------- Faculty Dashboard ----------
@flask_app.route("/api/faculty/dashboard")
@login_required("faculty")
def faculty_dashboard():
    conn = get_db()
    stats = {
        "total_students": conn.execute("SELECT COUNT(*) FROM students").fetchone()[0],
        "scripts_uploaded": conn.execute("SELECT COUNT(*) FROM answer_scripts").fetchone()[0],
        "evaluations_completed": conn.execute("SELECT COUNT(*) FROM evaluations WHERE status='published'").fetchone()[0],
        "pending_reviews": conn.execute("SELECT COUNT(*) FROM evaluations WHERE status='pending'").fetchone()[0],
    }
    avg = conn.execute("SELECT AVG(percentage) FROM evaluations WHERE status='published'").fetchone()[0]
    stats["avg_score"] = round(avg or 0, 1)

    exams = conn.execute("SELECT * FROM exams ORDER BY id DESC").fetchall()
    recent = conn.execute(
        "SELECT e.*, s.name, s.reg_no FROM evaluations e "
        "JOIN answer_scripts a ON e.script_id=a.id JOIN students s ON a.student_id=s.id "
        "ORDER BY e.id DESC LIMIT 8"
    ).fetchall()
    # grade distribution
    grade_rows = conn.execute("SELECT grade, COUNT(*) c FROM evaluations WHERE status='published' GROUP BY grade").fetchall()
    grade_dist = {r["grade"]: r["c"] for r in grade_rows}
    conn.close()
    return render_template("faculty_dashboard.html", stats=stats, exams=exams, recent=recent, grade_dist=grade_dist)


# ---------- Question paper upload ----------
@flask_app.route("/api/faculty/upload-question", methods=["GET", "POST"])
@login_required("faculty")
def upload_question():
    conn = get_db()
    if request.method == "POST":
        subject = request.form.get("subject")
        exam_name = request.form.get("exam_name")
        date = request.form.get("date")
        questions_json = request.form.get("questions_json", "[]")
        try:
            qs = json.loads(questions_json)
        except Exception:
            qs = []
        c = conn.cursor()
        c.execute("INSERT INTO exams (subject, exam_name, date, status, faculty_id, created_at) VALUES (?,?,?,?,?,?)",
                  (subject, exam_name, date, "draft", session["user_id"], datetime.utcnow().isoformat()))
        exam_id = c.lastrowid
        for q in qs:
            c.execute("INSERT INTO questions (exam_id, question_no, question_text, max_marks, section_name) VALUES (?,?,?,?,?)",
                      (exam_id, q.get("question_no"), q.get("question_text"), int(q.get("max_marks") or 0), q.get("section_name")))
        conn.commit()
        conn.close()
        return redirect(url_for("answer_key", exam_id=exam_id))

    conn.close()
    return render_template("upload_question.html")


@flask_app.route("/api/faculty/ocr-extract", methods=["POST"])
@login_required("faculty")
def ocr_extract_route():
    f = request.files.get("file")
    if not f:
        return jsonify({"text": "", "error": "no file"}), 400
    filename = secure_filename(f.filename)
    save_path = UPLOAD_DIR / f"{datetime.utcnow().timestamp()}_{filename}"
    f.save(str(save_path))
    text = ai_utils.ocr_extract(str(save_path))
    return jsonify({"text": text, "file": str(save_path.name)})


# ---------- Answer key ----------
@flask_app.route("/api/faculty/answer-key")
@login_required("faculty")
def answer_key():
    exam_id = request.args.get("exam_id", type=int)
    conn = get_db()
    exam = conn.execute("SELECT * FROM exams WHERE id=?", (exam_id,)).fetchone() if exam_id else \
        conn.execute("SELECT * FROM exams ORDER BY id DESC LIMIT 1").fetchone()
    if not exam:
        conn.close()
        flash("No exam found. Create one first.", "warning")
        return redirect(url_for("upload_question"))
    questions = conn.execute("SELECT q.*, ak.answer_text FROM questions q "
                             "LEFT JOIN answer_keys ak ON ak.question_id=q.id "
                             "WHERE q.exam_id=? ORDER BY q.id", (exam["id"],)).fetchall()
    conn.close()
    return render_template("answer_key.html", exam=exam, questions=questions)


@flask_app.route("/api/faculty/answer-key/generate", methods=["POST"])
@login_required("faculty")
def ai_generate_answer_key():
    data = request.get_json(silent=True) or {}
    qid = data.get("question_id")
    if not qid:
        return jsonify({"error": "missing question_id"}), 400
    conn = get_db()
    q = conn.execute("SELECT * FROM questions WHERE id=?", (qid,)).fetchone()
    conn.close()
    if not q:
        return jsonify({"error": "not found"}), 404
    ans = ai_utils.generate_model_answer(q["question_text"], q["max_marks"])
    return jsonify({"answer": ans})


@flask_app.route("/api/faculty/answer-key/save", methods=["POST"])
@login_required("faculty")
def save_answer_key():
    data = request.get_json() or {}
    answers = data.get("answers", [])  # [{question_id, answer_text}]
    conn = get_db()
    for a in answers:
        row = conn.execute("SELECT id FROM answer_keys WHERE question_id=?", (a["question_id"],)).fetchone()
        if row:
            conn.execute("UPDATE answer_keys SET answer_text=? WHERE question_id=?", (a["answer_text"], a["question_id"]))
        else:
            conn.execute("INSERT INTO answer_keys (question_id, answer_text) VALUES (?,?)", (a["question_id"], a["answer_text"]))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})


# ---------- Review & approve ----------
@flask_app.route("/api/faculty/review", methods=["GET", "POST"])
@login_required("faculty")
def review_approve():
    conn = get_db()
    exam_id = request.args.get("exam_id", type=int)
    if request.method == "POST":
        exam_id = request.form.get("exam_id", type=int)
        conn.execute("UPDATE exams SET status='active' WHERE id=?", (exam_id,))
        conn.commit()
        conn.close()
        flash("Question paper & answer key approved. Exam is now Active.", "success")
        return redirect(url_for("upload_scripts", exam_id=exam_id))

    exam = conn.execute("SELECT * FROM exams WHERE id=?", (exam_id,)).fetchone() if exam_id else \
        conn.execute("SELECT * FROM exams ORDER BY id DESC LIMIT 1").fetchone()
    questions = conn.execute("SELECT q.*, ak.answer_text FROM questions q "
                             "LEFT JOIN answer_keys ak ON ak.question_id=q.id "
                             "WHERE q.exam_id=? ORDER BY q.id", (exam["id"],)).fetchall()
    conn.close()
    return render_template("review_approve.html", exam=exam, questions=questions)


# ---------- Upload student scripts ----------
@flask_app.route("/api/faculty/upload-scripts", methods=["GET", "POST"])
@login_required("faculty")
def upload_scripts():
    conn = get_db()
    exam_id = request.args.get("exam_id", type=int) or request.form.get("exam_id", type=int)
    exam = conn.execute("SELECT * FROM exams WHERE id=?", (exam_id,)).fetchone() if exam_id else \
        conn.execute("SELECT * FROM exams ORDER BY id DESC LIMIT 1").fetchone()
    students = conn.execute("SELECT * FROM students ORDER BY reg_no").fetchall()

    if request.method == "POST":
        reg_no = request.form.get("reg_no")
        stu = conn.execute("SELECT * FROM students WHERE reg_no=?", (reg_no,)).fetchone()
        if not stu:
            flash("Student not found", "danger")
            conn.close()
            return redirect(url_for("upload_scripts", exam_id=exam["id"]))
        file = request.files.get("script_file")
        if not file:
            flash("Please choose a file", "danger")
            conn.close()
            return redirect(url_for("upload_scripts", exam_id=exam["id"]))
        filename = secure_filename(file.filename)
        save_path = UPLOAD_DIR / f"exam{exam['id']}_{reg_no}_{filename}"
        file.save(str(save_path))
        c = conn.cursor()
        c.execute("INSERT INTO answer_scripts (exam_id, student_id, file_path, uploaded_at) VALUES (?,?,?,?)",
                  (exam["id"], stu["id"], str(save_path), datetime.utcnow().isoformat()))
        script_id = c.lastrowid
        # Run OCR immediately
        text = ai_utils.ocr_extract(str(save_path)) or "(No text extracted)"
        c.execute("INSERT INTO transcripts (script_id, transcript_text, created_at) VALUES (?,?,?)",
                  (script_id, text, datetime.utcnow().isoformat()))
        conn.commit()
        flash(f"Script uploaded and OCR completed for {stu['name']}.", "success")
        conn.close()
        return redirect(url_for("transcript_page", script_id=script_id))

    scripts = conn.execute(
        "SELECT a.*, s.reg_no, s.name FROM answer_scripts a JOIN students s ON a.student_id=s.id "
        "WHERE a.exam_id=? ORDER BY a.id DESC", (exam["id"],)
    ).fetchall()
    conn.close()
    return render_template("upload_scripts.html", exam=exam, students=students, scripts=scripts)


# ---------- Transcript ----------
@flask_app.route("/api/faculty/transcript/<int:script_id>", methods=["GET", "POST"])
@login_required("faculty")
def transcript_page(script_id):
    conn = get_db()
    if request.method == "POST":
        text = request.form.get("transcript_text", "")
        row = conn.execute("SELECT id FROM transcripts WHERE script_id=?", (script_id,)).fetchone()
        if row:
            conn.execute("UPDATE transcripts SET transcript_text=? WHERE script_id=?", (text, script_id))
        else:
            conn.execute("INSERT INTO transcripts (script_id, transcript_text, created_at) VALUES (?,?,?)",
                         (script_id, text, datetime.utcnow().isoformat()))
        conn.commit()
        flash("Transcript saved.", "success")

    script = conn.execute(
        "SELECT a.*, s.reg_no, s.name, s.department, e.subject, e.exam_name, e.date, e.id as exam_id "
        "FROM answer_scripts a JOIN students s ON a.student_id=s.id JOIN exams e ON a.exam_id=e.id WHERE a.id=?",
        (script_id,)
    ).fetchone()
    transcript = conn.execute("SELECT * FROM transcripts WHERE script_id=?", (script_id,)).fetchone()
    conn.close()
    return render_template("transcript.html", script=script, transcript=transcript)


@flask_app.route("/api/faculty/transcript/<int:script_id>/download/<fmt>")
@login_required("faculty")
def transcript_download(script_id, fmt):
    conn = get_db()
    script = conn.execute(
        "SELECT a.*, s.reg_no, s.name, s.department, e.subject, e.exam_name, e.date "
        "FROM answer_scripts a JOIN students s ON a.student_id=s.id JOIN exams e ON a.exam_id=e.id WHERE a.id=?",
        (script_id,)
    ).fetchone()
    t = conn.execute("SELECT * FROM transcripts WHERE script_id=?", (script_id,)).fetchone()
    conn.close()
    if not script or not t:
        return "Not found", 404
    stu = {"reg_no": script["reg_no"], "name": script["name"], "department": script["department"]}
    exam = {"subject": script["subject"], "exam_name": script["exam_name"]}
    if fmt == "pdf":
        path = pdf_utils.transcript_pdf(stu, exam, t["transcript_text"])
    else:
        path = pdf_utils.transcript_txt(stu, exam, t["transcript_text"])
    return send_file(path, as_attachment=True)


# ---------- AI Evaluation ----------
@flask_app.route("/api/faculty/evaluate/<int:script_id>", methods=["GET", "POST"])
@login_required("faculty")
def evaluate(script_id):
    conn = get_db()
    script = conn.execute(
        "SELECT a.*, s.reg_no, s.name FROM answer_scripts a JOIN students s ON a.student_id=s.id WHERE a.id=?",
        (script_id,)
    ).fetchone()
    if not script:
        conn.close()
        return "Not found", 404
    questions = conn.execute("SELECT q.*, ak.answer_text FROM questions q "
                             "LEFT JOIN answer_keys ak ON ak.question_id=q.id "
                             "WHERE q.exam_id=? ORDER BY q.id", (script["exam_id"],)).fetchall()
    transcript = conn.execute("SELECT * FROM transcripts WHERE script_id=?", (script_id,)).fetchone()

    if request.method == "POST":
        action = request.form.get("action")
        if action == "run_ai":
            _run_ai_evaluation(conn, script_id, list(questions), transcript["transcript_text"] if transcript else "")
            conn.commit()
            flash("AI evaluation completed.", "success")
        elif action == "approve":
            eval_row = conn.execute("SELECT id FROM evaluations WHERE script_id=?", (script_id,)).fetchone()
            if eval_row:
                # Recompute totals from possibly edited marks
                _recompute_totals(conn, eval_row["id"])
                conn.execute("UPDATE evaluations SET status='published' WHERE id=?", (eval_row["id"],))
                conn.commit()
                flash("Final marks approved & published.", "success")
        elif action == "edit_marks":
            eval_row = conn.execute("SELECT id FROM evaluations WHERE script_id=?", (script_id,)).fetchone()
            remarks = request.form.get("remarks", "")
            if eval_row:
                for q in questions:
                    mkey = f"marks_{q['id']}"
                    fkey = f"feedback_{q['id']}"
                    if mkey in request.form:
                        conn.execute("UPDATE question_marks SET marks_awarded=?, feedback=? WHERE evaluation_id=? AND question_id=?",
                                     (float(request.form.get(mkey) or 0), request.form.get(fkey, ""), eval_row["id"], q["id"]))
                # save remarks
                rem = conn.execute("SELECT id FROM faculty_remarks WHERE evaluation_id=?", (eval_row["id"],)).fetchone()
                if rem:
                    conn.execute("UPDATE faculty_remarks SET remarks=? WHERE evaluation_id=?", (remarks, eval_row["id"]))
                else:
                    conn.execute("INSERT INTO faculty_remarks (evaluation_id, remarks) VALUES (?,?)", (eval_row["id"], remarks))
                _recompute_totals(conn, eval_row["id"])
                conn.commit()
                flash("Marks & remarks updated.", "success")
        return redirect(url_for("evaluate", script_id=script_id))

    eval_row = conn.execute("SELECT * FROM evaluations WHERE script_id=?", (script_id,)).fetchone()
    marks = []
    remarks_row = None
    if eval_row:
        marks = conn.execute("SELECT * FROM question_marks WHERE evaluation_id=? ORDER BY id",
                             (eval_row["id"],)).fetchall()
        remarks_row = conn.execute("SELECT * FROM faculty_remarks WHERE evaluation_id=?", (eval_row["id"],)).fetchone()
    conn.close()
    return render_template("evaluation.html", script=script, questions=questions,
                           transcript=transcript, eval_row=eval_row, marks=marks, remarks_row=remarks_row)


def _run_ai_evaluation(conn, script_id, questions, transcript_text):
    # split transcript into per-question answers
    chunks = ai_utils.split_answers_by_question(transcript_text, len(questions))
    # remove old evaluation
    old = conn.execute("SELECT id FROM evaluations WHERE script_id=?", (script_id,)).fetchone()
    if old:
        conn.execute("DELETE FROM question_marks WHERE evaluation_id=?", (old["id"],))
        conn.execute("DELETE FROM faculty_remarks WHERE evaluation_id=?", (old["id"],))
        conn.execute("DELETE FROM evaluations WHERE id=?", (old["id"],))

    total = 0.0
    max_total = 0.0
    per_q_results = []
    q_score_context = []
    for i, q in enumerate(questions):
        ans_text = chunks[i] if i < len(chunks) else ""
        res = ai_utils.ai_evaluate_answer(q["question_text"], q["answer_text"] or "", ans_text, q["max_marks"])
        total += res["marks_awarded"]
        max_total += q["max_marks"]
        per_q_results.append((q, ans_text, res))
        q_score_context.append({"q": q["question_no"], "marks": res["marks_awarded"], "max": q["max_marks"], "feedback": res["feedback"]})

    pct = round((total / max_total) * 100, 2) if max_total else 0
    grade = ai_utils.grade_from_pct(pct)
    ai_summary = ai_utils.ai_overall_summary(q_score_context, pct)
    c = conn.cursor()
    c.execute("INSERT INTO evaluations (script_id, total_marks, max_total, percentage, grade, status, evaluated_at, ai_summary) "
              "VALUES (?,?,?,?,?,?,?,?)",
              (script_id, total, max_total, pct, grade, "pending", datetime.utcnow().isoformat(), ai_summary))
    eval_id = c.lastrowid
    for q, ans_text, res in per_q_results:
        c.execute("INSERT INTO question_marks (evaluation_id, question_id, student_answer, marks_awarded, similarity, confidence, feedback) "
                  "VALUES (?,?,?,?,?,?,?)",
                  (eval_id, q["id"], ans_text, res["marks_awarded"], res["similarity"], res["confidence"], res["feedback"]))
    c.execute("INSERT INTO faculty_remarks (evaluation_id, remarks) VALUES (?,?)", (eval_id, ""))


def _recompute_totals(conn, eval_id):
    total = conn.execute("SELECT SUM(marks_awarded) FROM question_marks WHERE evaluation_id=?", (eval_id,)).fetchone()[0] or 0
    max_total = conn.execute("SELECT SUM(q.max_marks) FROM question_marks qm JOIN questions q ON qm.question_id=q.id "
                             "WHERE qm.evaluation_id=?", (eval_id,)).fetchone()[0] or 0
    pct = round((total / max_total) * 100, 2) if max_total else 0
    grade = ai_utils.grade_from_pct(pct)
    conn.execute("UPDATE evaluations SET total_marks=?, max_total=?, percentage=?, grade=? WHERE id=?",
                 (total, max_total, pct, grade, eval_id))


# ---------- Marks Matrix ----------
@flask_app.route("/api/faculty/matrix")
@login_required("faculty")
def marks_matrix():
    conn = get_db()
    exam_id = request.args.get("exam_id", type=int)
    exam = conn.execute("SELECT * FROM exams WHERE id=?", (exam_id,)).fetchone() if exam_id else \
        conn.execute("SELECT * FROM exams ORDER BY id DESC LIMIT 1").fetchone()
    questions = conn.execute("SELECT * FROM questions WHERE exam_id=? ORDER BY id", (exam["id"],)).fetchall()
    rows = _build_matrix(conn, exam["id"], questions)
    conn.close()
    return render_template("marks_matrix.html", exam=exam, questions=questions, rows=rows)


def _build_matrix(conn, exam_id, questions):
    students = conn.execute(
        "SELECT s.*, a.id as script_id, ev.id as eval_id, ev.total_marks, ev.percentage, ev.grade "
        "FROM students s LEFT JOIN answer_scripts a ON a.student_id=s.id AND a.exam_id=? "
        "LEFT JOIN evaluations ev ON ev.script_id=a.id ORDER BY s.reg_no", (exam_id,)
    ).fetchall()
    rows = []
    for s in students:
        q_marks = {}
        section_totals = {"Section A": 0, "Section B": 0, "Section C": 0}
        if s["eval_id"]:
            for qm in conn.execute("SELECT * FROM question_marks WHERE evaluation_id=?", (s["eval_id"],)).fetchall():
                q_marks[qm["question_id"]] = qm["marks_awarded"]
            for q in questions:
                if q["id"] in q_marks and q["section_name"] in section_totals:
                    section_totals[q["section_name"]] += q_marks[q["id"]]
        rows.append({
            "reg_no": s["reg_no"], "name": s["name"], "q_marks": q_marks,
            "section_totals": section_totals,
            "total": s["total_marks"] or 0,
            "percentage": s["percentage"] or 0,
            "grade": s["grade"] or "-",
            "eval_id": s["eval_id"], "script_id": s["script_id"],
        })
    return rows


@flask_app.route("/api/faculty/matrix/download/<fmt>")
@login_required("faculty")
def matrix_download(fmt):
    conn = get_db()
    exam_id = request.args.get("exam_id", type=int)
    exam = conn.execute("SELECT * FROM exams WHERE id=?", (exam_id,)).fetchone() if exam_id else \
        conn.execute("SELECT * FROM exams ORDER BY id DESC LIMIT 1").fetchone()
    questions = conn.execute("SELECT * FROM questions WHERE exam_id=? ORDER BY id", (exam["id"],)).fetchall()
    rows = _build_matrix(conn, exam["id"], questions)
    conn.close()
    exam_d = dict(exam)
    q_list = [dict(q) for q in questions]
    if fmt == "excel":
        path = pdf_utils.marks_matrix_excel(exam_d, rows, q_list)
    else:
        path = pdf_utils.marks_matrix_pdf(exam_d, rows, q_list)
    return send_file(path, as_attachment=True)


# ---------- Analytics ----------
@flask_app.route("/api/faculty/analytics")
@login_required("faculty")
def analytics():
    conn = get_db()
    exam_id = request.args.get("exam_id", type=int)
    exam = conn.execute("SELECT * FROM exams WHERE id=?", (exam_id,)).fetchone() if exam_id else \
        conn.execute("SELECT * FROM exams ORDER BY id DESC LIMIT 1").fetchone()
    questions = conn.execute("SELECT * FROM questions WHERE exam_id=? ORDER BY id", (exam["id"],)).fetchall()
    stats = _build_analytics(conn, exam["id"], questions)
    conn.close()
    return render_template("analytics.html", exam=exam, questions=questions, stats=stats)


def _build_analytics(conn, exam_id, questions):
    evals = conn.execute(
        "SELECT ev.*, s.name, s.reg_no FROM evaluations ev "
        "JOIN answer_scripts a ON ev.script_id=a.id JOIN students s ON a.student_id=s.id "
        "WHERE a.exam_id=? AND ev.status='published' ORDER BY ev.percentage DESC", (exam_id,)
    ).fetchall()
    total_students = len(evals)
    percentages = [e["percentage"] for e in evals]
    avg_pct = round(sum(percentages) / len(percentages), 2) if percentages else 0
    max_pct = max(percentages) if percentages else 0
    min_pct = min(percentages) if percentages else 0
    passed = sum(1 for p in percentages if p >= 40)
    pass_pct = round((passed / total_students) * 100, 1) if total_students else 0

    per_q = []
    for q in questions:
        avg = conn.execute("SELECT AVG(marks_awarded) FROM question_marks qm "
                           "JOIN evaluations ev ON qm.evaluation_id=ev.id "
                           "JOIN answer_scripts a ON ev.script_id=a.id "
                           "WHERE qm.question_id=? AND a.exam_id=?", (q["id"], exam_id)).fetchone()[0] or 0
        per_q.append({"question_no": q["question_no"], "max_marks": q["max_marks"], "avg": round(avg, 2), "section": q["section_name"]})

    # score distribution buckets
    buckets = {"0-40": 0, "40-60": 0, "60-75": 0, "75-90": 0, "90-100": 0}
    for p in percentages:
        if p < 40: buckets["0-40"] += 1
        elif p < 60: buckets["40-60"] += 1
        elif p < 75: buckets["60-75"] += 1
        elif p < 90: buckets["75-90"] += 1
        else: buckets["90-100"] += 1

    # section performance
    sec_totals = {"Section A": {"score": 0, "max": 0}, "Section B": {"score": 0, "max": 0}, "Section C": {"score": 0, "max": 0}}
    for e in evals:
        for qm in conn.execute("SELECT qm.marks_awarded, q.max_marks, q.section_name FROM question_marks qm "
                               "JOIN questions q ON qm.question_id=q.id WHERE qm.evaluation_id=?", (e["id"],)).fetchall():
            sec = qm["section_name"]
            if sec in sec_totals:
                sec_totals[sec]["score"] += qm["marks_awarded"]
                sec_totals[sec]["max"] += qm["max_marks"]
    sec_pct = {k: round((v["score"] / v["max"]) * 100, 1) if v["max"] else 0 for k, v in sec_totals.items()}

    top5 = [dict(e) for e in evals[:5]]
    bottom5 = [dict(e) for e in evals[-5:]][::-1] if len(evals) >= 5 else [dict(e) for e in evals][::-1]

    return {
        "total_students": total_students, "avg_pct": avg_pct, "max_pct": max_pct, "min_pct": min_pct,
        "pass_pct": pass_pct, "per_question": per_q, "buckets": buckets, "sec_pct": sec_pct,
        "top5": top5, "bottom5": bottom5,
    }


@flask_app.route("/api/faculty/analytics/download")
@login_required("faculty")
def analytics_download():
    conn = get_db()
    exam_id = request.args.get("exam_id", type=int)
    exam = conn.execute("SELECT * FROM exams WHERE id=?", (exam_id,)).fetchone() if exam_id else \
        conn.execute("SELECT * FROM exams ORDER BY id DESC LIMIT 1").fetchone()
    questions = conn.execute("SELECT * FROM questions WHERE exam_id=? ORDER BY id", (exam["id"],)).fetchall()
    stats = _build_analytics(conn, exam["id"], questions)
    conn.close()
    path = pdf_utils.analytics_pdf(dict(exam), stats)
    return send_file(path, as_attachment=True)


# ---------- Faculty download center ----------
@flask_app.route("/api/faculty/reports/evaluated/<int:script_id>")
@login_required("faculty")
def download_evaluated(script_id):
    conn = get_db()
    script = conn.execute(
        "SELECT a.*, s.reg_no, s.name, s.department, e.subject, e.exam_name, e.date "
        "FROM answer_scripts a JOIN students s ON a.student_id=s.id JOIN exams e ON a.exam_id=e.id WHERE a.id=?",
        (script_id,)
    ).fetchone()
    ev = conn.execute("SELECT * FROM evaluations WHERE script_id=?", (script_id,)).fetchone()
    if not ev:
        conn.close()
        return "No evaluation yet", 404
    questions = conn.execute("SELECT * FROM questions WHERE exam_id=? ORDER BY id", (script["exam_id"],)).fetchall()
    marks = conn.execute("SELECT * FROM question_marks WHERE evaluation_id=? ORDER BY id", (ev["id"],)).fetchall()
    conn.close()
    path = pdf_utils.evaluated_sheet_pdf(
        {"reg_no": script["reg_no"], "name": script["name"], "department": script["department"]},
        {"subject": script["subject"], "exam_name": script["exam_name"]},
        [dict(q) for q in questions], [dict(m) for m in marks], dict(ev),
    )
    return send_file(path, as_attachment=True)


# ---------- Student ----------
@flask_app.route("/api/student/dashboard")
@login_required("student")
def student_dashboard():
    conn = get_db()
    sid = session["user_id"]
    student = conn.execute("SELECT * FROM students WHERE id=?", (sid,)).fetchone()
    my_scripts = conn.execute(
        "SELECT a.*, e.subject, e.exam_name, e.date, e.id as exam_id, "
        "t.id as transcript_id, ev.id as eval_id, ev.status as eval_status, ev.percentage, ev.grade, ev.total_marks, ev.max_total "
        "FROM answer_scripts a JOIN exams e ON a.exam_id=e.id "
        "LEFT JOIN transcripts t ON t.script_id=a.id "
        "LEFT JOIN evaluations ev ON ev.script_id=a.id "
        "WHERE a.student_id=? ORDER BY a.id DESC", (sid,)
    ).fetchall()
    conn.close()
    return render_template("student_dashboard.html", student=student, my_scripts=my_scripts)


@flask_app.route("/api/student/result/<int:script_id>")
@login_required("student")
def student_result(script_id):
    conn = get_db()
    data = _student_result_context(conn, script_id, session["user_id"])
    conn.close()
    if not data:
        return "Not found", 404
    return render_template("result.html", **data)


@flask_app.route("/api/student/ai-suggestions/<int:script_id>")
@login_required("student")
def student_ai_suggestions(script_id):
    conn = get_db()
    data = _student_result_context(conn, script_id, session["user_id"])
    conn.close()
    if not data:
        return "Not found", 404
    return render_template("ai_suggestions.html", **data)


@flask_app.route("/api/student/report-card/<int:script_id>")
@login_required("student")
def student_report_card(script_id):
    conn = get_db()
    data = _student_result_context(conn, script_id, session["user_id"])
    conn.close()
    if not data:
        return "Not found", 404
    return render_template("report_card.html", **data)


@flask_app.route("/api/student/downloads")
@login_required("student")
def student_downloads():
    conn = get_db()
    sid = session["user_id"]
    scripts = conn.execute(
        "SELECT a.id as script_id, e.subject, e.exam_name, ev.status, ev.percentage, ev.grade "
        "FROM answer_scripts a JOIN exams e ON a.exam_id=e.id "
        "LEFT JOIN evaluations ev ON ev.script_id=a.id "
        "WHERE a.student_id=? ORDER BY a.id DESC", (sid,)
    ).fetchall()
    conn.close()
    return render_template("downloads.html", scripts=scripts)


def _student_result_context(conn, script_id, student_id):
    script = conn.execute(
        "SELECT a.*, s.reg_no, s.name, s.department, s.year, e.subject, e.exam_name, e.date "
        "FROM answer_scripts a JOIN students s ON a.student_id=s.id JOIN exams e ON a.exam_id=e.id "
        "WHERE a.id=? AND a.student_id=?", (script_id, student_id)
    ).fetchone()
    if not script:
        return None
    ev = conn.execute("SELECT * FROM evaluations WHERE script_id=?", (script_id,)).fetchone()
    questions = conn.execute("SELECT * FROM questions WHERE exam_id=? ORDER BY id", (script["exam_id"],)).fetchall()
    marks = []
    remarks = ""
    if ev:
        marks = conn.execute("SELECT * FROM question_marks WHERE evaluation_id=? ORDER BY id", (ev["id"],)).fetchall()
        rem = conn.execute("SELECT * FROM faculty_remarks WHERE evaluation_id=?", (ev["id"],)).fetchone()
        remarks = rem["remarks"] if rem else ""

    # section totals
    section_totals = {"Section A": {"scored": 0, "max": 0}, "Section B": {"scored": 0, "max": 0}, "Section C": {"scored": 0, "max": 0}}
    q_by_id = {q["id"]: q for q in questions}
    for m in marks:
        q = q_by_id.get(m["question_id"])
        if q and q["section_name"] in section_totals:
            section_totals[q["section_name"]]["scored"] += m["marks_awarded"]
            section_totals[q["section_name"]]["max"] += q["max_marks"]

    return {
        "script": script, "eval_row": ev, "questions": questions, "marks": marks,
        "remarks": remarks, "section_totals": section_totals, "script_id": script_id,
    }


# ---------- Student downloads ----------
@flask_app.route("/api/download/result/<int:script_id>")
@login_required("student")
def download_result(script_id):
    conn = get_db()
    data = _student_result_context(conn, script_id, session["user_id"])
    conn.close()
    if not data or not data["eval_row"]:
        return "Not available", 404
    path = pdf_utils.evaluated_sheet_pdf(
        {"reg_no": data["script"]["reg_no"], "name": data["script"]["name"], "department": data["script"]["department"]},
        {"subject": data["script"]["subject"], "exam_name": data["script"]["exam_name"]},
        [dict(q) for q in data["questions"]],
        [dict(m) for m in data["marks"]],
        dict(data["eval_row"]),
    )
    return send_file(path, as_attachment=True)


@flask_app.route("/api/download/ai-report/<int:script_id>")
@login_required("student")
def download_ai_report(script_id):
    conn = get_db()
    data = _student_result_context(conn, script_id, session["user_id"])
    conn.close()
    if not data or not data["eval_row"]:
        return "Not available", 404
    path = pdf_utils.ai_suggestions_pdf(
        {"reg_no": data["script"]["reg_no"], "name": data["script"]["name"]},
        {"subject": data["script"]["subject"], "exam_name": data["script"]["exam_name"]},
        [dict(q) for q in data["questions"]],
        [dict(m) for m in data["marks"]],
        data["eval_row"]["ai_summary"] or "",
    )
    return send_file(path, as_attachment=True)


@flask_app.route("/api/download/report-card/<int:script_id>")
@login_required("student")
def download_report_card(script_id):
    conn = get_db()
    data = _student_result_context(conn, script_id, session["user_id"])
    conn.close()
    if not data or not data["eval_row"]:
        return "Not available", 404
    path = pdf_utils.report_card_pdf(
        {"reg_no": data["script"]["reg_no"], "name": data["script"]["name"],
         "department": data["script"]["department"], "year": data["script"]["year"]},
        {"subject": data["script"]["subject"], "exam_name": data["script"]["exam_name"],
         "id": data["script"]["exam_id"], "date": data["script"]["date"]},
        [dict(q) for q in data["questions"]],
        [dict(m) for m in data["marks"]],
        dict(data["eval_row"]),
        data["remarks"],
        data["eval_row"]["ai_summary"] or "",
    )
    return send_file(path, as_attachment=True)


# Health
@flask_app.route("/api/health")
def health():
    return jsonify({"status": "ok", "app": "ExamMind"})
if __name__ == "__main__":
    flask_app.run(debug=True)