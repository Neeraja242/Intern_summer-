import re
from typing import Optional

from models.schemas import EducationItem

# ── optional spaCy for institution NER fallback ────────────────────────────
try:
    import spacy
    _nlp = spacy.load("en_core_web_sm")
    SPACY_AVAILABLE = True
except (ImportError, OSError):
    _nlp = None
    SPACY_AVAILABLE = False


# ── degree patterns: (regex, canonical label) ───────────────────────────────
# More specific / longer patterns are listed before shorter / generic ones,
# since _first_match returns on the first hit.
DEGREE_PATTERNS: list[tuple[str, str]] = [
    # ---- Engineering / Technology ----
    (r"Bachelor of Technology", "B.Tech"),
    (r"B\.?\s?Tech\.?", "B.Tech"),
    (r"Bachelor of Engineering", "B.E"),
    (r"B\.?\s?E\.?", "B.E"),
    (r"Master of Technology", "M.Tech"),
    (r"M\.?\s?Tech\.?", "M.Tech"),
    (r"Master of Engineering", "M.E"),
    (r"M\.?\s?E\.?", "M.E"),

    # ---- Science ----
    (r"Bachelor of Science", "B.Sc"),
    (r"B\.?\s?Sc\.?", "B.Sc"),
    (r"Master of Science", "M.Sc"),
    (r"M\.?\s?Sc\.?", "M.Sc"),
    (r"Bachelor of Science \(Honou?rs\)", "B.Sc (Hons)"),

    # ---- Generic B.S / M.S (kept after B.Sc/M.Sc so "B.Sc" doesn't get
    #      swallowed by the shorter "B.S" pattern) ----
    (r"B\.?\s?S\.?", "B.S"),
    (r"M\.?\s?S\.?", "M.S"),

    # ---- Arts / Humanities ----
    (r"Bachelor of Arts", "B.A"),
    (r"B\.?\s?A\.?", "B.A"),
    (r"Master of Arts", "M.A"),
    (r"M\.?\s?A\.?", "M.A"),
    (r"Bachelor of Fine Arts", "BFA"),
    (r"BFA", "BFA"),
    (r"Master of Fine Arts", "MFA"),
    (r"MFA", "MFA"),

    # ---- Commerce / Business ----
    (r"Bachelor of Commerce", "B.Com"),
    (r"B\.?\s?Com\.?", "B.Com"),
    (r"Master of Commerce", "M.Com"),
    (r"M\.?\s?Com\.?", "M.Com"),
    (r"Bachelor of Business Administration", "BBA"),
    (r"B\.?\s?B\.?\s?A\.?", "BBA"),
    (r"Master of Business Administration", "MBA"),
    (r"Executive MBA", "Executive MBA"),
    (r"\bMBA\b", "MBA"),
    (r"Post\s?Graduate Diploma in Management", "PGDM"),
    (r"\bPGDM\b", "PGDM"),
    (r"Bachelor of Management Studies", "BMS"),
    (r"\bBMS\b", "BMS"),

    # ---- Computer Applications ----
    (r"Bachelor of Computer Applications", "BCA"),
    (r"\bBCA\b", "BCA"),
    (r"Master of Computer Applications", "MCA"),
    (r"\bMCA\b", "MCA"),

    # ---- Design ----
    (r"Bachelor of Design", "B.Des"),
    (r"B\.?\s?Des\.?", "B.Des"),
    (r"Master of Design", "M.Des"),
    (r"M\.?\s?Des\.?", "M.Des"),

    # ---- Law ----
    (r"Bachelor of Laws", "LLB"),
    (r"LL\.?\s?B\.?", "LLB"),
    (r"Master of Laws", "LLM"),
    (r"LL\.?\s?M\.?", "LLM"),

    # ---- Medicine / Health Sciences ----
    (r"Bachelor of Medicine,?\s*Bachelor of Surgery", "MBBS"),
    (r"\bMBBS\b", "MBBS"),
    (r"Bachelor of Dental Surgery", "BDS"),
    (r"\bBDS\b", "BDS"),
    (r"Doctor of Medicine", "MD"),
    (r"\bMD\b", "MD"),
    (r"Bachelor of Pharmacy", "B.Pharm"),
    (r"B\.?\s?Pharm\.?", "B.Pharm"),
    (r"Master of Pharmacy", "M.Pharm"),
    (r"M\.?\s?Pharm\.?", "M.Pharm"),
    (r"Bachelor of Physiotherapy", "BPT"),
    (r"\bBPT\b", "BPT"),
    (r"Bachelor of Science in Nursing", "B.Sc Nursing"),

    # ---- Education ----
    (r"Bachelor of Education", "B.Ed"),
    (r"B\.?\s?Ed\.?", "B.Ed"),
    (r"Master of Education", "M.Ed"),
    (r"M\.?\s?Ed\.?", "M.Ed"),

    # ---- Social Work ----
    (r"Bachelor of Social Work", "BSW"),
    (r"\bBSW\b", "BSW"),
    (r"Master of Social Work", "MSW"),
    (r"\bMSW\b", "MSW"),

    # ---- Research / Doctoral ----
    (r"Doctor of Philosophy", "Ph.D"),
    (r"Ph\.?\s?D\.?", "Ph.D"),
    (r"Master of Philosophy", "M.Phil"),
    (r"M\.?\s?Phil\.?", "M.Phil"),

    # ---- School-level / pre-university (India-specific but common on resumes) ----
    (r"Higher Secondary Certificate", "HSC"),
    (r"\bHSC\b", "HSC"),
    (r"Secondary School Certificate", "SSC"),
    (r"\bSSC\b", "SSC"),
    (r"Pre-?\s?University Course", "PUC"),
    (r"\bPUC\b", "PUC"),
    (r"Intermediate(?:\s?\(?MPC\)?)?", "Intermediate"),
    (r"Class\s?(?:XII|12)(?:th)?", "Class 12"),
    (r"Class\s?(?:X|10)(?:th)?", "Class 10"),

    # ---- Generic / catch-all ----
    (r"Post\s?Graduate Diploma", "PG Diploma"),
    (r"Diploma", "Diploma"),
    (r"Associate of Arts", "Associate of Arts"),
    (r"Associate of Science", "Associate of Science"),
    (r"Associate Degree", "Associate Degree"),
    (r"Integrated Dual Degree", "Integrated Dual Degree"),
]

# ── institution keyword detection (generic + IIT/NIT/IIIT/IIM) ─────────────
_INSTITUTION_KEYWORD_RE = re.compile(
    r"university|college|institute|school|polytechnic|academy|"
    r"\bIIT\b|\bNIT\b|\bIIIT\b|\bIIM\b|\bBITS\b",
    re.IGNORECASE,
)

_IIT_NIT_IIIT_FULLNAME_RE = re.compile(
    r"Indian Institute of Technology|National Institute of Technology|"
    r"Indian Institute of Information Technology|Indian Institute of Management",
    re.IGNORECASE,
)

# Captures the specific campus/city for IIT / NIT / IIIT / IIM mentions, e.g.
# "IIT Bombay", "IIT (BHU) Varanasi", "NIT Trichy", "IIM Ahmedabad".
_IIT_NIT_IIIT_CAMPUS_RE = re.compile(
    r"\b(IIT|NIT|IIIT|IIM)\b\s*(?:\(([A-Za-z]+)\))?\s*([A-Za-z][A-Za-z .]*)?",
    re.IGNORECASE,
)

# ── Tier lists for education-ranking awareness ──────────────────────────────
# NOTE: this is a coarse, resume-parsing-oriented heuristic, not an
# authoritative ranking. It exists to flag "this is a well-known/competitive
# institution" so downstream scoring can optionally weight it — it should
# never be the sole or decisive signal in evaluating a candidate.
_TIER1_INDIA_RE = re.compile(
    r"\bIIT\b|\bNIT\b|\bIIIT\b|\bIIM\b|\bBITS\b|"
    r"Indian Institute of Technology|National Institute of Technology|"
    r"Indian Institute of Information Technology|Indian Institute of Management|"
    r"Birla Institute of Technology",
    re.IGNORECASE,
)

_TIER1_GLOBAL_RE = re.compile(
    r"Massachusetts Institute of Technology|\bMIT\b|Stanford|Harvard|"
    r"Carnegie Mellon|UC Berkeley|Caltech|Princeton|Oxford|Cambridge|"
    r"ETH Zurich|Imperial College|University of Chicago|Cornell|Yale|"
    r"Columbia University|University of Pennsylvania",
    re.IGNORECASE,
)

# Well-regarded but not "Tier 1" institutions — used to distinguish a
# generic/unrecognized name (Tier 3) from a recognized, credible one (Tier 2).
_TIER2_KEYWORD_RE = re.compile(
    r"university|institute of technology|college of engineering|"
    r"national institute|state university",
    re.IGNORECASE,
)

# ── CGPA / percentage / grade detection ─────────────────────────────────────
# Tried in order; first match wins. Handles:
#   "CGPA: 8.5"        "CGPA: 8.5/10"        "CGPA - 8.5 out of 10"
#   "8.5/10 CGPA"       "9.2 CGPA"
#   "GPA: 3.8/4.0"
#   "Percentage: 85%"   "85%"  (only within an education block)
#   "Grade: A+"
_CGPA_LABEL_FIRST_RE = re.compile(
    r"(?:CGPA|GPA)\s*[:\-]?\s*(\d(?:\.\d{1,2})?)"
    r"(?:\s*/\s*(\d{1,2}(?:\.\d+)?)|\s*out\s*of\s*(\d{1,2}(?:\.\d+)?))?",
    re.IGNORECASE,
)
_CGPA_NUMBER_FIRST_RE = re.compile(
    r"(\d(?:\.\d{1,2})?)\s*/\s*(\d{1,2}(?:\.\d+)?)\s*(?:CGPA|GPA)",
    re.IGNORECASE,
)
_CGPA_BARE_NUMBER_RE = re.compile(
    r"(?:CGPA|GPA)\s*[:\-]?\s*(\d(?:\.\d{1,2})?)\b(?!\s*/|\s*out)",
    re.IGNORECASE,
)
_PERCENTAGE_LABEL_FIRST_RE = re.compile(
    r"Percentage\s*[:\-]?\s*(\d{1,3}(?:\.\d{1,2})?)\s*%?",
    re.IGNORECASE,
)
_PERCENTAGE_BARE_RE = re.compile(r"\b(\d{1,3}(?:\.\d{1,2})?)\s*%")
_GRADE_LETTER_RE = re.compile(r"Grade\s*[:\-]?\s*([A-D][+\-]?)", re.IGNORECASE)
_MARKS_RE = re.compile(r"Marks\s*[:\-]?\s*(\d+(?:\.\d+)?)\s*/\s*(\d+(?:\.\d+)?)", re.IGNORECASE)

_DEGREE_HEADING_MAX_WORDS = 8


class EducationExtractor:
    def extract(self, sections: dict[str, str], text: str) -> list[EducationItem]:
        education_text = sections.get("education", "")
        if not education_text:
            return []

        items = [self._parse_block(block) for block in self._blocks(education_text)]
        return [item for item in items if item.college or item.degree]

    # ------------------------------------------------------------------
    # Block parsing
    # ------------------------------------------------------------------

    def _parse_block(self, block: str) -> EducationItem:
        degree = self._first_match(block)
        cgpa = self._cgpa(block)
        years = self._graduation_years(block)
        college = self._college(block, degree) or self._spacy_college(block)
        minor = self._first(re.findall(r"Minor(?: Degree)?(?: in)?[:\s-]+([A-Za-z &]+)", block, re.I))

        return EducationItem(
            college=college,
            degree=degree,
            minor_degree=minor,
            cgpa=cgpa,
            graduation_years=years,
        )

    # ------------------------------------------------------------------
    # Block splitting
    # ------------------------------------------------------------------

    def _blocks(self, text: str) -> list[str]:
        """
        Split the education section into one chunk per degree.

        1. First split on blank-line gaps (classic case).
        2. Within each chunk, further split at entry boundaries using
           _split_by_anchors — needed because real extracted resume text
           often has no blank lines between entries at all, AND because
           resumes vary in line order (some list degree-then-college,
           others college-then-degree).
        """
        coarse = [chunk.strip() for chunk in re.split(r"\n{2,}", text) if chunk.strip()]
        if not coarse:
            coarse = [text]

        blocks: list[str] = []
        for chunk in coarse:
            blocks.extend(self._split_by_anchors(chunk))

        return blocks or [text]

    def _split_by_anchors(self, chunk: str) -> list[str]:
        """
        Splits a chunk into one block per education entry using two kinds
        of anchor line: a degree heading (e.g. "B.Tech...") or a college/
        institution line (e.g. "IIT Bombay", "XYZ University").

        Some resumes list degree first, then college ("B.Tech" / "IIT
        Bombay"); others list college first, then degree ("IIT Bombay" /
        "B.Tech") — sometimes even in the same document (e.g. a B.Tech
        entry followed by a school entry). Splitting only on degree lines
        breaks the second layout, because the college/dates that precede
        the degree line get left behind in the previous entry's block.

        The fix: walk the lines and cut a new block whenever we see a
        *repeat* of an anchor type (a second degree line, or a second
        college line) since the current block last started — that repeat
        is what actually signals "this is a new entry", regardless of
        which order degree/college appear in.
        """
        lines = [line for line in chunk.splitlines() if line.strip()]
        if not lines:
            return []

        boundaries = [0]
        degree_seen = False
        college_seen = False

        for i, line in enumerate(lines):
            is_degree = self._looks_like_degree_heading(line)
            is_college = self._looks_like_college_anchor(line)

            if i > 0 and ((is_degree and degree_seen) or (is_college and college_seen)):
                boundaries.append(i)
                degree_seen = False
                college_seen = False

            if is_degree:
                degree_seen = True
            if is_college:
                college_seen = True

        boundaries.append(len(lines))

        out = []
        for start, end in zip(boundaries, boundaries[1:]):
            block = "\n".join(lines[start:end]).strip()
            if block:
                out.append(block)

        return out or [chunk]

    def _looks_like_college_anchor(self, line: str) -> bool:
        stripped = line.strip()
        if not stripped:
            return False
        if len(stripped.split()) > 12:
            return False
        # A degree heading that happens to contain an institution keyword
        # (e.g. "Secondary School Certificate" contains "School") must
        # never count as a college anchor — it's a degree line.
        if self._first_match(stripped) is not None:
            return False
        return bool(
            _INSTITUTION_KEYWORD_RE.search(stripped)
            or _IIT_NIT_IIIT_FULLNAME_RE.search(stripped)
        )

    def _looks_like_degree_heading(self, line: str) -> bool:
        stripped = line.strip()
        if not stripped or stripped.endswith((",", ";", ":")):
            return False
        if len(stripped.split()) > _DEGREE_HEADING_MAX_WORDS:
            return False
        return self._first_match(stripped) is not None

    # ------------------------------------------------------------------
    # Field extraction
    # ------------------------------------------------------------------

    def _first_match(self, text: str) -> Optional[str]:
        for pattern, label in DEGREE_PATTERNS:
            if re.search(rf"\b{pattern}\b", text, re.I):
                return label
        return None

    def _first(self, values: list[str]) -> Optional[str]:
        return values[0].strip() if values else None

    def _graduation_years(self, block: str) -> list[str]:
        """
        Picks up plain years (2019, 2023) as well as ongoing degrees
        expressed as "2021 - Present" / "2021 - Pursuing".
        """
        years = re.findall(r"\b(?:19|20)\d{2}\b", block)
        if re.search(r"\b(?:Present|Pursuing|Ongoing|Current(?:ly)?)\b", block, re.I) and years:
            # Keep the start year but flag it's ongoing by appending a marker
            # rather than fabricating an end year.
            if "Present" not in years:
                years = years + ["Present"]
        return years

    def _cgpa(self, text: str) -> Optional[str]:
        match = _CGPA_LABEL_FIRST_RE.search(text)
        if match:
            score, scale_slash, scale_outof = match.groups()
            scale = scale_slash or scale_outof
            return f"{score}/{scale}" if scale else score

        match = _CGPA_NUMBER_FIRST_RE.search(text)
        if match:
            score, scale = match.groups()
            return f"{score}/{scale}"

        match = _CGPA_BARE_NUMBER_RE.search(text)
        if match:
            return match.group(1)

        match = _PERCENTAGE_LABEL_FIRST_RE.search(text)
        if match:
            return f"{match.group(1)}%"

        match = _GRADE_LETTER_RE.search(text)
        if match:
            return f"Grade {match.group(1)}"

        match = _MARKS_RE.search(text)
        if match:
            return f"{match.group(1)}/{match.group(2)}"

        # Bare percentage is the weakest signal (risk of matching something
        # unrelated), so only accept it if the block also mentions a degree
        # or looks education-specific, avoiding false positives elsewhere.
        match = _PERCENTAGE_BARE_RE.search(text)
        if match and self._first_match(text):
            return f"{match.group(1)}%"

        return None

    def _college(self, block: str, degree: Optional[str]) -> Optional[str]:
        for line in block.splitlines():
            # Skip any line that is itself a degree heading — not just one
            # that contains the *specific* degree string we assigned to
            # this block. Without this, something like "Secondary School
            # Certificate" gets kept (because "ssc" isn't literally in the
            # text) and then wrongly matched as a college via the "school"
            # keyword below.
            if self._first_match(line) is not None:
                continue
            campus = self._iit_nit_iiit_iim_campus(line)
            if campus:
                return campus
            if _INSTITUTION_KEYWORD_RE.search(line) or _IIT_NIT_IIIT_FULLNAME_RE.search(line):
                return line.strip(" -|")
        return None

    def _iit_nit_iiit_iim_campus(self, line: str) -> Optional[str]:
        """
        Normalizes IIT / NIT / IIIT / IIM mentions to include their campus,
        e.g. "IIT Bombay", "IIT (BHU) Varanasi", "NIT Trichy", "IIM Ahmedabad".
        Falls back to the bare acronym if no campus name is found nearby.
        """
        match = _IIT_NIT_IIIT_CAMPUS_RE.search(line)
        if not match:
            return None

        acronym, paren_campus, trailing_campus = match.groups()
        acronym = acronym.upper()
        campus = (paren_campus or trailing_campus or "").strip(" -|,.")

        if campus:
            # Guard against swallowing an unrelated trailing clause.
            campus_words = campus.split()
            campus = " ".join(campus_words[:3])
            if paren_campus:
                return f"{acronym} ({paren_campus}) {trailing_campus.strip() if trailing_campus else ''}".strip()
            return f"{acronym} {campus}"

        return acronym

    def _spacy_college(self, block: str) -> Optional[str]:
        """
        spaCy ORG-entity fallback: catches institution names that don't
        contain any of "university/college/institute/school/IIT/NIT/IIIT"
        as plain text, e.g. a line that's just "Stanford" with no
        descriptor word. Silently skipped if spaCy isn't installed or if
        the model fails to load/parse for any reason.
        """
        if not SPACY_AVAILABLE or _nlp is None:
            return None

        try:
            doc = _nlp(block[:2000])
        except Exception:
            # Never let an NER failure break extraction for the rest of the resume.
            return None

        # Prefer ORG entities; fall back to a GPE-adjacent ORG-like token only
        # if nothing else was found (rare, e.g. "Stanford, CA" mis-tagged).
        for ent in doc.ents:
            if ent.label_ == "ORG":
                candidate = ent.text.strip(" -|,.")
                if candidate and len(candidate) > 2:
                    return candidate
        return None

    # ------------------------------------------------------------------
    # Education-ranking awareness
    # ------------------------------------------------------------------

    def institution_tier(self, item: EducationItem) -> str:
        """
        Coarse "education ranking awareness" classifier.

        Returns one of:
          "Tier 1"  — IITs/NITs/IIITs/IIMs/BITS or globally top-ranked
                      universities (MIT, Stanford, Oxbridge, etc.)
          "Tier 2"  — recognizable universities / engineering colleges that
                      don't match the Tier 1 list but have clear
                      university/institute-level naming
          "Tier 3"  — has a college/institute name but no strong signal
                      either way
          "Unknown" — no college name was extracted at all

        Limitations: this is a *keyword-based heuristic*, not an actual
        ranking lookup. It will misclassify institutions using unusual
        naming, and it says nothing about program quality, department
        strength, or the candidate's actual performance. Use it only as
        a soft, secondary signal — never as a standalone filter on
        candidates.
        """
        if not item.college:
            return "Unknown"
        if _TIER1_INDIA_RE.search(item.college) or _TIER1_GLOBAL_RE.search(item.college):
            return "Tier 1"
        if _TIER2_KEYWORD_RE.search(item.college):
            return "Tier 2"
        return "Tier 3"