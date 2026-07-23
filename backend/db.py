"""SQLite database setup and helpers for ExamMind."""
import sqlite3
import os
from pathlib import Path
from werkzeug.security import generate_password_hash
from datetime import datetime

ROOT_DIR = Path(__file__).parent
DB_PATH = ROOT_DIR / "exammind.db"


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    """Create tables and seed demo data."""
    conn = get_db()
    c = conn.cursor()
    c.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            role TEXT NOT NULL,
            ref_id INTEGER
        );
        CREATE TABLE IF NOT EXISTS students (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            reg_no TEXT UNIQUE NOT NULL,
            name TEXT NOT NULL,
            department TEXT,
            year INTEGER,
            email TEXT
        );
        CREATE TABLE IF NOT EXISTS faculty (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            faculty_id TEXT UNIQUE NOT NULL,
            name TEXT NOT NULL,
            department TEXT,
            email TEXT
        );
        CREATE TABLE IF NOT EXISTS exams (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            subject TEXT NOT NULL,
            exam_name TEXT NOT NULL,
            date TEXT,
            status TEXT DEFAULT 'draft',
            faculty_id INTEGER,
            created_at TEXT
        );
        CREATE TABLE IF NOT EXISTS questions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            exam_id INTEGER,
            question_no TEXT,
            question_text TEXT,
            max_marks INTEGER,
            section_name TEXT,
            FOREIGN KEY(exam_id) REFERENCES exams(id)
        );
        CREATE TABLE IF NOT EXISTS answer_keys (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            question_id INTEGER,
            answer_text TEXT,
            FOREIGN KEY(question_id) REFERENCES questions(id)
        );
        CREATE TABLE IF NOT EXISTS answer_scripts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            exam_id INTEGER,
            student_id INTEGER,
            file_path TEXT,
            uploaded_at TEXT
        );
        CREATE TABLE IF NOT EXISTS transcripts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            script_id INTEGER,
            transcript_text TEXT,
            created_at TEXT
        );
        CREATE TABLE IF NOT EXISTS evaluations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            script_id INTEGER,
            total_marks REAL,
            max_total REAL,
            percentage REAL,
            grade TEXT,
            status TEXT DEFAULT 'pending',
            evaluated_at TEXT,
            ai_summary TEXT
        );
        CREATE TABLE IF NOT EXISTS question_marks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            evaluation_id INTEGER,
            question_id INTEGER,
            student_answer TEXT,
            marks_awarded REAL,
            similarity REAL,
            confidence TEXT,
            feedback TEXT
        );
        CREATE TABLE IF NOT EXISTS faculty_remarks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            evaluation_id INTEGER,
            remarks TEXT
        );
        """
    )
    conn.commit()

    # Seed demo data if empty
    c.execute("SELECT COUNT(*) FROM users")
    if c.fetchone()[0] == 0:
        seed_demo(conn)

    conn.close()


def seed_demo(conn):
    c = conn.cursor()
    now = datetime.utcnow().isoformat()

    # Faculty
    c.execute(
        "INSERT INTO faculty (faculty_id, name, department, email) VALUES (?,?,?,?)",
        ("FAC001", "Dr. Meera Iyer", "Artificial Intelligence & Data Science", "meera@exammind.edu"),
    )
    fac_pk = c.lastrowid
    c.execute(
        "INSERT INTO users (username, password, role, ref_id) VALUES (?,?,?,?)",
        ("FAC001", generate_password_hash("faculty123"), "faculty", fac_pk),
    )

    # Students
    students = [
        ("21AD001", "Asha Ramesh", "AI & DS", 3, "asha@student.edu"),
        ("21AD002", "Rahul Verma", "AI & DS", 3, "rahul@student.edu"),
        ("21AD003", "Priya Sharma", "AI & DS", 3, "priya@student.edu"),
        ("21AD004", "Karthik Nair", "AI & DS", 3, "karthik@student.edu"),
        ("21AD005", "Sneha Patel", "AI & DS", 3, "sneha@student.edu"),
        ("21AD006", "Arjun Mehta", "AI & DS", 3, "arjun@student.edu"),
        ("21AD007", "Divya Rao", "AI & DS", 3, "divya@student.edu"),
        ("21AD008", "Vikram Singh", "AI & DS", 3, "vikram@student.edu"),
    ]
    student_ids = []
    for reg, name, dept, yr, em in students:
        c.execute(
            "INSERT INTO students (reg_no, name, department, year, email) VALUES (?,?,?,?,?)",
            (reg, name, dept, yr, em),
        )
        sid = c.lastrowid
        student_ids.append(sid)
        c.execute(
            "INSERT INTO users (username, password, role, ref_id) VALUES (?,?,?,?)",
            (reg, generate_password_hash("student123"), "student", sid),
        )

    # Exam
    c.execute(
        "INSERT INTO exams (subject, exam_name, date, status, faculty_id, created_at) VALUES (?,?,?,?,?,?)",
        ("Machine Learning", "Mid Semester Exam", "2026-01-10", "active", fac_pk, now),
    )
    exam_id = c.lastrowid

    # Questions & answer keys
    questions = [
        ("Q1", "Define supervised learning and give two real-world examples.", 10, "Section A",
         "Supervised learning is a machine learning paradigm where the model learns from labeled training data, mapping inputs to known outputs. It uses features and target labels to build a predictive function. Examples include email spam detection (classifying emails as spam or ham) and house price prediction (regression using features like area, location, bedrooms)."),
        ("Q2", "Explain the difference between overfitting and underfitting with remedies.", 10, "Section A",
         "Overfitting occurs when a model learns training data including noise, resulting in high training accuracy but poor generalization. Underfitting occurs when a model is too simple to capture underlying patterns, giving poor performance on both training and test data. Remedies for overfitting: regularization (L1/L2), dropout, more training data, cross-validation, simpler models. Remedies for underfitting: increase model complexity, add features, reduce regularization, train longer."),
        ("Q3", "What is a confusion matrix? Describe precision and recall.", 5, "Section A",
         "A confusion matrix is a table showing true positives, true negatives, false positives and false negatives of a classifier. Precision = TP/(TP+FP) measures how many predicted positives are actual positives. Recall = TP/(TP+FN) measures how many actual positives were correctly identified."),
        ("Q4", "Describe the K-Means clustering algorithm step by step.", 10, "Section B",
         "K-Means clustering: (1) Choose number of clusters K. (2) Randomly initialize K centroids. (3) Assign each data point to the nearest centroid using Euclidean distance. (4) Recompute centroids as the mean of all points assigned to each cluster. (5) Repeat steps 3-4 until centroids stop changing or a max iteration is reached. It minimizes within-cluster variance and works best when clusters are spherical and roughly equal in size."),
        ("Q5", "List and explain any three activation functions used in neural networks.", 10, "Section B",
         "Sigmoid: outputs between 0 and 1, useful for binary classification but suffers vanishing gradients. ReLU (Rectified Linear Unit): f(x)=max(0,x), computationally efficient, avoids vanishing gradient for positive inputs, most popular in deep networks. Tanh: outputs between -1 and 1, zero-centered, better than sigmoid but still has vanishing gradient. Softmax: converts logits to probability distribution, used in multi-class classification output layer."),
        ("Q6", "Why is feature scaling important? Name two techniques.", 5, "Section C",
         "Feature scaling brings all features to a comparable range so that algorithms based on distance (KNN, K-Means, SVM) or gradient descent converge faster and are not biased toward large-valued features. Techniques: Min-Max Normalization (scales to 0-1) and Standardization / Z-score (mean 0, std 1)."),
    ]
    qids = []
    for qno, qtext, mm, sec, ans in questions:
        c.execute(
            "INSERT INTO questions (exam_id, question_no, question_text, max_marks, section_name) VALUES (?,?,?,?,?)",
            (exam_id, qno, qtext, mm, sec),
        )
        qid = c.lastrowid
        qids.append(qid)
        c.execute("INSERT INTO answer_keys (question_id, answer_text) VALUES (?,?)", (qid, ans))

    # Sample student answers with varying quality (demo data)
    sample_answers = {
        student_ids[0]: [  # Asha - strong
            "Supervised learning uses labeled data to train models that map inputs to outputs. Examples: spam email classification and predicting house prices from features like area and location.",
            "Overfitting: model memorizes training data including noise, poor on test data. Underfitting: too simple, poor on both. Remedy overfitting with regularization, dropout, more data. Remedy underfitting with more complex models and features.",
            "A confusion matrix shows TP, FP, TN, FN. Precision = TP/(TP+FP). Recall = TP/(TP+FN).",
            "Choose K, initialize centroids randomly, assign points to nearest centroid, recompute centroids as mean, repeat until convergence.",
            "Sigmoid maps to (0,1), ReLU is max(0,x) very popular, Tanh maps to (-1,1) zero centered.",
            "Feature scaling helps distance-based algorithms and gradient descent converge faster. Techniques: Min-Max normalization and Standardization.",
        ],
        student_ids[1]: [  # Rahul - good
            "Supervised learning is training with labeled data. Example: spam detection and predicting stock prices.",
            "Overfitting happens when model fits noise. Underfitting is too simple. Use regularization to fix overfitting.",
            "Confusion matrix has TP,FP,TN,FN. Precision is about correct positive predictions.",
            "K-Means: pick K, init centroids, assign closest, update centroids, repeat.",
            "Sigmoid, ReLU, Tanh are activation functions used in neural nets.",
            "Feature scaling is important for KNN and gradient descent. Use normalization.",
        ],
        student_ids[2]: [  # Priya - average
            "Supervised learning uses training examples.",
            "Overfitting is bad. Underfitting is also bad. We use dropout.",
            "Confusion matrix has 4 values. Precision and recall are metrics.",
            "K-Means makes clusters using centroids.",
            "ReLU and sigmoid are activation functions.",
            "Feature scaling makes values small. Normalization is used.",
        ],
        student_ids[3]: [  # Karthik - very strong
            "Supervised learning is a paradigm where models learn from labeled input-output pairs to make predictions on unseen data. Examples: (1) Email spam detection - classification using labeled spam/ham emails. (2) House price prediction - regression using features like size, location, bedrooms.",
            "Overfitting: model captures noise in training data leading to high train accuracy but poor test performance. Underfitting: model too simple, misses patterns, poor on both. Remedies for overfitting: L1/L2 regularization, dropout, cross-validation, more training data. Remedies for underfitting: increase complexity, add features, train longer.",
            "A confusion matrix is a 2x2 table showing TP, TN, FP, FN counts. Precision = TP/(TP+FP) - proportion of predicted positives that are correct. Recall = TP/(TP+FN) - proportion of actual positives correctly identified.",
            "K-Means: (1) Choose K clusters. (2) Initialize K centroids randomly. (3) Assign each point to nearest centroid by Euclidean distance. (4) Recompute centroids as mean of assigned points. (5) Repeat 3-4 until convergence. Minimizes within-cluster sum of squares.",
            "Sigmoid: maps to (0,1), used in binary classification, has vanishing gradient. ReLU: max(0,x), fast, dominant in deep networks, avoids vanishing gradient for positive inputs. Tanh: zero-centered (-1,1) output, better than sigmoid in hidden layers.",
            "Feature scaling standardizes ranges so distance-based algorithms and gradient descent are not biased. Techniques: Min-Max Normalization scales to [0,1]; Standardization gives mean 0 variance 1.",
        ],
    }

    for sid in student_ids:
        # create an answer_script row (no actual file)
        c.execute(
            "INSERT INTO answer_scripts (exam_id, student_id, file_path, uploaded_at) VALUES (?,?,?,?)",
            (exam_id, sid, f"uploads/demo_{sid}.pdf", now),
        )
        script_id = c.lastrowid

        answers = sample_answers.get(sid)
        if not answers:
            # fill with placeholder answers for remaining students
            answers = [
                "Answer not attempted." if i % 3 == 0 else f"Brief answer for question {i+1} touching key concepts."
                for i in range(len(questions))
            ]

        transcript_text = "\n\n".join(f"Q{i+1}. {a}" for i, a in enumerate(answers))
        c.execute(
            "INSERT INTO transcripts (script_id, transcript_text, created_at) VALUES (?,?,?)",
            (script_id, transcript_text, now),
        )

        # Evaluation
        total = 0.0
        max_total = 0.0
        per_q = []
        for i, (qno, qtext, mm, sec, ans) in enumerate(questions):
            student_ans = answers[i]
            # simple heuristic scoring for seed
            sim = _simple_similarity(ans, student_ans)
            awarded = round(sim * mm, 1)
            conf = "High" if sim >= 0.75 else ("Medium" if sim >= 0.45 else "Low")
            fb = _seed_feedback(sim)
            per_q.append((qids[i], student_ans, awarded, round(sim * 100, 1), conf, fb, mm))
            total += awarded
            max_total += mm

        pct = round((total / max_total) * 100, 2) if max_total else 0
        grade = _grade(pct)
        ai_summary = _seed_summary(pct)
        c.execute(
            "INSERT INTO evaluations (script_id, total_marks, max_total, percentage, grade, status, evaluated_at, ai_summary) VALUES (?,?,?,?,?,?,?,?)",
            (script_id, total, max_total, pct, grade, "published", now, ai_summary),
        )
        eval_id = c.lastrowid
        for qid, sa, aw, sim100, conf, fb, mm in per_q:
            c.execute(
                "INSERT INTO question_marks (evaluation_id, question_id, student_answer, marks_awarded, similarity, confidence, feedback) VALUES (?,?,?,?,?,?,?)",
                (eval_id, qid, sa, aw, sim100, conf, fb),
            )
        c.execute(
            "INSERT INTO faculty_remarks (evaluation_id, remarks) VALUES (?,?)",
            (eval_id, "Overall consistent performance. Focus on writing detailed explanations with examples."),
        )

    conn.commit()


def _simple_similarity(a, b):
    """Very light token-overlap similarity for seed data only."""
    sa = set(a.lower().split())
    sb = set(b.lower().split())
    if not sa or not sb:
        return 0
    return len(sa & sb) / len(sa | sb)


def _seed_feedback(sim):
    if sim >= 0.75:
        return "Excellent answer covering all key points with clear examples."
    if sim >= 0.55:
        return "Good answer. Add more depth on definitions and one more example."
    if sim >= 0.35:
        return "Partial answer. Include core concepts and explanations."
    return "Needs improvement. Review the topic and re-attempt with structure."


def _seed_summary(pct):
    if pct >= 80:
        return "Outstanding performance across all sections. Strong grasp of ML concepts. Continue building on advanced topics."
    if pct >= 60:
        return "Good understanding with room to expand explanations. Practice writing structured answers with examples."
    if pct >= 40:
        return "Fair attempt. Revisit fundamentals of supervised learning, evaluation metrics and clustering."
    return "Significant improvement needed. Focus on core definitions, examples and stepwise explanations."


def _grade(pct):
    if pct >= 90: return "O"
    if pct >= 80: return "A+"
    if pct >= 70: return "A"
    if pct >= 60: return "B+"
    if pct >= 50: return "B"
    if pct >= 40: return "C"
    return "F"