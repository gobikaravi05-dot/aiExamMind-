"""PDF, Excel and text report generators for ExamMind."""
import os
from pathlib import Path
from io import BytesIO
from datetime import datetime
import qrcode

from reportlab.lib.pagesizes import A4, letter
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib import colors
from reportlab.lib.units import inch, cm
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, Image as RLImage
)
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

REPORTS_DIR = Path(__file__).parent / "evaluated_reports"
TRANSCRIPTS_DIR = Path(__file__).parent / "transcripts"
ANALYTICS_DIR = Path(__file__).parent / "analytics_reports"
for d in (REPORTS_DIR, TRANSCRIPTS_DIR, ANALYTICS_DIR):
    d.mkdir(parents=True, exist_ok=True)

PRIMARY = colors.HexColor("#0A66FF")
ACCENT = colors.HexColor("#E3F2FD")
DARK = colors.HexColor("#0F172A")


def _styles():
    ss = getSampleStyleSheet()
    ss.add(ParagraphStyle("H1blue", parent=ss["Heading1"], textColor=PRIMARY, spaceAfter=8))
    ss.add(ParagraphStyle("H2blue", parent=ss["Heading2"], textColor=PRIMARY, spaceAfter=6))
    ss.add(ParagraphStyle("Body11", parent=ss["BodyText"], fontSize=11, leading=15))
    ss.add(ParagraphStyle("Small", parent=ss["BodyText"], fontSize=9, textColor=colors.grey))
    return ss


def _header(story, ss, subtitle=""):
    story.append(Paragraph("<b>ExamMind</b> &nbsp;|&nbsp; AI-Powered Answer Script Evaluation", ss["H1blue"]))
    if subtitle:
        story.append(Paragraph(subtitle, ss["H2blue"]))
    story.append(Spacer(1, 8))


def transcript_pdf(student, exam, transcript_text: str) -> str:
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = TRANSCRIPTS_DIR / f"transcript_{student['reg_no']}_{ts}.pdf"
    doc = SimpleDocTemplate(str(out), pagesize=A4, topMargin=1.5 * cm, bottomMargin=1.5 * cm)
    ss = _styles()
    story = []
    _header(story, ss, f"Transcript — {exam['subject']} · {exam['exam_name']}")
    meta = [
        [f"Register No: {student['reg_no']}", f"Name: {student['name']}"],
        [f"Department: {student.get('department','-')}", f"Date: {datetime.now().strftime('%d %b %Y')}"],
    ]
    t = Table(meta, colWidths=[8 * cm, 8 * cm])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), ACCENT), ("BOX", (0, 0), (-1, -1), 0.5, PRIMARY)]))
    story.append(t)
    story.append(Spacer(1, 12))
    for para in transcript_text.split("\n\n"):
        if para.strip():
            story.append(Paragraph(para.replace("\n", "<br/>"), ss["Body11"]))
            story.append(Spacer(1, 6))
    doc.build(story)
    return str(out)


def transcript_txt(student, exam, transcript_text: str) -> str:
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = TRANSCRIPTS_DIR / f"transcript_{student['reg_no']}_{ts}.txt"
    with open(out, "w", encoding="utf-8") as f:
        f.write(f"ExamMind Transcript\n{exam['subject']} - {exam['exam_name']}\n")
        f.write(f"Student: {student['name']} ({student['reg_no']})\n")
        f.write("=" * 60 + "\n\n")
        f.write(transcript_text)
    return str(out)


def evaluated_sheet_pdf(student, exam, questions, marks_rows, eval_row) -> str:
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = REPORTS_DIR / f"evaluated_{student['reg_no']}_{ts}.pdf"
    doc = SimpleDocTemplate(str(out), pagesize=A4)
    ss = _styles()
    story = []
    _header(story, ss, f"Evaluated Answer Sheet — {student['name']} ({student['reg_no']})")

    data = [["Q", "Max", "Awarded", "Similarity", "Confidence"]]
    for q, m in zip(questions, marks_rows):
        data.append([q["question_no"], q["max_marks"], m["marks_awarded"], f"{m['similarity']}%", m["confidence"]])
    data.append(["", f"{eval_row['max_total']}", f"{eval_row['total_marks']}", f"{eval_row['percentage']}%", eval_row["grade"]])
    t = Table(data, colWidths=[2 * cm, 2 * cm, 3 * cm, 3 * cm, 3 * cm])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), PRIMARY),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
        ("BACKGROUND", (0, -1), (-1, -1), ACCENT),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
        ("ALIGN", (1, 0), (-1, -1), "CENTER"),
    ]))
    story.append(t)
    story.append(Spacer(1, 14))

    for q, m in zip(questions, marks_rows):
        story.append(Paragraph(f"<b>{q['question_no']}. {q['question_text']}</b> "
                               f"<font color='#0A66FF'>[{m['marks_awarded']}/{q['max_marks']}]</font>", ss["Body11"]))
        story.append(Paragraph(f"<b>Student Answer:</b> {m.get('student_answer','') or '(no answer)'}", ss["Body11"]))
        story.append(Paragraph(f"<b>AI Feedback:</b> <i>{m.get('feedback','')}</i>", ss["Small"]))
        story.append(Spacer(1, 8))

    doc.build(story)
    return str(out)


def marks_matrix_excel(exam, rows, questions) -> str:
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = REPORTS_DIR / f"marks_matrix_{exam['id']}_{ts}.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "Marks Matrix"
    headers = ["Reg No", "Student Name"] + [q["question_no"] for q in questions] + ["Section A", "Section B", "Section C", "Total", "%", "Grade"]
    ws.append(headers)
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="0A66FF")
        cell.alignment = Alignment(horizontal="center")
    for r in rows:
        ws.append([r["reg_no"], r["name"]] + [r["q_marks"].get(q["id"], "-") for q in questions] +
                  [r["section_totals"].get("Section A", 0), r["section_totals"].get("Section B", 0),
                   r["section_totals"].get("Section C", 0), r["total"], r["percentage"], r["grade"]])
    for col in ws.columns:
        max_len = max((len(str(c.value or "")) for c in col), default=10)
        ws.column_dimensions[col[0].column_letter].width = min(max_len + 2, 32)
    wb.save(out)
    return str(out)


def marks_matrix_pdf(exam, rows, questions) -> str:
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = REPORTS_DIR / f"marks_matrix_{exam['id']}_{ts}.pdf"
    doc = SimpleDocTemplate(str(out), pagesize=A4, topMargin=1 * cm, leftMargin=1 * cm, rightMargin=1 * cm)
    ss = _styles()
    story = []
    _header(story, ss, f"Marks Matrix — {exam['subject']} · {exam['exam_name']}")
    header = ["Reg", "Name"] + [q["question_no"] for q in questions] + ["Total", "%", "Grade"]
    data = [header]
    for r in rows:
        data.append([r["reg_no"], r["name"][:14]] +
                    [r["q_marks"].get(q["id"], "-") for q in questions] +
                    [r["total"], f"{r['percentage']}%", r["grade"]])
    t = Table(data, repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), PRIMARY),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("GRID", (0, 0), (-1, -1), 0.3, colors.grey),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("ALIGN", (2, 0), (-1, -1), "CENTER"),
    ]))
    story.append(t)
    doc.build(story)
    return str(out)


def analytics_pdf(exam, stats) -> str:
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = ANALYTICS_DIR / f"analytics_{exam['id']}_{ts}.pdf"
    doc = SimpleDocTemplate(str(out), pagesize=A4)
    ss = _styles()
    story = []
    _header(story, ss, f"Analytics — {exam['subject']} · {exam['exam_name']}")
    kpi = [
        ["Total Students", stats["total_students"]],
        ["Average Score", f"{stats['avg_pct']}%"],
        ["Highest Score", f"{stats['max_pct']}%"],
        ["Lowest Score", f"{stats['min_pct']}%"],
        ["Pass Percentage", f"{stats['pass_pct']}%"],
    ]
    t = Table(kpi, colWidths=[6 * cm, 5 * cm])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (0, -1), ACCENT), ("GRID", (0, 0), (-1, -1), 0.3, colors.grey),
                           ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold")]))
    story.append(t)
    story.append(Spacer(1, 12))
    story.append(Paragraph("Question-wise Average", ss["H2blue"]))
    qa = [["Question", "Average", "Max Marks"]] + [[q["question_no"], f"{q['avg']}", q["max_marks"]] for q in stats["per_question"]]
    t2 = Table(qa, colWidths=[4 * cm, 4 * cm, 4 * cm])
    t2.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), PRIMARY), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                            ("GRID", (0, 0), (-1, -1), 0.3, colors.grey)]))
    story.append(t2)
    story.append(Spacer(1, 12))
    story.append(Paragraph("Top 5 Students", ss["H2blue"]))
    top = [["Rank", "Reg No", "Name", "%"]] + [[i + 1, r["reg_no"], r["name"], f"{r['percentage']}%"] for i, r in enumerate(stats["top5"])]
    t3 = Table(top)
    t3.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), PRIMARY), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                            ("GRID", (0, 0), (-1, -1), 0.3, colors.grey)]))
    story.append(t3)
    doc.build(story)
    return str(out)


def report_card_pdf(student, exam, questions, marks_rows, eval_row, remarks, ai_summary) -> str:
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = REPORTS_DIR / f"reportcard_{student['reg_no']}_{ts}.pdf"
    doc = SimpleDocTemplate(str(out), pagesize=A4, topMargin=1.5 * cm)
    ss = _styles()
    story = []
    story.append(Paragraph("<b>ExamMind University</b>", ss["H1blue"]))
    story.append(Paragraph("Official Student Report Card", ss["H2blue"]))
    story.append(Spacer(1, 8))

    info = [
        ["Student Name", student["name"], "Register No", student["reg_no"]],
        ["Department", student.get("department", "-"), "Year", student.get("year", "-")],
        ["Subject", exam["subject"], "Exam", exam["exam_name"]],
        ["Exam Date", exam.get("date", "-"), "Result Date", datetime.now().strftime("%d %b %Y")],
    ]
    t = Table(info, colWidths=[3 * cm, 5 * cm, 3 * cm, 5 * cm])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (0, -1), ACCENT), ("BACKGROUND", (2, 0), (2, -1), ACCENT),
                           ("GRID", (0, 0), (-1, -1), 0.3, colors.grey),
                           ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                           ("FONTNAME", (2, 0), (2, -1), "Helvetica-Bold")]))
    story.append(t)
    story.append(Spacer(1, 12))

    data = [["Question", "Max Marks", "Awarded", "Status"]]
    for q, m in zip(questions, marks_rows):
        status = "Excellent" if m["similarity"] >= 75 else ("Good" if m["similarity"] >= 50 else ("Fair" if m["similarity"] >= 30 else "Needs Improvement"))
        data.append([q["question_no"], q["max_marks"], m["marks_awarded"], status])
    data.append(["TOTAL", eval_row["max_total"], eval_row["total_marks"], f"{eval_row['grade']} ({eval_row['percentage']}%)"])
    t2 = Table(data, colWidths=[3 * cm, 3.5 * cm, 3.5 * cm, 4 * cm])
    t2.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), PRIMARY),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.3, colors.grey),
        ("BACKGROUND", (0, -1), (-1, -1), ACCENT),
        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
    ]))
    story.append(t2)
    story.append(Spacer(1, 14))

    story.append(Paragraph("<b>AI Performance Summary</b>", ss["H2blue"]))
    story.append(Paragraph(ai_summary or "-", ss["Body11"]))
    story.append(Spacer(1, 8))
    story.append(Paragraph("<b>Faculty Remarks</b>", ss["H2blue"]))
    story.append(Paragraph(remarks or "No additional remarks.", ss["Body11"]))
    story.append(Spacer(1, 14))

    # QR code
    qr_data = f"ExamMind|{student['reg_no']}|{exam['id']}|{eval_row['grade']}|{eval_row['percentage']}"
    qr = qrcode.QRCode(box_size=3, border=2)
    qr.add_data(qr_data)
    qr.make()
    qr_img = qr.make_image(fill_color=str(PRIMARY), back_color="white")
    buf = BytesIO()
    qr_img.save(buf, format="PNG")
    buf.seek(0)
    story.append(RLImage(buf, width=3 * cm, height=3 * cm))
    story.append(Paragraph("<font size=8 color='grey'>Scan to verify authenticity</font>", ss["Small"]))
    doc.build(story)
    return str(out)


def ai_suggestions_pdf(student, exam, questions, marks_rows, ai_summary) -> str:
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = REPORTS_DIR / f"suggestions_{student['reg_no']}_{ts}.pdf"
    doc = SimpleDocTemplate(str(out), pagesize=A4)
    ss = _styles()
    story = []
    _header(story, ss, f"AI Suggestions — {student['name']} ({student['reg_no']})")
    for q, m in zip(questions, marks_rows):
        story.append(Paragraph(f"<b>{q['question_no']}. {q['question_text']}</b>", ss["H2blue"]))
        story.append(Paragraph(f"<b>Score:</b> {m['marks_awarded']}/{q['max_marks']} · <b>Confidence:</b> {m['confidence']}", ss["Body11"]))
        story.append(Paragraph(f"<b>AI Feedback:</b> {m['feedback']}", ss["Body11"]))
        story.append(Spacer(1, 8))
    story.append(Paragraph("<b>Overall Feedback</b>", ss["H2blue"]))
    story.append(Paragraph(ai_summary or "-", ss["Body11"]))
    doc.build(story)
    return str(out)