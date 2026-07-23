"""AI helpers: OCR, semantic similarity, LLM-powered model answer + feedback."""
import os
import asyncio
from pathlib import Path

from PIL import Image
import pytesseract

pytesseract.pytesseract.tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
import re

# LLM disabled (temporary)
HAS_LLM = False
EMERGENT_LLM_KEY = os.environ.get("EMERGENT_LLM_KEY", "")
def ocr_extract(file_path: str) -> str:
    """Extract text from image or PDF using Tesseract."""
    p = Path(file_path)
    if not p.exists():
        return ""
    ext = p.suffix.lower()
    try:
        if ext == ".pdf":
            try:
                from pdf2image import convert_from_path
                pages = convert_from_path(str(p), dpi=200)
                out = []
                for i, page in enumerate(pages):
                    out.append(f"--- Page {i+1} ---\n" + pytesseract.image_to_string(page))
                return "\n".join(out).strip()
            except Exception as e:
                return f"[PDF OCR error: {e}]"
        elif ext in {".png", ".jpg", ".jpeg", ".webp", ".tiff", ".bmp"}:
            img = Image.open(str(p))
            return pytesseract.image_to_string(img).strip()
        elif ext == ".txt":
            return p.read_text(encoding="utf-8", errors="ignore")
        elif ext == ".docx":
            try:
                from docx import Document
                doc = Document(str(p))
                return "\n".join(par.text for par in doc.paragraphs)
            except Exception as e:
                return f"[DOCX error: {e}]"
    except Exception as e:
        return f"[OCR error: {e}]"
    return ""


_vectorizer = TfidfVectorizer(stop_words="english", ngram_range=(1, 2))


def similarity_score(reference: str, answer: str) -> float:
    """Return cosine similarity 0..1 between reference answer and student answer."""
    ref = (reference or "").strip()
    ans = (answer or "").strip()
    if not ref or not ans:
        return 0.0
    try:
        tfidf = TfidfVectorizer(stop_words="english", ngram_range=(1, 2)).fit_transform([ref, ans])
        sim = cosine_similarity(tfidf[0:1], tfidf[1:2])[0][0]
        # combine with keyword coverage
        ref_kw = set(_keywords(ref))
        ans_kw = set(_keywords(ans))
        coverage = len(ref_kw & ans_kw) / max(len(ref_kw), 1)
        final = 0.6 * sim + 0.4 * coverage
        return float(max(0.0, min(1.0, final)))
    except Exception:
        return 0.0


def _keywords(text):
    # naive: words > 4 chars
    return [w.lower() for w in re.findall(r"[A-Za-z]{4,}", text or "")]


def confidence_label(sim: float) -> str:
    if sim >= 0.75:
        return "High"
    if sim >= 0.5:
        return "Medium"
    return "Low"


def grade_from_pct(pct: float) -> str:
    if pct >= 90: return "O"
    if pct >= 80: return "A+"
    if pct >= 70: return "A"
    if pct >= 60: return "B+"
    if pct >= 50: return "B"
    if pct >= 40: return "C"
    return "F"


# ---------------- LLM helpers (sync wrappers using asyncio.run) ----------------

def _run(coro):
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            # Fallback: create new loop in a thread
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor() as ex:
                return ex.submit(asyncio.run, coro).result()
        return loop.run_until_complete(coro)
    except RuntimeError:
        return asyncio.run(coro)


async def _chat_once(system: str, user: str, session_id: str) -> str:
    if not (HAS_LLM and EMERGENT_LLM_KEY):
        return ""
    chat = LlmChat(
        api_key=EMERGENT_LLM_KEY,
        session_id=session_id,
        system_message=system,
    ).with_model("gemini", "gemini-3-flash-preview")
    try:
        resp = await chat.send_message(UserMessage(text=user))
        return resp if isinstance(resp, str) else str(resp)
    except Exception as e:
        return f"[LLM error: {e}]"


def generate_model_answer(question_text: str, max_marks: int) -> str:
    if not (HAS_LLM and EMERGENT_LLM_KEY):
        return f"[Model answer for: {question_text[:60]}...]\n\n(Enable LLM key for AI-generated answers.)"
    system = "You are an expert university examiner. Write concise, structured model answers suitable for grading."
    user = (
        f"Write a model answer for the following question worth {max_marks} marks. "
        f"Keep it accurate, well-structured, and around {max_marks * 25} words.\n\nQUESTION: {question_text}"
    )
    return _run(_chat_once(system, user, f"model-answer-{abs(hash(question_text))%10**8}")).strip()


def ai_evaluate_answer(question_text: str, model_answer: str, student_answer: str, max_marks: int):
    """Return dict with marks_awarded, similarity, confidence, feedback."""
    sim = similarity_score(model_answer, student_answer)
    marks = round(sim * max_marks, 1)
    conf = confidence_label(sim)
    feedback = ""

    if HAS_LLM and EMERGENT_LLM_KEY and student_answer.strip():
        system = "You are a strict but fair university examiner giving constructive feedback in 2-3 sentences."
        user = (
            f"Question (max {max_marks} marks): {question_text}\n\n"
            f"Model answer: {model_answer}\n\n"
            f"Student answer: {student_answer}\n\n"
            f"Similarity score: {sim*100:.0f}%. Provide a 2-3 sentence feedback: what's good, what's missing, one concrete improvement. Return only the feedback text."
        )
        try:
            feedback = _run(_chat_once(system, user, f"eval-{abs(hash(student_answer))%10**8}")).strip()
        except Exception:
            feedback = ""

    if not feedback:
        if sim >= 0.75:
            feedback = "Excellent answer covering key points with good structure."
        elif sim >= 0.5:
            feedback = "Reasonable answer. Add more depth and examples for full marks."
        elif sim >= 0.25:
            feedback = "Partial answer. Missing several important concepts."
        else:
            feedback = "Weak or missing answer. Please revise the topic and re-attempt."

    return {
        "marks_awarded": marks,
        "similarity": round(sim * 100, 1),
        "confidence": conf,
        "feedback": feedback,
    }


def ai_overall_summary(question_scores: list, percentage: float) -> str:
    """question_scores: [{'q':'Q1','marks':9,'max':10,'feedback':'...'}]"""
    if not (HAS_LLM and EMERGENT_LLM_KEY):
        if percentage >= 75:
            return "Strong performance overall. Excellent understanding across topics."
        if percentage >= 50:
            return "Fair performance. Work on writing structured answers with more examples."
        return "Needs improvement. Revise the fundamentals and practice writing detailed answers."
    system = "You are a supportive university mentor. Write a short overall performance summary (3-4 sentences) with strengths and improvement areas."
    lines = "\n".join(f"{q['q']}: {q['marks']}/{q['max']}" for q in question_scores)
    user = f"Student scored {percentage:.1f}% overall.\nPer-question breakdown:\n{lines}\n\nWrite the summary."
    try:
        return _run(_chat_once(system, user, f"summary-{abs(hash(lines))%10**8}")).strip()
    except Exception:
        return "Performance summary unavailable."


def split_answers_by_question(transcript_text: str, num_questions: int):
    """Try to split OCR transcript into per-question chunks. Returns list of strings."""
    if not transcript_text:
        return [""] * num_questions
    # Look for Q1, Q2, ... patterns
    pattern = re.compile(r"\bQ\s*(\d+)[\.:\)]?\s*", re.IGNORECASE)
    matches = list(pattern.finditer(transcript_text))
    if len(matches) >= 2:
        chunks = [""] * num_questions
        for i, m in enumerate(matches):
            try:
                idx = int(m.group(1)) - 1
                start = m.end()
                end = matches[i + 1].start() if i + 1 < len(matches) else len(transcript_text)
                if 0 <= idx < num_questions:
                    chunks[idx] = transcript_text[start:end].strip()
            except Exception:
                continue
        return chunks
    # Fallback: split roughly equally
    n = max(num_questions, 1)
    step = max(len(transcript_text) // n, 1)
    return [transcript_text[i * step:(i + 1) * step].strip() for i in range(n)]