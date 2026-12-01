"""Resume PDF/text parsing and TF-IDF + skill matching against job descriptions."""

from __future__ import annotations

import math
import re
from collections import Counter
from pathlib import Path
from typing import Any

from pypdf import PdfReader

TECH_SKILLS: tuple[str, ...] = (
    "python", "java", "c++", "c#", "javascript", "typescript", "go", "rust", "sql",
    "fastapi", "django", "flask", "spring boot", "node.js", "express", "react", "next.js",
    "postgresql", "mysql", "sqlite", "mongodb", "redis", "kafka",
    "docker", "kubernetes", "aws", "gcp", "azure", "linux", "git", "ci/cd", "github actions",
    "rest api", "graphql", "grpc", "microservices", "system design",
    "pytorch", "tensorflow", "scikit-learn", "pandas", "numpy",
    "llm", "rag", "mcp", "langchain", "langgraph", "embeddings", "vector database",
    "pytest", "unit testing", "data structures", "algorithms",
)

_STOPWORDS = frozenset(
    {
        "a", "an", "the", "and", "or", "for", "to", "of", "in", "on", "with", "is", "are",
        "was", "were", "be", "by", "as", "at", "from", "that", "this", "we", "you", "your",
        "our", "will", "have", "has", "can", "should", "must", "ability", "experience",
        "years", "work", "working", "team", "role", "job", "requirements", "strong",
    }
)


def extract_text_from_pdf(pdf_path: str | Path) -> str:
    """Extract concatenated text from all pages of a PDF resume."""
    path = Path(pdf_path)
    if not path.exists() or not path.is_file():
        raise FileNotFoundError(f"Resume PDF not found at: {path}")
    reader = PdfReader(str(path))
    pages = [page.extract_text() or "" for page in reader.pages]
    text = "\n".join(pages).strip()
    if not text:
        raise ValueError("Could not extract any selectable text from the PDF.")
    return text


def extract_skills(text: str) -> list[str]:
    """Detect known SDE/AI skills in text using boundary-safe matching."""
    lowered = text.lower()
    found: list[str] = []
    for skill in TECH_SKILLS:
        # Use non-word boundaries so symbols like c++, c#, node.js, next.js match cleanly.
        pattern = rf"(?<![a-z0-9]){re.escape(skill)}(?![a-z0-9])"
        if re.search(pattern, lowered):
            found.append(skill)
    return found


def _tokenize(text: str) -> list[str]:
    tokens = re.findall(r"[a-z0-9+#.]{2,}", text.lower())
    return [t for t in tokens if t not in _STOPWORDS]


def compute_tfidf_cosine_similarity(text_a: str, text_b: str) -> float:
    """Compute 2-document TF-IDF cosine similarity in [0.0, 1.0]."""
    tokens_a = _tokenize(text_a)
    tokens_b = _tokenize(text_b)
    if not tokens_a or not tokens_b:
        return 0.0

    tf_a = Counter(tokens_a)
    tf_b = Counter(tokens_b)
    vocab = set(tf_a) | set(tf_b)

    vec_a: dict[str, float] = {}
    vec_b: dict[str, float] = {}
    for term in vocab:
        df = (1 if term in tf_a else 0) + (1 if term in tf_b else 0)
        idf = math.log((2 + 1) / (df + 1)) + 1.0
        vec_a[term] = (tf_a[term] / len(tokens_a)) * idf
        vec_b[term] = (tf_b[term] / len(tokens_b)) * idf

    dot = sum(vec_a[t] * vec_b[t] for t in vocab)
    norm_a = math.sqrt(sum(v * v for v in vec_a.values()))
    norm_b = math.sqrt(sum(v * v for v in vec_b.values()))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def match_resume_to_job(
    job_description: str,
    resume_path: str = "",
    resume_text: str = "",
) -> dict[str, Any]:
    """Score how well a resume (PDF path or raw text) matches a job description."""
    jd_clean = job_description.strip()
    if not jd_clean:
        raise ValueError("job_description cannot be empty.")

    warning: str | None = None

    if resume_path.strip():
        candidate = Path(resume_path.strip())
        if candidate.exists() and candidate.is_file():
            resolved_resume = extract_text_from_pdf(candidate)
            source = str(candidate)
        elif resume_text.strip():
            resolved_resume = resume_text.strip()
            source = "inline_text"
            warning = (
                f"Resume PDF not found at '{candidate}'; "
                "scored using inline 'resume_text' instead."
            )
        else:
            raise FileNotFoundError(
                f"Resume PDF not found at '{candidate}'. "
                "Pass a real PDF path on your PC or leave resume_path empty and pass resume_text."
            )
    elif resume_text.strip():
        resolved_resume = resume_text.strip()
        source = "inline_text"
    else:
        raise ValueError("Provide either 'resume_path' (PDF) or 'resume_text'.")

    jd_skills = extract_skills(jd_clean)
    resume_skills = set(extract_skills(resolved_resume))

    matched_skills = [s for s in jd_skills if s in resume_skills]
    missing_skills = [s for s in jd_skills if s not in resume_skills]

    if jd_skills:
        skill_match_ratio = len(matched_skills) / len(jd_skills)
    else:
        skill_match_ratio = 0.0

    tfidf_sim = compute_tfidf_cosine_similarity(resolved_resume, jd_clean)

    # Weight structured skill coverage higher (70%) when JD specifies known tech skills.
    if jd_skills:
        overall = (0.7 * skill_match_ratio) + (0.3 * tfidf_sim)
    else:
        overall = tfidf_sim

    overall_pct = round(overall * 100, 1)
    result: dict[str, Any] = {
        "resume_source": source,
        "overall_match_pct": overall_pct,
        "skill_match_pct": round(skill_match_ratio * 100, 1),
        "tfidf_similarity_pct": round(tfidf_sim * 100, 1),
        "matched_skills": matched_skills,
        "missing_skills": missing_skills,
        "resume_skills_detected": sorted(resume_skills),
        "recommendation": (
            "Strong match \u2014 emphasize matched projects in your top bullet points."
            if overall_pct >= 65
            else "Moderate/partial match \u2014 tailor your resume with missing keywords where you have experience."
        ),
    }
    if warning:
        result["warning"] = warning
    return result
