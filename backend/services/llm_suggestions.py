"""
LLM-powered resume improvement suggestion engine.

Enhancements over the previous version:
  - Category-wise structured suggestions: skills, projects, resume, ats,
    career, interview.
  - Priority scoring driven by match score, ATS score, missing
    high-priority skills, and experience gap.
  - Personalized project / certification / learning-resource
    recommendations derived from missing-skill knowledge bases.
  - Job-description keyword-gap detection and weak-project detection.
  - Stricter prompt engineering with a JSON-only response contract to
    reduce hallucination and keep output deterministic.
  - Retry + timeout wrapped LLM calls with structured logging.
  - In-memory TTL cache keyed on a hash of the rendered prompt, so
    repeated identical analyses skip the network call.
  - Smarter deterministic fallback that reuses the same category logic
    as the LLM path, so behaviour is consistent regardless of backend.

Public API is unchanged: `generate(...)` still returns `list[str]`.
A new `generate_categorized(...)` method is added for callers that want
the full structured breakdown (JSON-serializable dict of six categories).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Callable, Coroutine, Optional

from models.schemas import MatchBreakdown, ResumeProfile

logger = logging.getLogger(__name__)


def log_llm_provider_status() -> None:
    """Log which suggestion backend is active at startup."""
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    openai_key = os.getenv("OPENAI_API_KEY", "").strip()

    if gemini_key:
        logger.info("Gemini Enabled")
    else:
        logger.info("Gemini Disabled (Using Deterministic Suggestions)")

    if openai_key:
        logger.info("OpenAI API key detected (used before Gemini when both are set)")

# ---------------------------------------------------------------------------
# Static knowledge bases: missing skill -> personalized recommendation
# ---------------------------------------------------------------------------

SKILL_PROJECT_IDEAS: dict[str, str] = {
    "docker": "Containerize a FastAPI/Django service with Docker and docker-compose "
    "(multi-stage build, non-root user, healthcheck endpoint) and document the "
    "image size before/after optimization.",
    "kubernetes": "Deploy a small microservice to a local Kubernetes cluster "
    "(kind/minikube) with a Deployment, Service, ConfigMap, and a Horizontal "
    "Pod Autoscaler.",
    "aws": "Deploy a full-stack project on AWS (EC2 or ECS + S3 + RDS) provisioned "
    "with an IaC template (Terraform or CloudFormation), and note the monthly cost.",
    "azure": "Deploy an application to Azure App Service with a CI/CD pipeline via "
    "Azure DevOps or GitHub Actions.",
    "gcp": "Deploy a serverless API on Google Cloud Run backed by Cloud SQL and "
    "Cloud Storage.",
    "terraform": "Write Terraform modules to provision a reproducible cloud "
    "environment (VPC, compute, storage) with remote state and a plan/apply "
    "pipeline.",
    "kafka": "Build an event-driven pipeline using Kafka producers/consumers for "
    "real-time data processing, including a dead-letter topic.",
    "react": "Build a responsive SPA with React, proper state management, and API "
    "integration, deployed to Vercel or Netlify.",
    "graphql": "Add a GraphQL layer (Apollo or Strawberry) in front of an existing "
    "REST project to demonstrate schema and resolver design.",
    "ci/cd": "Set up a CI/CD pipeline (GitHub Actions or GitLab CI) with automated "
    "tests, linting, and a deploy stage gated on green builds.",
    "airflow": "Build a data pipeline orchestrated with Apache Airflow that ingests, "
    "transforms, and loads data on a schedule, with retry/alerting configured.",
    "spark": "Process a large dataset with PySpark: a batch ETL job plus a short "
    "write-up of the performance tuning applied.",
    "machine learning": "Ship an end-to-end ML project: data pipeline, model "
    "training/evaluation, and a served inference API with basic monitoring.",
    "nlp": "Build an NLP project (text classification or a RAG chatbot) with a "
    "small evaluation harness comparing at least two approaches.",
    "sql": "Design a normalized schema and write optimized SQL queries (with "
    "EXPLAIN-verified indexing) for a reporting dashboard.",
    "redis": "Add a Redis caching layer to an existing API and measure the latency "
    "improvement before/after.",
    "microservices": "Split a monolith into 2-3 services communicating via REST or "
    "gRPC behind a shared API gateway.",
    "testing": "Add a full test suite (unit + integration) reaching 80%+ coverage "
    "with a CI gate that blocks merges on failure.",
}

SKILL_CERTIFICATIONS: dict[str, str] = {
    "aws": "AWS Certified Cloud Practitioner (or Solutions Architect Associate for "
    "backend-heavy roles)",
    "azure": "Microsoft Certified: Azure Fundamentals (AZ-900)",
    "gcp": "Google Associate Cloud Engineer",
    "kubernetes": "Certified Kubernetes Administrator (CKA)",
    "docker": "Docker Certified Associate (DCA)",
    "terraform": "HashiCorp Certified: Terraform Associate",
    "scrum": "Certified ScrumMaster (CSM)",
    "security": "CompTIA Security+",
    "data science": "IBM or Google Data Science Professional Certificate",
    "machine learning": "DeepLearning.AI Machine Learning Specialization",
    "project management": "PMP or Google Project Management Certificate",
}

SKILL_RESOURCES: dict[str, str] = {
    "docker": "Docker official docs; 'Docker Deep Dive' by Nigel Poulton",
    "kubernetes": "Kubernetes official docs; 'Kubernetes Up & Running'",
    "aws": "AWS Skill Builder free-tier learning paths",
    "azure": "Microsoft Learn: Azure Fundamentals path",
    "gcp": "Google Cloud Skills Boost",
    "react": "react.dev official docs, then build 2-3 small apps",
    "system design": "'Designing Data-Intensive Applications'; ByteByteGo",
    "sql": "Mode SQL tutorial; LeetCode SQL track",
    "machine learning": "Andrew Ng's Machine Learning Specialization (Coursera)",
    "nlp": "Hugging Face NLP course",
    "kafka": "Confluent's Kafka fundamentals course",
    "terraform": "HashiCorp Learn: Terraform tutorials",
}

CATEGORY_KEYS: tuple[str, ...] = (
    "skills",
    "projects",
    "resume",
    "ats",
    "career",
    "interview",
)

_STOPWORDS = {
    "the", "and", "for", "with", "you", "your", "our", "are", "will", "have",
    "this", "that", "from", "who", "what", "into", "able", "team", "role",
    "work", "years", "year", "experience", "job", "using", "use", "including",
    "strong", "good", "such", "etc", "all", "any", "can", "must", "should",
    "well", "more", "than", "also", "other", "these", "those", "their",
    "they", "them", "over", "within", "across", "candidate",
    "candidates", "responsibilities", "requirements", "preferred", "plus",
    "about", "looking", "join", "company", "we", "us", "an", "as", "or",
    "in", "on", "at", "to", "of", "is", "be", "a",
}


# ---------------------------------------------------------------------------
# Priority scoring
# ---------------------------------------------------------------------------


@dataclass
class PriorityContext:
    """Derived priority signal used to order/emphasize suggestions."""

    match_score: float
    ats_score: float
    missing_high_priority: list[str]
    experience_gap: bool
    priority_level: str  # "critical" | "high" | "medium" | "low"

    @classmethod
    def from_inputs(
        cls, match: MatchBreakdown, ats: dict, gaps: dict
    ) -> "PriorityContext":
        missing = gaps.get("missing_skills", []) or []
        high_priority = [
            item["skill"]
            for item in missing
            if str(item.get("priority", "")).lower() in ("high", "critical")
        ]
        if not high_priority:
            high_priority = [item["skill"] for item in missing[:3]]

        experience_gap = match.experience_match < 60
        match_score = float(match.overall)
        ats_score = float(ats.get("score", 0))

        if match_score < 50 or ats_score < 50:
            level = "critical"
        elif match_score < 70 or ats_score < 70 or len(high_priority) >= 3:
            level = "high"
        elif match_score < 85:
            level = "medium"
        else:
            level = "low"

        return cls(match_score, ats_score, high_priority, experience_gap, level)


# ---------------------------------------------------------------------------
# Small in-memory TTL cache (no external deps)
# ---------------------------------------------------------------------------


class _TTLCache:
    def __init__(self, maxsize: int = 128, ttl_seconds: int = 3600) -> None:
        self._maxsize = maxsize
        self._ttl = ttl_seconds
        self._store: "OrderedDict[str, tuple[float, Any]]" = OrderedDict()

    def get(self, key: str) -> Optional[Any]:
        item = self._store.get(key)
        if item is None:
            return None
        timestamp, value = item
        if time.time() - timestamp > self._ttl:
            self._store.pop(key, None)
            return None
        self._store.move_to_end(key)
        return value

    def set(self, key: str, value: Any) -> None:
        self._store[key] = (time.time(), value)
        self._store.move_to_end(key)
        while len(self._store) > self._maxsize:
            self._store.popitem(last=False)


async def _with_retries(
    coro_factory: Callable[[], Coroutine[Any, Any, Any]],
    *,
    attempts: int = 2,
    timeout: float = 20.0,
    backoff: float = 1.5,
    label: str = "llm_call",
) -> Optional[Any]:
    """Run an async call with a timeout and bounded exponential backoff."""
    last_exc: Optional[BaseException] = None
    for attempt in range(1, attempts + 1):
        try:
            return await asyncio.wait_for(coro_factory(), timeout=timeout)
        except asyncio.TimeoutError as exc:
            last_exc = exc
            logger.warning("%s timed out (attempt %s/%s)", label, attempt, attempts)
        except Exception as exc:  # noqa: BLE001 - provider SDKs raise many types
            last_exc = exc
            logger.warning(
                "%s failed on attempt %s/%s: %s", label, attempt, attempts, exc
            )
        if attempt < attempts:
            await asyncio.sleep(backoff * attempt)
    logger.error("%s exhausted retries: %s", label, last_exc)
    return None


class LLMSuggestionEngine:
    """Generates resume-improvement suggestions.

    Public API (unchanged):
        async def generate(profile, job_description, match, ats, gaps) -> list[str]

    New public API:
        async def generate_categorized(profile, job_description, match, ats, gaps)
            -> dict[str, list[str]]
    """

    def __init__(
        self,
        *,
        cache_maxsize: int = 128,
        cache_ttl_seconds: int = 3600,
        request_timeout: float = 20.0,
        max_attempts: int = 2,
    ) -> None:
        self._cache = _TTLCache(maxsize=cache_maxsize, ttl_seconds=cache_ttl_seconds)
        self._timeout = request_timeout
        self._max_attempts = max_attempts

    # ------------------------------------------------------------------
    # Public API - unchanged signature/return type for backward compat
    # ------------------------------------------------------------------

    async def generate(
        self,
        profile: ResumeProfile,
        job_description: str,
        match: MatchBreakdown,
        ats: dict,
        gaps: dict,
    ) -> list[str]:
        try:
            categorized = await self.generate_categorized(
                profile, job_description, match, ats, gaps
            )
            return self._flatten_for_legacy(categorized)
        except Exception as exc:  # noqa: BLE001 - never crash analysis pipeline
            logger.exception("Suggestion generation failed; using deterministic fallback: %s", exc)
            priority = PriorityContext.from_inputs(match, ats, gaps)
            categorized = self._deterministic_categorized(
                profile, job_description, match, ats, gaps, priority
            )
            return self._flatten_for_legacy(self._normalize_categories(categorized))

    # ------------------------------------------------------------------
    # New public API - structured, category-wise suggestions
    # ------------------------------------------------------------------

    async def generate_categorized(
        self,
        profile: ResumeProfile,
        job_description: str,
        match: MatchBreakdown,
        ats: dict,
        gaps: dict,
    ) -> dict[str, list[str]]:
        priority = PriorityContext.from_inputs(match, ats, gaps)
        prompt = self._build_prompt(
            profile, job_description, match, ats, gaps, priority
        )

        cache_key = self._cache_key(prompt)
        cached = self._cache.get(cache_key)
        if cached is not None:
            logger.info("suggestion cache hit")
            return cached

        result: Optional[dict[str, list[str]]] = None
        try:
            result = await self._call_llm(prompt)
        except Exception as exc:  # noqa: BLE001 - provider errors must not bubble up
            logger.warning("LLM call raised unexpectedly; falling back: %s", exc)

        if result is None:
            logger.info("falling back to deterministic suggestions")
            result = self._deterministic_categorized(
                profile, job_description, match, ats, gaps, priority
            )

        result = self._normalize_categories(result)
        self._cache.set(cache_key, result)
        return result

    # ------------------------------------------------------------------
    # LLM orchestration
    # ------------------------------------------------------------------

    async def _call_llm(self, prompt: str) -> Optional[dict[str, list[str]]]:
        openai_key = os.getenv("OPENAI_API_KEY", "").strip()
        gemini_key = os.getenv("GEMINI_API_KEY", "").strip()

        if openai_key:
            raw = await _with_retries(
                lambda: self._call_openai(prompt),
                attempts=self._max_attempts,
                timeout=self._timeout,
                label="openai",
            )
            parsed = self._parse_llm_json(raw) if raw else None
            if parsed:
                logger.info("OpenAI suggestions generated successfully")
                return parsed

        if gemini_key:
            raw = await _with_retries(
                lambda: asyncio.to_thread(self._call_gemini, prompt),
                attempts=self._max_attempts,
                timeout=self._timeout,
                label="gemini",
            )
            parsed = self._parse_llm_json(raw) if raw else None
            if parsed:
                logger.info("Gemini suggestions generated successfully")
                return parsed

        if not openai_key and not gemini_key:
            logger.debug("No LLM API keys configured; skipping remote suggestion providers")

        return None

    async def _call_openai(self, prompt: str) -> str:
        from openai import AsyncOpenAI

        client = AsyncOpenAI()
        response = await client.chat.completions.create(
            model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
            messages=[
                {"role": "system", "content": self._system_prompt()},
                {"role": "user", "content": prompt},
            ],
            temperature=0.1,
            response_format={"type": "json_object"},
        )
        return response.choices[0].message.content or ""

    def _call_gemini(self, prompt: str) -> str:
        import google.generativeai as genai

        api_key = os.getenv("GEMINI_API_KEY", "").strip()
        if not api_key:
            raise ValueError("GEMINI_API_KEY is not configured")

        try:
            genai.configure(api_key=api_key)
            model = genai.GenerativeModel(
                os.getenv("GEMINI_MODEL", "gemini-1.5-flash"),
                system_instruction=self._system_prompt(),
            )
            response = model.generate_content(
                prompt,
                generation_config={
                    "temperature": 0.1,
                    "response_mime_type": "application/json",
                },
            )
            return response.text or ""
        except Exception as exc:
            message = str(exc).lower()
            if any(token in message for token in ("quota", "rate", "429", "resource exhausted")):
                logger.warning("Gemini quota/rate limit exceeded; falling back to deterministic suggestions")
            elif any(token in message for token in ("invalid", "api key", "401", "403", "permission")):
                logger.warning("Gemini API key invalid or unauthorized; falling back to deterministic suggestions")
            raise

    def _system_prompt(self) -> str:
        return (
            "You are a precise, recruiter-grade resume and career coach. "
            "You only use facts given to you in the user message - never invent "
            "skills, employers, numbers, or projects the candidate did not provide. "
            "You always respond with a single valid JSON object matching the "
            "requested schema, with no markdown fences and no commentary."
        )

    # ------------------------------------------------------------------
    # Prompt construction
    # ------------------------------------------------------------------

    def _build_prompt(
        self,
        profile: ResumeProfile,
        job_description: str,
        match: MatchBreakdown,
        ats: dict,
        gaps: dict,
        priority: PriorityContext,
    ) -> str:
        missing_skills = [item.get("skill") for item in gaps.get("missing_skills", [])]
        missing_keywords = sorted(self._keyword_gaps(profile, job_description))
        weak_projects = self._weak_projects(profile, job_description)

        return f"""
Analyze this candidate strictly against the job description below and return
suggestions to improve their resume and interview readiness.

CANDIDATE DATA (ground truth - do not invent anything beyond this):
Skills: {profile.skills.all}
Projects: {[p.model_dump() for p in profile.projects]}
Experience: {[e.model_dump() for e in profile.experience]}
Contact links present: linkedin={bool(profile.contact.linkedin)}, github={bool(profile.contact.github)}

SCORING SIGNALS:
Match score: {match.overall:.0f}/100
Match breakdown: {match.model_dump()}
ATS score: {ats.get('score', 0):.0f}/100
ATS breakdown: {ats.get('breakdown', {})}
Missing skills (from gap analysis): {missing_skills}
Missing JD keywords not present in resume: {missing_keywords}
Weak / thin projects detected: {weak_projects}
Overall priority level: {priority.priority_level} (high-priority missing skills: {priority.missing_high_priority})
Experience gap flagged: {priority.experience_gap}

JOB DESCRIPTION (truncated):
{job_description[:4000]}

Return ONE JSON object with EXACTLY these six keys, each a list of 2-5 short,
specific, non-generic strings (no markdown, no numbering, each item a single
sentence a recruiter would actually write):

{{
  "skills": [personalized recommendations for closing the specific missing skills above],
  "projects": [project ideas that target the missing skills/weak projects above, tied to this JD],
  "resume": [bullet rewrite guidance referencing this candidate's actual experience/projects, pushing for measurable outcomes],
  "ats": [fixes referencing the missing JD keywords and the ATS breakdown fields that scored low],
  "career": [certifications and learning resources relevant to the missing skills, plus a short-term roadmap],
  "interview": [likely interview questions/prep tips derived from this JD and this candidate's gaps]
}}

Rules:
- Only reference skills, projects, and experience actually listed above.
- Never fabricate metrics or achievements; instead instruct the candidate to
  add a specific real metric (e.g. "quantify X with a % or count").
- Be concise: each string under 30 words.
- No preamble, no markdown fences, JSON only.
"""

    # ------------------------------------------------------------------
    # Response parsing
    # ------------------------------------------------------------------

    def _parse_llm_json(self, raw: str) -> Optional[dict[str, list[str]]]:
        if not raw or not raw.strip():
            return None
        text = raw.strip()
        text = re.sub(r"^```(json)?", "", text.strip(), flags=re.IGNORECASE).strip()
        text = re.sub(r"```$", "", text.strip()).strip()
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            logger.warning("LLM response was not valid JSON; discarding")
            return None
        if not isinstance(data, dict):
            return None
        result: dict[str, list[str]] = {}
        for key in CATEGORY_KEYS:
            value = data.get(key, [])
            if isinstance(value, list):
                result[key] = [str(v).strip() for v in value if str(v).strip()]
            else:
                result[key] = []
        if not any(result.values()):
            return None
        return result

    def _normalize_categories(
        self, data: dict[str, list[str]]
    ) -> dict[str, list[str]]:
        return {key: data.get(key, [])[:5] for key in CATEGORY_KEYS}

    # ------------------------------------------------------------------
    # Deterministic fallback (used when no API key is set, or both
    # providers fail / time out / return unparsable output)
    # ------------------------------------------------------------------

    def _deterministic_categorized(
        self,
        profile: ResumeProfile,
        job_description: str,
        match: MatchBreakdown,
        ats: dict,
        gaps: dict,
        priority: PriorityContext,
    ) -> dict[str, list[str]]:
        missing = gaps.get("missing_skills", []) or []
        missing_names = [item.get("skill", "") for item in missing if item.get("skill")]
        breakdown = ats.get("breakdown", {}) or {}

        return {
            "skills": self._skills_suggestions(missing_names, priority),
            "projects": self._project_suggestions(missing_names, profile, job_description),
            "resume": self._resume_suggestions(profile, match),
            "ats": self._ats_suggestions(profile, job_description, breakdown),
            "career": self._career_suggestions(missing_names, priority),
            "interview": self._interview_suggestions(job_description, missing_names),
        }

    def _skills_suggestions(
        self, missing_names: list[str], priority: PriorityContext
    ) -> list[str]:
        suggestions = []
        if missing_names:
            top = ", ".join(missing_names[:4])
            suggestions.append(
                f"Close the gap on {top} — add evidence via a project, tool "
                "mention, or short freelance/side work, since these are the "
                "skills the JD weights most heavily."
            )
        if priority.experience_gap:
            suggestions.append(
                "Your experience depth is below what this role expects — take on "
                "a stretch task at your current job that mirrors this JD's core "
                "responsibilities, then document it."
            )
        for skill in priority.missing_high_priority[:2]:
            suggestions.append(
                f"'{skill}' looks like a must-have for this role and is absent "
                "from your profile — prioritize this over lower-impact skills."
            )
        if not suggestions:
            suggestions.append(
                "Your skill set already covers this role well — focus on "
                "depth (advanced features, scale, or edge cases) rather than "
                "breadth."
            )
        return suggestions[:5]

    def _project_suggestions(
        self, missing_names: list[str], profile: ResumeProfile, job_description: str
    ) -> list[str]:
        suggestions = []
        for skill in missing_names:
            idea = SKILL_PROJECT_IDEAS.get(skill.lower())
            if idea:
                suggestions.append(idea)
        for weak in self._weak_projects(profile, job_description):
            suggestions.append(
                f"Your project '{weak}' reads thin relative to this JD — add a "
                "problem statement, tech stack, your specific contribution, and "
                "a measurable result (latency, users, accuracy, cost saved)."
            )
        if not suggestions:
            suggestions.append(
                "Add one project that mirrors this JD's primary use case "
                "end-to-end, including deployment, to make the fit obvious."
            )
        return suggestions[:5]

    def _resume_suggestions(
        self, profile: ResumeProfile, match: MatchBreakdown
    ) -> list[str]:
        suggestions = []
        weak_bullets = 0
        for exp in profile.experience:
            bullets = getattr(exp, "bullets", None) or getattr(exp, "description", None)
            bullets_text = " ".join(bullets) if isinstance(bullets, list) else str(bullets or "")
            if bullets_text and not re.search(r"\d", bullets_text):
                weak_bullets += 1
        if weak_bullets:
            suggestions.append(
                f"{weak_bullets} experience entr{'y' if weak_bullets == 1 else 'ies'} "
                "have no numbers — rewrite with a measurable outcome, e.g. "
                "'reduced page load time by 35%' instead of 'improved performance'."
            )
        if match.project_match < 70:
            suggestions.append(
                "Lead each project bullet with the outcome, then the how: "
                "'Cut API latency 40% by adding a Redis cache layer' beats a "
                "tools-first description."
            )
        if not profile.contact.linkedin and not profile.contact.github:
            suggestions.append(
                "Add LinkedIn and GitHub links near your name so recruiters can "
                "verify your work without asking."
            )
        if not suggestions:
            suggestions.append(
                "Bullets already read as outcome-driven — tighten wording so "
                "each line fits on one visual line for faster scanning."
            )
        return suggestions[:5]

    def _ats_suggestions(
        self, profile: ResumeProfile, job_description: str, breakdown: dict
    ) -> list[str]:
        suggestions = []
        missing_keywords = sorted(self._keyword_gaps(profile, job_description))
        if missing_keywords:
            shown = ", ".join(missing_keywords[:6])
            suggestions.append(
                f"These JD keywords are missing from your resume: {shown} — "
                "add the ones you genuinely have experience with, in the "
                "skills and experience sections."
            )
        if breakdown.get("section_completeness", 100) < 80:
            suggestions.append(
                "Add any missing core sections (summary, skills, projects, "
                "experience, education) — ATS parsers penalize incomplete "
                "structure."
            )
        if breakdown.get("formatting", 100) < 80:
            suggestions.append(
                "Simplify formatting: avoid tables, text boxes, and multi-column "
                "layouts that ATS parsers often misread."
            )
        if not suggestions:
            suggestions.append(
                "ATS compatibility looks solid — just keep keyword usage "
                "natural rather than stuffed."
            )
        return suggestions[:5]

    def _career_suggestions(
        self, missing_names: list[str], priority: PriorityContext
    ) -> list[str]:
        suggestions = []
        for skill in missing_names:
            cert = SKILL_CERTIFICATIONS.get(skill.lower())
            resource = SKILL_RESOURCES.get(skill.lower())
            if cert:
                suggestions.append(f"Consider {cert} to formally validate {skill}.")
            elif resource:
                suggestions.append(f"Study {skill} next — start with: {resource}.")
        if priority.priority_level in ("critical", "high"):
            suggestions.append(
                "Given the current gap to this JD, treat this as a 4-6 week "
                "focused prep sprint before applying broadly to similar roles."
            )
        if not suggestions:
            suggestions.append(
                "You're close to this role's bar — focus on interview "
                "storytelling rather than new skills."
            )
        return suggestions[:5]

    def _interview_suggestions(
        self, job_description: str, missing_names: list[str]
    ) -> list[str]:
        suggestions = []
        keywords = sorted(self._extract_keywords(job_description))[:5]
        if keywords:
            suggestions.append(
                "Prepare a concrete story for each of these JD themes: "
                + ", ".join(keywords) + "."
            )
        if missing_names:
            suggestions.append(
                "Expect at least one question probing "
                + ", ".join(missing_names[:2])
                + " — be ready to explain how you'd ramp up quickly if it's a gap."
            )
        suggestions.append(
            "Prepare 2-3 STAR-format stories from your strongest project that "
            "map directly to this JD's top responsibilities."
        )
        suggestions.append(
            "Have 2-3 specific questions ready about the team's tooling or "
            "current challenges, drawn from the JD's stated responsibilities."
        )
        return suggestions[:5]

    # ------------------------------------------------------------------
    # Shared analysis helpers
    # ------------------------------------------------------------------

    def _extract_keywords(self, text: str, top_n: int = 40) -> set[str]:
        words = re.findall(r"[A-Za-z][A-Za-z0-9+.#/-]{1,}", text or "")
        counts: dict[str, int] = {}
        for word in words:
            lowered = word.lower()
            if lowered in _STOPWORDS or len(lowered) < 3:
                continue
            counts[lowered] = counts.get(lowered, 0) + 1
        ranked = sorted(counts.items(), key=lambda kv: -kv[1])
        return {word for word, _ in ranked[:top_n]}

    def _keyword_gaps(self, profile: ResumeProfile, job_description: str) -> set[str]:
        jd_keywords = self._extract_keywords(job_description)
        resume_terms = {s.lower() for s in profile.skills.all}
        resume_text = " ".join(profile.skills.all).lower()
        return {
            kw for kw in jd_keywords
            if kw not in resume_terms and kw not in resume_text
        }

    def _weak_projects(self, profile: ResumeProfile, job_description: str) -> list[str]:
        jd_keywords = self._extract_keywords(job_description)
        weak = []
        for project in profile.projects:
            description = getattr(project, "description", "") or ""
            name = getattr(project, "name", "Untitled project")
            has_metric = bool(re.search(r"\d", description))
            is_thin = len(description.split()) < 12
            overlaps_jd = any(kw in description.lower() for kw in jd_keywords)
            if is_thin or (not has_metric and not overlaps_jd):
                weak.append(name)
        return weak[:3]

    def _cache_key(self, prompt: str) -> str:
        return hashlib.sha256(prompt.encode("utf-8")).hexdigest()

    def _flatten_for_legacy(self, categorized: dict[str, list[str]]) -> list[str]:
        """Preserve the original `list[str]` contract of `generate()`.

        Interleaves the highest-value items across categories (rather than
        dumping one category first) so the legacy 5-7 item list still reads
        as a well-rounded set of recommendations, now tagged by category.
        """
        label_map = {
            "skills": "Skills", "projects": "Projects", "resume": "Resume",
            "ats": "ATS", "career": "Career", "interview": "Interview",
        }
        ordered = ["skills", "ats", "projects", "resume", "career", "interview"]
        flat: list[str] = []
        for category in ordered:
            items = categorized.get(category, [])
            if items:
                flat.append(f"[{label_map[category]}] {items[0]}")
        for category in ordered:
            for item in categorized.get(category, [])[1:]:
                if len(flat) >= 7:
                    break
                flat.append(f"[{label_map[category]}] {item}")
            if len(flat) >= 7:
                break
        if not flat:
            flat = [
                "Resume is well aligned. Fine tune bullets to mirror the job "
                "description and quantify impact."
            ]
        return flat[:7]