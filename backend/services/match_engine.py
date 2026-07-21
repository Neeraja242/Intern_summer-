import logging
import math
import os
import re
import unicodedata
from collections import Counter

from models.schemas import MatchBreakdown, ResumeProfile

logger = logging.getLogger(__name__)

_STOPWORDS = {
    "a", "an", "the", "and", "or", "but", "if", "then", "so", "of", "in",
    "on", "at", "for", "to", "with", "as", "by", "from", "is", "are", "was",
    "were", "be", "been", "being", "this", "that", "these", "those", "it",
    "its", "will", "would", "can", "could", "should", "may", "might",
    "must", "shall", "into", "about", "over", "under", "than", "we", "you",
    "your", "our", "their", "his", "her", "they", "he", "she", "i", "not",
    "etc", "eg", "ie", "per", "via", "also", "such", "any", "all", "both",
}

# Cap on characters fed to any single embedding / cosine call. Resumes and
# JDs occasionally come through as one giant unbroken blob (bad PDF
# extraction, pasted duplicate content); without a cap that both wastes
# transformer inference time and -- for very long inputs -- can silently
# truncate at the model's own token limit in a way we don't control.
_MAX_EMBED_CHARS = 4000

# ---------------------------------------------------------------------------
# Text normalization for messy extraction sources (ATS exports, OCR'd PDFs,
# multi-column resumes, Canva/Europass templates copy-pasted as plain text)
# ---------------------------------------------------------------------------
# Multi-column layouts and PDF-to-text extraction routinely produce: hyphen
# breaks at line-wraps ("soft-\nware"), ligature glyphs OCR turns into odd
# unicode ("ﬁnance"), bullet glyphs instead of "-", stray form-feed / control
# characters from page breaks, and runs of duplicated whitespace where two
# columns got interleaved. None of this is "content" -- left in, it corrupts
# tokenization (splits "software" into "soft" + "ware", a bullet glyph glued
# to the next word, etc.) and silently lowers legitimate overlap scores.
_LIGATURES = {
    "\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi",
    "\ufb04": "ffl", "\ufb05": "ft", "\ufb06": "st",
}
_BULLET_CHARS = "•◦▪▫●○‣∙·►▶➤➔→»§"
_HYPHEN_LINEBREAK_RE = re.compile(r"(\w)-\s*\n\s*(\w)")
_BULLET_RE = re.compile(f"[{re.escape(_BULLET_CHARS)}]")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_WHITESPACE_RUN_RE = re.compile(r"[ \t]{2,}")
_BLANKLINE_RUN_RE = re.compile(r"\n{3,}")


def _clean_extracted_text(text: str) -> str:
    """Normalize raw resume/JD text pulled from PDFs, OCR, or copy-pasted
    templates before any downstream parsing touches it. Idempotent and safe
    to call on already-clean text.
    """
    if not text:
        return ""
    for glyph, replacement in _LIGATURES.items():
        text = text.replace(glyph, replacement)
    # Fix hyphenation introduced purely by line-wrapping, e.g. a PDF that
    # wrapped "development" as "develop-\nment". Only collapses when both
    # sides are word characters, so a genuine hyphenated compound at a line
    # break ("full-\nstack") still collapses correctly to "full-stack"... but
    # note this intentionally also merges "full-stack" -> "fullstack" style
    # breaks the same way a reader would when the hyphen was purely visual;
    # canonicalize_text/tokenization is tolerant of either spelling.
    text = _HYPHEN_LINEBREAK_RE.sub(r"\1\2", text)
    text = unicodedata.normalize("NFKC", text)
    text = _CONTROL_CHARS_RE.sub(" ", text)
    text = _BULLET_RE.sub(" ", text)
    text = _WHITESPACE_RUN_RE.sub(" ", text)
    text = _BLANKLINE_RUN_RE.sub("\n\n", text)
    return text.strip()


# ---------------------------------------------------------------------------
# Synonym / equivalence normalization
# ---------------------------------------------------------------------------
# Full equivalence: resume text and JD text get these substituted to the same
# canonical token BEFORE any lexical/keyword comparison. This is what makes
# "React.js" in a resume match "React" in a JD -- without it they're two
# completely different tokens to a substring/set-overlap comparison, since
# the tokenizer keeps "." as part of a token (needed for "Node.js", "C++",
# etc.), so "react.js" and "react" never collide on their own.
EXACT_SYNONYMS: dict[str, str] = {
    "react.js": "react", "reactjs": "react", "react js": "react",
    "node.js": "node", "nodejs": "node", "node js": "node",
    "express.js": "express", "expressjs": "express", "express js": "express",
    "vue.js": "vue", "vuejs": "vue", "vue js": "vue",
    "next.js": "next", "nextjs": "next", "next js": "next",
    "nest.js": "nestjs", "nestjs": "nestjs",
    "angular.js": "angular", "angularjs": "angular",
    "rest api": "rest api", "restful api": "rest api",
    "restful apis": "rest api", "rest apis": "rest api",
    "restful": "rest api",
    "postgres": "postgresql",
    "mysql server": "mysql",
    "sql server": "sql server", "mssql": "sql server", "ms sql": "sql server",
    "js": "javascript",
    "ts": "typescript",
    "k8s": "kubernetes",
    "ci cd": "ci/cd", "ci/cd pipelines": "ci/cd", "continuous integration": "ci/cd",
    "continuous deployment": "ci/cd", "continuous delivery": "ci/cd",
    "ml": "machine learning",
    "dl": "deep learning",
    "nlp": "natural language processing",
    "cv": "computer vision",
    "ai": "artificial intelligence",
    "genai": "generative ai", "gen ai": "generative ai",
    "llm": "large language model", "llms": "large language model",
    "amazon web services": "aws",
    "microsoft azure": "azure",
    "google cloud platform": "google cloud",
    "gcp": "google cloud",
    "oop": "object oriented programming",
    "dsa": "data structures and algorithms",
    "html5": "html",
    "css3": "css",
    "golang": "go",
    "dotnet": ".net", "asp.net": ".net", "asp net": ".net",
    "c sharp": "c#", "csharp": "c#",
    "cpp": "c++",
    "ui ux": "ui/ux", "ui/ux design": "ui/ux",
    "oracle db": "oracle", "oracle database": "oracle",
    "rdbms": "relational database", "relational databases": "relational database",
    "power bi": "powerbi",
    "vs code": "visual studio code",
    "gh actions": "github actions",
    "rn": "react native", "react native": "react native",
    "tdd": "test driven development",
    "oop principles": "object oriented programming",
}

# Partial/soft equivalence: these are RELATED but not identical, so a match
# earns partial credit in `_boost` rather than being merged into one token.
# Symmetric by construction (each pair listed both ways). Weights reflect how
# strongly one substitutes for the other on a resume screen, not how similar
# the technologies are architecturally -- e.g. Docker and Kubernetes are
# adjacent skills a containerization-focused JD would still want to see some
# credit for, but they are not interchangeable the way git/github are.
RELATED_SKILLS: dict[str, dict[str, float]] = {
    "git": {"github": 0.6, "gitlab": 0.6, "bitbucket": 0.5},
    "github": {"git": 0.6, "gitlab": 0.4},
    "gitlab": {"git": 0.6, "github": 0.4},
    "authentication": {"authorization": 0.5, "oauth": 0.4},
    "authorization": {"authentication": 0.5, "oauth": 0.4},
    "oauth": {"authentication": 0.4, "authorization": 0.4},
    "mongodb": {"nosql": 0.4, "dynamodb": 0.25, "firebase": 0.2},
    "nosql": {"mongodb": 0.4, "dynamodb": 0.35, "cassandra": 0.35},
    "docker": {"kubernetes": 0.4},
    "kubernetes": {"docker": 0.4},
    "aws": {"azure": 0.3, "google cloud": 0.3},
    "azure": {"aws": 0.3, "google cloud": 0.3},
    "google cloud": {"aws": 0.3, "azure": 0.3},
    "tensorflow": {"pytorch": 0.4, "keras": 0.5},
    "pytorch": {"tensorflow": 0.4, "keras": 0.3},
    "rest api": {"graphql": 0.3, "grpc": 0.25},
    "graphql": {"rest api": 0.3},
    "ci/cd": {"jenkins": 0.4, "github actions": 0.4, "gitlab ci": 0.4},
    "jenkins": {"ci/cd": 0.5},
    "scrum": {"agile": 0.6, "kanban": 0.35},
    "agile": {"scrum": 0.6, "kanban": 0.3},
    "react": {"angular": 0.2, "vue": 0.2},
    "angular": {"react": 0.2, "vue": 0.2},
    "vue": {"react": 0.2, "angular": 0.2},
    "sql": {"mysql": 0.4, "postgresql": 0.4, "sql server": 0.4},
    "mysql": {"sql": 0.4, "postgresql": 0.3},
    "postgresql": {"sql": 0.4, "mysql": 0.3},
    "machine learning": {"deep learning": 0.5, "data science": 0.4},
    "deep learning": {"machine learning": 0.5, "artificial intelligence": 0.4},
}

# Longest-first so multi-word phrases match before a shorter substring of
# themselves could. Compiled once at import time, not per call. Each
# alternative is individually word-bounded (`(?<!\w)...(?!\w)`) rather than
# relying on one boundary around the whole alternation -- without this, short
# aliases like "ml" or "js" match *inside* unrelated words ("html" contains
# "ml", "objects" contains "js"), silently corrupting canonicalization with
# false substitutions on ordinary prose.
_SYNONYM_RE = re.compile(
    "|".join(
        rf"(?<!\w){re.escape(v)}(?!\w)"
        for v in sorted(EXACT_SYNONYMS, key=len, reverse=True)
    ),
    re.IGNORECASE,
)


def canonicalize_text(text: str) -> str:
    """Lowercase `text`, normalize extraction artifacts, and replace every
    known synonym phrase with its canonical form. Used everywhere before
    lexical/keyword comparison so equivalent technology names line up as the
    same token.
    """
    if not text:
        return ""
    cleaned = _clean_extracted_text(text)
    lowered = cleaned.lower()
    return _SYNONYM_RE.sub(lambda m: EXACT_SYNONYMS[m.group(0).lower()], lowered)


# ---------------------------------------------------------------------------
# Required vs. preferred vs. responsibility JD zone classification
# ---------------------------------------------------------------------------
# NOTE: this mirrors the zone classifier in gap_analyzer.py (same header
# patterns, same negation handling) so a JD is read the same way by both the
# match score and the gap analysis. It's intentionally duplicated in a small,
# self-contained form here rather than importing GapAnalyzer, since that
# class requires a SkillExtractor dependency MatchEngine doesn't have and
# doesn't otherwise need -- pulling it in would add a cross-module
# dependency for a dozen lines of regex. If the two ever need to guarantee
# byte-for-byte identical behavior, this logic is the right candidate to
# extract into a small shared `jd_zones.py` utility.
_REQUIRED_PHRASES = (
    r"requirements?|must[\s-]?haves?|minimum qualifications?|required skills?|"
    r"required qualifications?|what you.?ll need|who you are|"
    r"basic qualifications?|qualifications?|eligibility criteria|"
    r"skills required|technical requirements|you have"
)
_PREFERRED_PHRASES = (
    r"nice[\s-]?to[\s-]?haves?|preferred|preferred qualifications?|"
    r"bonus( points)?|good to haves?|desirable|pluses?|additional skills?|"
    r"other skills?|added advantage"
)
_RESPONSIBILITY_PHRASES = (
    r"responsibilit(?:y|ies)|key responsibilit(?:y|ies)|"
    r"roles? and responsibilit(?:y|ies)|what you.?ll do|duties|"
    r"job responsibilit(?:y|ies)|your role|day[\s-]?to[\s-]?day"
)

# Header-only lines: the entire line (after stripping bullets/whitespace) is
# just the section title, optionally with a trailing colon, e.g. "Requirements"
# or "Requirements:" on its own line with bullets following on later lines.
_REQUIRED_HEADER_ONLY = re.compile(rf"^(?:{_REQUIRED_PHRASES})\s*:?\s*$", re.I)
_PREFERRED_HEADER_ONLY = re.compile(rf"^(?:{_PREFERRED_PHRASES})\s*:?\s*$", re.I)
_RESPONSIBILITY_HEADER_ONLY = re.compile(rf"^(?:{_RESPONSIBILITY_PHRASES})\s*:?\s*$", re.I)

# Inline headers: "Requirements: 5+ years of Python" on a single line. This
# requires an explicit colon (unlike the header-only case) so an ordinary
# bullet that merely *starts* with one of these words -- e.g. "Requirements
# gathering and stakeholder interviews" -- is never mistaken for a section
# header and doesn't hijack the zone for every line that follows it.
_REQUIRED_HEADER_INLINE = re.compile(rf"^(?:{_REQUIRED_PHRASES})\s*:\s*(.+)$", re.I)
_PREFERRED_HEADER_INLINE = re.compile(rf"^(?:{_PREFERRED_PHRASES})\s*:\s*(.+)$", re.I)
_RESPONSIBILITY_HEADER_INLINE = re.compile(rf"^(?:{_RESPONSIBILITY_PHRASES})\s*:\s*(.+)$", re.I)

_GENERIC_HEADER_ONLY = re.compile(r"^.{1,40}:\s*$")
_LEADING_BULLET_RE = re.compile(r"^[\-\*\u2022\u25CF\u25E6\u25AA\d.)\s]+")

_REQUIRED_INLINE = re.compile(r"\b(required|must have|mandatory|essential|strong proficiency)\b", re.I)
_PREFERRED_INLINE = re.compile(r"\b(preferred|nice to have|bonus|a plus|good to have|desirable)\b", re.I)
_NEGATION_BEFORE = re.compile(r"\b(not|n't|no longer|without|isn't|aren't|wasn't)\s+\w*\s*$", re.I)

# Zone weights: how strongly a keyword hit counts depending on which part of
# the JD it was found in. Required-zone hits carry the most weight since an
# exact match on a "must-have" is the single strongest signal an ATS-style
# screen can use. Preferred-zone weight is pulled below 1.0 (not left at
# parity with "unlabeled JD text") so the gap between "candidate covers what
# this role actually requires" and "candidate covers what would merely be
# nice to have" stays visible in the score instead of collapsing together.
_REQUIRED_WEIGHT = 1.75
_RESPONSIBILITY_WEIGHT = 1.15
_PREFERRED_WEIGHT = 0.9
_OTHER_WEIGHT = 0.8  # term appears in the JD, just not inside a labeled zone
_ZONE_WEIGHTS = {
    "required": _REQUIRED_WEIGHT,
    "responsibility": _RESPONSIBILITY_WEIGHT,
    "preferred": _PREFERRED_WEIGHT,
    "neutral": _OTHER_WEIGHT,
}


def _has_signal(line: str, pattern: re.Pattern) -> bool:
    for match in pattern.finditer(line):
        if not _NEGATION_BEFORE.search(line[: match.start()]):
            return True
    return False


def _strip_leading_bullet(line: str) -> str:
    """Strip bullet glyphs/numbering ("- ", "1. ", "•") that survive the
    earlier text cleanup pass so header regexes anchored at line-start still
    fire on bulleted section titles like "- Requirements:".
    """
    return _LEADING_BULLET_RE.sub("", line, count=1).strip()


def _classify_jd_zones(jd: str) -> list[tuple[str, str]]:
    """Return [(canonicalized_line, zone), ...] where zone is "required",
    "preferred", "responsibility", or "neutral". A zone persists across lines
    once a section header sets it (real JDs put several unlabeled bullets
    under one "Requirements:" heading, not one keyword per bullet), and
    resets on any other header so it doesn't leak into an unrelated section.
    """
    jd = _clean_extracted_text(jd)
    zone = "neutral"
    tagged: list[tuple[str, str]] = []
    for raw_line in jd.splitlines():
        stripped = _strip_leading_bullet(raw_line)
        if not stripped:
            continue

        if _REQUIRED_HEADER_ONLY.match(stripped):
            zone = "required"
            continue
        if _PREFERRED_HEADER_ONLY.match(stripped):
            zone = "preferred"
            continue
        if _RESPONSIBILITY_HEADER_ONLY.match(stripped):
            zone = "responsibility"
            continue

        m = _REQUIRED_HEADER_INLINE.match(stripped)
        if m:
            zone = "required"
            tagged.append((canonicalize_text(m.group(1)), zone))
            continue
        m = _PREFERRED_HEADER_INLINE.match(stripped)
        if m:
            zone = "preferred"
            tagged.append((canonicalize_text(m.group(1)), zone))
            continue
        m = _RESPONSIBILITY_HEADER_INLINE.match(stripped)
        if m:
            zone = "responsibility"
            tagged.append((canonicalize_text(m.group(1)), zone))
            continue

        if _GENERIC_HEADER_ONLY.match(stripped):
            zone = "neutral"
            continue

        line_zone = zone
        if line_zone == "neutral":
            if _has_signal(stripped, _REQUIRED_INLINE):
                line_zone = "required"
            elif _has_signal(stripped, _PREFERRED_INLINE):
                line_zone = "preferred"
        tagged.append((canonicalize_text(stripped), line_zone))
    return tagged


# ---------------------------------------------------------------------------
# Degree level / field normalization (education matching)
# ---------------------------------------------------------------------------
_DEGREE_LEVELS: list[tuple[str, set[str]]] = [
    ("doctorate", {"phd", "ph.d", "dphil", "doctor of philosophy", "doctorate"}),
    ("master", {
        "m.tech", "mtech", "m.e", "me", "master of technology", "master of engineering",
        "m.sc", "msc", "master of science", "mba", "master of business administration",
        "mca", "m.com", "mcom", "master of arts", "m.a", "ms", "m.s",
        "master's", "masters", "pgdm", "post graduate diploma",
    }),
    ("bachelor", {
        "b.tech", "btech", "b.e", "be", "bachelor of technology", "bachelor of engineering",
        "b.sc", "bsc", "bachelor of science", "b.a", "ba", "bachelor of arts",
        "bca", "b.com", "bcom", "bachelor of business administration", "bba",
        "bachelor's", "bachelors", "undergraduate degree",
    }),
    ("diploma", {"diploma", "associate degree", "associate's degree", "polytechnic"}),
    ("high_school", {
        "high school", "higher secondary", "senior secondary", "hsc", "12th",
        "intermediate", "pre-university",
    }),
]
_LEVEL_RANK = {"high_school": 0, "diploma": 1, "bachelor": 2, "master": 3, "doctorate": 4}

_FIELD_GROUPS: dict[str, set[str]] = {
    "computer_science": {
        "computer science", "information technology", "software engineering",
        "computer engineering", "information science", "computer applications",
        "software development", "computer science and engineering", "cse",
        "comp sci", "computer sciences",
    },
    "information_systems": {
        "information systems", "management information systems", "computer systems",
    },
    "data_science": {
        "data science", "artificial intelligence", "machine learning",
        "data analytics", "big data",
    },
    "electronics": {
        "electronics", "electronics and communication", "ece",
        "telecommunications", "instrumentation",
    },
    "electrical": {"electrical", "electrical engineering", "eee", "power engineering"},
    "mechanical": {"mechanical", "mechanical engineering", "mechatronics"},
    "civil": {"civil", "civil engineering", "structural engineering"},
    "chemical": {"chemical", "chemical engineering", "petrochemical engineering"},
    "biotechnology": {"biotechnology", "bioinformatics", "biomedical engineering"},
    "mathematics_statistics": {"mathematics", "statistics", "applied mathematics"},
    "business": {
        "business administration", "management", "commerce", "business",
        "finance", "marketing", "economics",
    },
    "arts_humanities": {
        "arts", "humanities", "literature", "psychology", "sociology",
        "journalism", "communications",
    },
}

# Cross-field partial credit for closely adjacent disciplines. Symmetric by
# construction. A candidate whose field doesn't exactly match the JD's field
# should not score the same as one from a wholly unrelated field -- an
# Electronics grad applying to a Computer Science-titled role is a much
# stronger fit than a Business grad would be for the same posting.
RELATED_FIELDS: dict[str, dict[str, float]] = {
    "computer_science": {"information_systems": 0.7, "data_science": 0.7, "electronics": 0.35, "mathematics_statistics": 0.4},
    "information_systems": {"computer_science": 0.7, "business": 0.3, "data_science": 0.4},
    "data_science": {"computer_science": 0.7, "mathematics_statistics": 0.6, "information_systems": 0.4},
    "electronics": {"electrical": 0.6, "computer_science": 0.35, "mechanical": 0.2},
    "electrical": {"electronics": 0.6, "mechanical": 0.25},
    "mechanical": {"electrical": 0.25, "civil": 0.2, "chemical": 0.2},
    "civil": {"mechanical": 0.2},
    "chemical": {"mechanical": 0.2, "biotechnology": 0.3},
    "biotechnology": {"chemical": 0.3, "data_science": 0.2},
    "mathematics_statistics": {"data_science": 0.6, "computer_science": 0.4},
    "business": {"information_systems": 0.3, "arts_humanities": 0.15},
    "arts_humanities": {"business": 0.15},
}


def _detect_level(text: str) -> str | None:
    best_level = None
    for level, phrases in _DEGREE_LEVELS:
        if any(re.search(rf"(?<!\w){re.escape(p)}(?!\w)", text) for p in phrases):
            if best_level is None or _LEVEL_RANK[level] > _LEVEL_RANK[best_level]:
                best_level = level
    return best_level


def _detect_fields(text: str) -> set[str]:
    found = set()
    for field, phrases in _FIELD_GROUPS.items():
        if any(re.search(rf"(?<!\w){re.escape(p)}(?!\w)", text) for p in phrases):
            found.add(field)
    return found


# Per-category weight split for the semantic/lexical/boost blend. Skills and
# projects lean on the deterministic boost signal more heavily than
# experience/achievements: a resume's skill list and a JD's keyword-dense
# requirements are short, enumerable, and *should* be compared by exact/
# synonym term overlap wherever possible. Sentence-embedding cosine
# similarity between two short keyword lists is a genuinely weak signal --
# it typically sits in a compressed 0.3-0.6 range even for a strong match,
# because embeddings are tuned for sentence-level *meaning*, not keyword
# checklists -- so leaning on it as 70% of the score (the old weighting)
# systematically under-scored resumes that were, in fact, a strong match.
#
# Boost caps were raised across the board (skill/project/experience) and a
# non-zero boost cap was introduced for achievements (see
# `_ACHIEVEMENT_BONUS_RE` / `_achievement_bonus`) so that concrete, verifiable
# signals -- exact required-skill hits, demonstrated on-the-job tech, and
# hackathon/open-source recognition -- can actually lift a genuinely strong
# resume into the 80-90 range production ATS tools target, rather than being
# diluted by keyword-list-vs-JD embedding similarity, which is structurally
# incapable of exceeding ~0.6-0.7 even for a perfect match.
CATEGORY_WEIGHTS = {
    "skill": (32, 15, 53),        # semantic, lexical, boost-cap
    "project": (38, 20, 42),
    "experience": (38, 20, 42),
    "achievement": (55, 15, 30),
}


class MatchEngine:
    def __init__(self) -> None:
        self.model = None
        self._model_load_attempted = False

    def score(self, profile: ResumeProfile, job_description: str) -> MatchBreakdown:
        job_description = _clean_extracted_text(job_description)
        jd_canonical = canonicalize_text(job_description)
        zones = _classify_jd_zones(job_description)

        skill_text = " ".join(profile.skills.all)
        project_text = self._project_text(profile)
        experience_text = self._experience_text(profile)
        education_text = self._education_text(profile)
        achievement_text = " ".join(profile.achievements)

        # The job description is identical across all five category
        # comparisons, so it's embedded once and every source text is
        # embedded in a single batched `model.encode()` call rather than
        # re-encoding the JD from scratch (up to 5x) per score() call.
        source_texts = {
            "skill": skill_text,
            "project": project_text,
            "experience": experience_text,
            "education": education_text,
            "achievement": achievement_text,
        }
        semantic_scores = self._batch_semantic_similarity(source_texts, job_description)

        skill = self._calibrate(self._skill_score(profile, jd_canonical, zones, semantic_scores["skill"]))
        project = self._calibrate(self._project_score(profile, jd_canonical, zones, semantic_scores["project"]))
        experience = self._calibrate(self._experience_score(profile, jd_canonical, zones, semantic_scores["experience"]))
        education = self._calibrate(self._education_score(profile.education, job_description, semantic_scores["education"]))
        achievement = self._calibrate(self._achievement_score(achievement_text, jd_canonical, job_description, semantic_scores["achievement"]))

        overall = (
            0.30 * skill
            + 0.25 * project
            + 0.25 * experience
            + 0.10 * education
            + 0.10 * achievement
        )
        return MatchBreakdown(
            skill_match=skill,
            project_match=project,
            experience_match=experience,
            education_match=education,
            achievement_match=achievement,
            overall=overall,
        )

    # ------------------------------------------------------------------
    # Score calibration
    # ------------------------------------------------------------------
    def _calibrate(self, raw: float) -> float:
        """Map the raw 0-100 blended score onto a realistic ATS-comparable
        scale.

        The raw score is intentionally generous in the underlying category
        scorers (high boost caps, demonstrated-skill detection, etc.), so
        calibration here is about *shape*, not further suppression: weak
        matches stay clearly weak, mediocre matches stay in the middle, and
        a genuinely excellent match -- strong required-skill coverage,
        relevant projects, demonstrated experience -- lands in the 80-90
        band production ATS/recruiter tooling uses for "strong candidate",
        rather than being compressed down into the 50-60s.

        - 0-50 (weak/partial matches): left close to raw, mild compression.
        - 50-80 (solid, typical matches): stretched close to 1:1 so this
          band -- where most real resumes land -- stays discriminative.
        - 80-100 (excellent matches): still compressed, but gently, so
          "perfect keyword echo" doesn't casually hit 100 while a genuinely
          exceptional, near-total fit can still reach the high 80s/low 90s.
        """
        raw = max(0.0, min(100.0, raw))
        if raw <= 50.0:
            return raw * 0.9
        if raw <= 80.0:
            return 45.0 + (raw - 50.0) * 1.0
        return 75.0 + (raw - 80.0) * 0.75

    # ------------------------------------------------------------------
    # Category-specific scorers
    # ------------------------------------------------------------------
    # Each category is compared using logic suited to what that section
    # actually contains, instead of running the same generic text-similarity
    # formula on every category's concatenated text.

    def _semantic_guard(self, semantic: float, lexical: float, has_terms: bool) -> float:
        """Dampen the semantic component when there is no supporting lexical
        overlap at all. Embedding similarity between two short, differently
        -worded texts can land deceptively high on generic professional
        language alone ("built scalable solutions", "worked in a team")
        even when nothing concrete actually overlaps with the JD -- that's
        a false-positive pattern this guard targets. It only fires when
        there was actual text to compare (`has_terms`) and lexical overlap
        came back essentially zero; a real but sparse keyword list (e.g. a
        short, on-target skills section) still passes through untouched
        since it earns its score via the boost term instead.
        """
        if has_terms and lexical <= 0.02:
            return semantic * 0.6
        return semantic

    def _skill_score(self, profile: ResumeProfile, jd_canonical: str, zones: list, semantic: float) -> float:
        skills = [s for s in profile.skills.all if s]
        if not skills:
            return max(0.0, min(100.0, semantic * 100))
        semantic_w, lexical_w, boost_cap = CATEGORY_WEIGHTS["skill"]
        boost = self._boost(skills, jd_canonical, zones, cap=boost_cap)
        lexical = self._lexical_overlap(canonicalize_text(" ".join(skills)), jd_canonical)
        # No guard applied here: a skills section is a term list, not prose,
        # so low lexical overlap combined with a real boost hit (synonym/
        # related-skill match) is expected and legitimate, not a false
        # positive -- the guard is reserved for prose sections below.
        return max(0.0, min(100.0, semantic * semantic_w + lexical * lexical_w + boost))

    # Frontend/backend technology families used to detect a genuinely
    # full-stack project (as opposed to a project that merely lists many
    # technologies from one side of the stack). Kept intentionally small
    # and canonical-form-only -- these are matched against terms already
    # run through `canonicalize_text`, so aliases like "React.js" or
    # "Node.js" have already collapsed to "react" / "node" by this point.
    _FRONTEND_TECH = {
        "react", "angular", "vue", "html", "css", "javascript", "typescript",
        "next", "redux", "tailwind", "bootstrap", "jquery",
    }
    _BACKEND_TECH = {
        "node", "express", "django", "flask", "spring", "rails", "fastapi",
        "nestjs", "php", "laravel", ".net", "c#", "go", "ruby",
    }

    def _fullstack_bonus(self, technologies: list[str]) -> float:
        """Small bonus when a single project's tech list spans both the
        frontend and backend, since a resume showing genuine end-to-end
        ownership of a project is a stronger signal for most engineering
        roles than the same skills spread thinly across separate projects.
        """
        canonical = {canonicalize_text(t).strip() for t in technologies if t}
        has_frontend = any(t in self._FRONTEND_TECH for t in canonical)
        has_backend = any(t in self._BACKEND_TECH for t in canonical)
        return 6.0 if (has_frontend and has_backend) else 0.0

    # Project "domain" families -- what the project is *about*, independent
    # of what it's built with. A JD for a fintech role and a resume project
    # description both mentioning "payments"/"transactions" is a relevant
    # signal that pure technology-keyword overlap won't catch (the project
    # might be built in the exact same stack as a completely unrelated JD).
    # Mirrors the education field-family pattern: small, curated groups
    # rather than an open-ended classifier.
    _PROJECT_DOMAINS: dict[str, set[str]] = {
        "e_commerce": {"e-commerce", "ecommerce", "online store", "shopping cart", "marketplace", "checkout"},
        "fintech": {"fintech", "payment", "payments", "banking", "transaction", "wallet", "invoic"},
        "healthcare": {"healthcare", "medical", "hospital", "patient", "clinical", "telemedicine"},
        "social": {"social media", "social network", "chat app", "messaging app", "feed", "newsfeed"},
        "edtech": {"e-learning", "elearning", "lms", "learning management", "education platform", "online course"},
        "productivity": {"task management", "project management tool", "productivity app", "to-do", "todo app"},
        "logistics": {"logistics", "supply chain", "delivery tracking", "fleet management", "inventory management"},
        "analytics": {"dashboard", "analytics platform", "data visualization", "reporting tool", "bi tool"},
        "iot": {"iot", "internet of things", "embedded system", "sensor data"},
        "content": {"cms", "content management", "blog platform", "publishing platform"},
    }

    def _detect_domains(self, text: str) -> set[str]:
        canonical = canonicalize_text(text)
        return {
            domain for domain, phrases in self._PROJECT_DOMAINS.items()
            if any(re.search(rf"(?<!\w){re.escape(p)}", canonical) for p in phrases)
        }

    _API_INTEGRATION_RE = re.compile(
        r"\brest(?:ful)? api\b|\bgraphql\b|\bthird[\s-]?party api\b|\bapi integration\b|"
        r"\bwebhook\b|\bintegrat(?:ed|ion)\b.{0,20}\bapi\b|\bpayment gateway\b|"
        r"\boauth\b|\bsdk\b|\bmicroservice\b",
        re.I,
    )

    def _integration_bonus(self, description: str) -> float:
        """Small bonus for projects that describe real integration work --
        consuming or exposing an API, wiring up a payment gateway, OAuth,
        microservices -- since that's a concrete, in-demand engineering
        signal distinct from just naming a technology in a skills list.
        """
        if not description:
            return 0.0
        hits = len(self._API_INTEGRATION_RE.findall(description))
        return min(5.0, hits * 2.5)

    def _project_score(self, profile: ResumeProfile, jd_canonical: str, zones: list, semantic: float) -> float:
        """Score each project independently, then combine the strongest
        project with the average across all of them. Concatenating every
        project's text into one blob (the old approach) dilutes a single
        highly relevant project with several unrelated ones; a candidate
        with one project that's a near-perfect fit for the role deserves
        credit for that even if their other projects are unrelated.

        A candidate with *several* independently relevant projects is also
        a stronger signal than one with only a single relevant project --
        it shows the overlap wasn't a one-off -- so a small multi-project
        bonus is added based on how many projects clear a "relevant" bar,
        on top of the best/average blend.
        """
        projects = profile.projects
        if not projects:
            return 0.0
        semantic_w, lexical_w, boost_cap = CATEGORY_WEIGHTS["project"]
        jd_domains = self._detect_domains(jd_canonical)

        per_project_scores = []
        for project in projects:
            tech_terms = [t for t in project.technologies if t]
            tech_boost = self._boost(tech_terms, jd_canonical, zones, cap=boost_cap)
            desc_lexical = self._lexical_overlap(canonicalize_text(project.description or ""), jd_canonical)
            name_lexical = self._lexical_overlap(canonicalize_text(project.name or ""), jd_canonical)
            impact = self._impact_bonus(project.description or "")
            fullstack = self._fullstack_bonus(tech_terms)
            integration = self._integration_bonus(project.description or "")
            project_domains = self._detect_domains(" ".join([project.name or "", project.description or ""]))
            domain_bonus = 5.0 if (jd_domains and (project_domains & jd_domains)) else 0.0
            raw = (
                tech_boost
                + desc_lexical * lexical_w * 0.8
                + name_lexical * lexical_w * 0.2
                + impact
                + fullstack
                + integration
                + domain_bonus
            )
            per_project_scores.append(max(0.0, min(100.0, raw)))

        best = max(per_project_scores)
        avg = sum(per_project_scores) / len(per_project_scores)

        # Reward breadth: every additional project beyond the first that
        # clears a "clearly relevant to this JD" bar adds a small bonus,
        # capped so a long list of marginally-related projects can't stack
        # up to outweigh actual quality of fit.
        relevant_count = sum(1 for s in per_project_scores if s >= 55.0)
        multi_project_bonus = min(10.0, max(0, relevant_count - 1) * 5.0)

        combined = 0.7 * best + 0.3 * avg + multi_project_bonus
        best_desc_lexical = self._lexical_overlap(canonicalize_text(self._project_text(profile)), jd_canonical)
        guarded_semantic = self._semantic_guard(semantic, best_desc_lexical, has_terms=bool(self._project_text(profile).strip()))
        return max(0.0, min(100.0, guarded_semantic * semantic_w + combined))

    _IMPACT_RE = re.compile(
        r"\d+%|\bincreased\b|\bimproved\b|\breduced\b|\boptimi[sz]ed\b|\bautomated\b|"
        r"\bled\b|\bmentored\b|\bshipped\b|\blaunched\b|\bscaled\b|\bdeployed\b|"
        r"\bmillion\b|\bthousand\b|\busers?\b.{0,15}\d",
        re.I,
    )

    def _impact_bonus(self, description: str) -> float:
        """Small bonus for projects described with concrete, quantified
        outcomes rather than a bare feature list -- a resume-screening
        signal that's meaningful independent of keyword overlap with any
        particular JD, capped so it can meaningfully reward a genuinely
        well-articulated, high-impact project without dominating the score.
        """
        if not description:
            return 0.0
        hits = len(self._IMPACT_RE.findall(description))
        return min(7.0, hits * 2.0)

    def _experience_score(self, profile: ResumeProfile, jd_canonical: str, zones: list, semantic: float) -> float:
        items = profile.experience
        if not items:
            return 0.0
        semantic_w, lexical_w, boost_cap = CATEGORY_WEIGHTS["experience"]
        responsibilities_text = " ".join(" ".join(item.responsibilities) for item in items)
        role_terms = [item.role for item in items if item.role]

        # Skills the candidate lists AND actually mentions using them in a
        # job responsibility -- "skills demonstrated in context" is a
        # stronger, more specific signal than the flat resume-wide skill list.
        responsibilities_lower = canonicalize_text(responsibilities_text)
        demonstrated_skills = [
            skill for skill in profile.skills.all
            if re.search(rf"(?<!\w){re.escape(canonicalize_text(skill).strip())}(?!\w)", responsibilities_lower)
        ]

        tech_boost = self._boost(demonstrated_skills, jd_canonical, zones, cap=boost_cap * 0.6)
        role_boost = self._boost(role_terms, jd_canonical, zones, cap=boost_cap * 0.4)
        responsibilities_lexical = self._lexical_overlap(canonicalize_text(responsibilities_text), jd_canonical)
        guarded_semantic = self._semantic_guard(
            semantic, responsibilities_lexical, has_terms=bool(responsibilities_text.strip())
        )
        return max(
            0.0,
            min(100.0, guarded_semantic * semantic_w + responsibilities_lexical * lexical_w + tech_boost + role_boost),
        )

    def _education_score(self, items: list, jd_text: str, semantic: float) -> float:
        """Degree-level and field-family comparison instead of strict text
        matching, so "B.Tech" satisfies a JD asking for "Bachelor's degree",
        and "Information Technology" satisfies a JD asking for "Computer
        Science" (both grouped under the same field family) -- neither of
        which a plain string/embedding comparison reliably captures, since
        degree phrasing varies far more than it varies in meaning. Adjacent
        (but not identical) fields, e.g. Electronics for a Computer Science
        ask, earn partial credit via `RELATED_FIELDS` rather than being
        treated the same as a wholly unrelated degree.
        """
        if not items:
            return 0.0
        jd_lower = canonicalize_text(jd_text)
        jd_level = _detect_level(jd_lower)
        jd_fields = _detect_fields(jd_lower)

        best_heuristic = 0.0
        for item in items:
            text = canonicalize_text(" ".join(filter(None, [item.degree, item.minor_degree])))
            level = _detect_level(text)
            fields = _detect_fields(text)

            candidate_score = 30.0  # baseline: has *a* recorded degree at all
            if jd_level:
                if level and _LEVEL_RANK.get(level, 0) >= _LEVEL_RANK.get(jd_level, 0):
                    candidate_score += 40.0
                elif level:
                    candidate_score += 15.0  # has a degree, just not the required level
            else:
                candidate_score += 25.0  # JD doesn't specify a level

            if jd_fields:
                if fields & jd_fields:
                    candidate_score += 30.0
                elif fields:
                    relatedness = max(
                        (RELATED_FIELDS.get(f, {}).get(jf, 0.0) for f in fields for jf in jd_fields),
                        default=0.0,
                    )
                    candidate_score += 10.0 + 20.0 * relatedness
            else:
                candidate_score += 20.0  # JD doesn't specify a field

            best_heuristic = max(best_heuristic, candidate_score)

        # Blended mostly toward the heuristic (it's a much more reliable
        # signal for this specific category than embeddings/keyword overlap
        # on typically-sparse education text), with a light semantic
        # component so free-text nuance isn't fully ignored.
        return max(0.0, min(100.0, 0.75 * best_heuristic + 0.25 * (semantic * 100)))

    # ------------------------------------------------------------------
    # Achievement scoring (hackathons, open-source, publications, awards)
    # ------------------------------------------------------------------
    # Recognized, verifiable achievements -- winning or placing in a
    # hackathon, sustained open-source contribution, a publication or
    # patent, a competitive-programming rank -- are a strong, low-noise
    # signal that's independent of whether the achievement text happens to
    # share vocabulary with this specific JD. Previously achievements were
    # scored almost entirely on semantic similarity to the JD (80/20/0
    # split), which under-rewarded a resume that, say, lists "Winner,
    # Smart India Hackathon 2023" against a JD that never uses the word
    # "hackathon" at all.
    _ACHIEVEMENT_BONUS_RE = re.compile(
        r"\bhackathon\b|\bopen[\s-]?source\b|\boss\b|\bpatent(?:ed)?\b|"
        r"\bpublish(?:ed)?\b|\bpublication\b|\bpaper\b|\bwinner\b|\bwon\b|"
        r"\bfinalist\b|\baward(?:ed)?\b|\bscholarship\b|\bcontribut(?:ed|ion|or)\b|"
        r"\bkaggle\b|\bcompetitive programming\b|\brank(?:ed)?\s*\d|\btop\s*\d+%?\b|"
        r"\b1st\b|\b2nd\b|\b3rd\b|\bfirst place\b|\bsecond place\b|\bthird place\b",
        re.I,
    )

    def _achievement_bonus(self, text: str) -> float:
        if not text:
            return 0.0
        hits = len(self._ACHIEVEMENT_BONUS_RE.findall(text))
        return min(30.0, hits * 8.0)

    def _achievement_score(self, achievement_text: str, jd_canonical: str, jd_text: str, semantic: float) -> float:
        if not achievement_text.strip():
            return 0.0
        semantic_w, lexical_w, boost_cap = CATEGORY_WEIGHTS["achievement"]
        lexical = self._lexical_overlap(canonicalize_text(achievement_text), jd_canonical)
        bonus = min(boost_cap, self._achievement_bonus(achievement_text))
        # No semantic guard here: achievement credit is meant to be earned
        # largely independent of JD wording overlap (a hackathon win is a
        # hackathon win regardless of whether the JD happens to say
        # "hackathon"), so dampening semantic on low lexical overlap would
        # undercut the exact signal this category is designed to reward.
        return max(0.0, min(100.0, semantic * semantic_w + lexical * lexical_w + bonus))

    # ------------------------------------------------------------------
    # Generic fallback scorer (used for direct/manual calls -- kept for
    # compatibility with any external caller that invokes it directly with
    # just a source/jd pair).
    # ------------------------------------------------------------------
    def _hybrid_score(
        self,
        source: str,
        jd: str,
        semantic: float | None = None,
        boost_terms: list[str] | None = None,
        zones: list | None = None,
        weights: tuple[float, float, float] = (70, 20, 10),
    ) -> float:
        if not source.strip() or not jd.strip():
            return 0.0
        if semantic is None:
            semantic = self._semantic_similarity(source, jd)

        jd_canonical = canonicalize_text(jd)
        semantic_w, lexical_w, boost_cap = weights
        lexical = self._lexical_overlap(canonicalize_text(source), jd_canonical)
        boost = self._boost(boost_terms or [], jd_canonical, zones or [], cap=boost_cap) if boost_terms else 0.0
        return max(0.0, min(100.0, semantic * semantic_w + lexical * lexical_w + boost))

    # ------------------------------------------------------------------
    # Keyword boosting (required/preferred-aware, synonym-aware)
    # ------------------------------------------------------------------
    def _boost(self, terms: list[str], jd_canonical: str, zones: list[tuple[str, str]], cap: float) -> float:
        """Weighted coverage of `terms` (already-normalized skill/tech/role
        names) inside the JD. A hit inside a JD "Requirements" zone counts
        for 1.65x, a hit inside "Responsibilities" counts for 1.15x, a hit
        inside "Nice to Have" counts for 1.0x, and a hit elsewhere in the JD
        (no explicit zone) counts for 0.85x -- so two resumes with the same
        raw keyword-coverage percentage score differently if one of them
        covers the JD's *required* skills and the other only covers its
        *preferred* ones.

        Uses normalized/synonym-aware matching (via `canonicalize_text` and
        `RELATED_SKILLS`) instead of a raw substring check, so "React"
        counts as a hit against a JD that only ever writes "React.js".
        """
        terms = [t for t in terms if t and t.strip()]
        if not terms or cap <= 0:
            return 0.0

        # De-duplicate on canonical form so a resume that lists the same
        # skill under two spellings ("React", "ReactJS") doesn't get counted
        # -- and therefore weighted -- twice against the same JD term.
        seen: dict[str, None] = {}
        for term in terms:
            canonical = canonicalize_text(term).strip()
            if canonical:
                seen.setdefault(canonical, None)
        canonical_terms = list(seen.keys())
        if not canonical_terms:
            return 0.0

        weight_sum = 0.0
        for canonical in canonical_terms:
            pattern = rf"(?<!\w){re.escape(canonical)}(?!\w)"
            if re.search(pattern, jd_canonical):
                weight_sum += self._zone_weight(canonical, zones)
                continue
            related = RELATED_SKILLS.get(canonical, {})
            partial = 0.0
            for related_term, weight in related.items():
                if re.search(rf"(?<!\w){re.escape(related_term)}(?!\w)", jd_canonical):
                    partial = max(partial, weight)
            weight_sum += partial

        return min(cap, cap * weight_sum / max(1, len(canonical_terms)))

    def _zone_weight(self, canonical_term: str, zones: list[tuple[str, str]]) -> float:
        pattern = rf"(?<!\w){re.escape(canonical_term)}(?!\w)"
        best = _OTHER_WEIGHT
        for line_canonical, zone in zones:
            if re.search(pattern, line_canonical):
                weight = _ZONE_WEIGHTS.get(zone, _OTHER_WEIGHT)
                if weight > best:
                    best = weight
        return best

    # ------------------------------------------------------------------
    # Semantic similarity
    # ------------------------------------------------------------------
    def _batch_semantic_similarity(self, sources: dict[str, str], jd: str) -> dict[str, float]:
        """Compute semantic similarity for every category against the JD
        in one pass. When a transformer model is available, all texts
        (sources + jd) are embedded together in a single `encode()` call."""
        self._load_transformer_model()
        jd = jd[:_MAX_EMBED_CHARS]

        if self.model:
            try:
                keys = list(sources.keys())
                texts = [sources[k][:_MAX_EMBED_CHARS] for k in keys] + [jd]
                embeddings = self.model.encode(texts, normalize_embeddings=True)
                jd_embedding = embeddings[-1]
                results = {}
                for key, embedding in zip(keys, embeddings[:-1]):
                    # Cosine similarity from normalized embeddings is in
                    # [-1, 1]; clamp to [0, 1] before scaling so a single
                    # unrelated category can't drag the whole hybrid score
                    # below what the lexical/boost terms alone would justify.
                    sim = float(embedding @ jd_embedding)
                    results[key] = max(0.0, min(1.0, sim))
                return results
            except Exception:
                logger.warning("Transformer similarity failed; falling back to term-frequency cosine.", exc_info=True)
                self.model = None  # avoid retrying a broken model on every call

        return {key: self._term_frequency_cosine(text, jd) for key, text in sources.items()}

    def _semantic_similarity(self, a: str, b: str) -> float:
        """Single-pair semantic similarity, kept for direct/manual calls.
        `score()` uses `_batch_semantic_similarity` instead for efficiency."""
        self._load_transformer_model()
        a, b = a[:_MAX_EMBED_CHARS], b[:_MAX_EMBED_CHARS]
        if self.model:
            try:
                embeddings = self.model.encode([a, b], normalize_embeddings=True)
                sim = float(embeddings[0] @ embeddings[1])
                return max(0.0, min(1.0, sim))
            except Exception:
                logger.warning("Transformer similarity failed; falling back to term-frequency cosine.", exc_info=True)
                self.model = None

        return self._term_frequency_cosine(a, b)

    def _term_frequency_cosine(self, a: str, b: str) -> float:
        """Fallback semantic proxy when no transformer model is available.

        Plain term-frequency cosine (no idf): fitting TF-IDF on a corpus of
        exactly two documents makes idf weighting counterproductive, since a
        term appearing in BOTH documents (exactly what should be rewarded)
        gets a lower idf weight than one appearing in only one of them.
        """
        tokens_a = Counter(self._tokens_list(a))
        tokens_b = Counter(self._tokens_list(b))
        if not tokens_a or not tokens_b:
            return 0.0

        common = set(tokens_a) & set(tokens_b)
        dot = sum(tokens_a[t] * tokens_b[t] for t in common)
        norm_a = math.sqrt(sum(v * v for v in tokens_a.values()))
        norm_b = math.sqrt(sum(v * v for v in tokens_b.values()))
        if norm_a == 0 or norm_b == 0:
            return 0.0
        return dot / (norm_a * norm_b)

    def _lexical_overlap(self, a: str, b: str) -> float:
        left = self._tokens(a)
        right = self._tokens(b)
        if not left or not right:
            return 0.0
        return len(left & right) / math.sqrt(len(left) * len(right))

    def _tokens(self, text: str) -> set[str]:
        return set(self._tokens_list(text))

    def _tokens_list(self, text: str) -> list[str]:
        # `text` is expected to already be canonicalized by the caller in the
        # category scorers above; canonicalizing again here is a no-op if so,
        # and keeps this method safe to call on raw text too (e.g. from
        # `_hybrid_score`, which canonicalizes just before calling this).
        canonical = canonicalize_text(text)
        return [
            token
            for token in re.findall(r"[a-zA-Z][a-zA-Z0-9+.#-]{2,}", canonical)
            if token not in _STOPWORDS
        ]

    def _load_transformer_model(self) -> None:
        if self._model_load_attempted:
            return
        self._model_load_attempted = True

        try:
            from sentence_transformers import SentenceTransformer

            model_name = os.getenv("SENTENCE_TRANSFORMER_MODEL", "all-MiniLM-L6-v2")
            allow_download = os.getenv("ALLOW_MODEL_DOWNLOAD", "").lower() in {"1", "true", "yes"}
            self.model = SentenceTransformer(model_name, local_files_only=not allow_download)
        except Exception:
            logger.info("Sentence-transformer model unavailable; using term-frequency fallback.", exc_info=True)
            self.model = None

    # ------------------------------------------------------------------
    # Source text assembly (used for the batched semantic embedding call)
    # ------------------------------------------------------------------
    def _project_text(self, profile: ResumeProfile) -> str:
        return " ".join(
            " ".join([project.name or "", project.description or "", " ".join(project.technologies)])
            for project in profile.projects
        )

    def _project_technologies(self, profile: ResumeProfile) -> list[str]:
        technologies: list[str] = []
        for project in profile.projects:
            technologies.extend(t for t in project.technologies if t)
        return technologies

    def _experience_text(self, profile: ResumeProfile) -> str:
        return " ".join(
            " ".join([item.role or "", item.company_name or "", " ".join(item.responsibilities)])
            for item in profile.experience
        )

    def _education_text(self, profile: ResumeProfile) -> str:
        return " ".join(
            " ".join([item.college or "", item.degree or "", item.minor_degree or ""])
            for item in profile.education
        )
