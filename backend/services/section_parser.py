# import re
# from collections import OrderedDict


# SECTION_ALIASES = {
#     "contact": ["contact", "personal details"],
#     "summary": ["summary", "profile", "objective", "career objective", "about"],
#     "skills": [
#         "skills",
#         "technical skills",
#         "tech stack",
#         "technical expertise",
#         "technologies",
#         "core competencies",
#     ],
#     "projects": ["projects", "personal projects", "academic projects", "key projects"],
#     "experience": [
#         "experience",
#         "work experience",
#         "professional experience",
#         "internship experience",
#         "employment",
#     ],
#     "education": ["education", "academic background", "academics", "qualification"],
#     "certifications": ["certifications", "certificates", "licenses"],
#     "achievements": ["achievements", "awards", "honors", "accomplishments"],
#     "activities": ["activities", "extracurricular", "leadership", "volunteering"],
# }


# class SectionParser:
#     def __init__(self) -> None:
#         self.alias_to_section = {
#             alias: section
#             for section, aliases in SECTION_ALIASES.items()
#             for alias in aliases
#         }  

#     def parse(self, text: str) -> dict[str, str]:
#         lines = text.splitlines()
#         heading_indexes: list[tuple[int, str]] = []

#         for index, line in enumerate(lines):
#             section = self._detect_heading(line)
#             if section:
#                 heading_indexes.append((index, section))

#         if not heading_indexes:
#             return self._fallback_parse(text)

#         sections: OrderedDict[str, list[str]] = OrderedDict()
#         for pos, (start, section) in enumerate(heading_indexes):
#             end = heading_indexes[pos + 1][0] if pos + 1 < len(heading_indexes) else len(lines)
#             body = [line for line in lines[start + 1 : end] if line.strip()]
#             sections.setdefault(section, []).extend(body)

#         before_first = "\n".join(lines[: heading_indexes[0][0]]).strip()
#         if before_first:
#             sections["contact"] = [before_first] + sections.get("contact", [])

#         return {name: "\n".join(body).strip() for name, body in sections.items() if body}

#     def _detect_heading(self, line: str) -> str | None:
#         normalized = re.sub(r"[^a-z0-9 +/#.-]", " ", line.lower()).strip()
#         normalized = re.sub(r"\s+", " ", normalized).strip(":|-")
#         if len(normalized) > 45 or not normalized:
#             return None

#         if normalized in self.alias_to_section:
#             return self.alias_to_section[normalized]

#         for alias, section in self.alias_to_section.items():
#             if normalized == alias or normalized.endswith(f" {alias}"):
#                 return section

#         title_like = line.isupper() or line.istitle()
#         if title_like:
#             for alias, section in self.alias_to_section.items():
#                 if alias in normalized and len(normalized.split()) <= 4:
#                     return section
#         return None

#     def _fallback_parse(self, text: str) -> dict[str, str]:
#         lower = text.lower()
#         sections = {"contact": "\n".join(text.splitlines()[:5])}
#         for section, aliases in SECTION_ALIASES.items():
#             for alias in aliases:
#                 if alias in lower:
#                     sections.setdefault(section, text)
#                     break
#         return sections
"""
section_parser.py
-----------------
Resume / CV section parser with:
  • Expanded alias dictionary
  • Multi-column layout support  (two-column PDFs flattened to single stream)
  • Rapid fuzzy heading detection  (token-level difflib, no heavy deps)
  • A "does this line even look like a heading" gate that runs before any
    suffix / title-case / fuzzy check, so ordinary body sentences can no
    longer be mistaken for section headings.

NOTE ON THE OLD spaCy NER FALLBACK
-----------------------------------
A previous revision tried NER (ORG/GPE/DATE/PERSON/... entity labels) as a
last-resort heading guesser. In practice it was the single biggest source of
mis-drawn section boundaries: any short line that merely *mentioned* a company
name, city, or date (e.g. a bullet inside EXPERIENCE naming a client, or a
DATE token like "2020") could be misread as the start of a brand-new section,
silently truncating the section actually in progress. Generic NER labels are
too coarse a signal for "is this specifically a resume heading", so the
fallback has been removed from the active pipeline rather than patched
further. `use_spacy` is kept as a constructor argument purely so existing
call sites that pass it don't break — it is now a no-op.
"""

from __future__ import annotations

import re
from collections import OrderedDict
from difflib import SequenceMatcher
from typing import Optional

# ── alias table ───────────────────────────────────────────────────────────────
SECTION_ALIASES: dict[str, list[str]] = {
    "contact": [
        "contact", "contact information", "contact details", "personal details",
        "personal information", "personal data", "get in touch", "reach me",
        "contact info",
    ],
    "summary": [
        "summary", "professional summary", "profile", "professional profile",
        "objective", "career objective", "personal objective", "about",
        "about me", "overview", "executive summary", "career summary",
        "who i am", "introduction",
    ],
    "skills": [
        "skills", "technical skills", "tech stack", "technical expertise",
        "technologies", "core competencies", "key skills", "skill set",
        "tools and technologies", "tools & technologies",
        "languages and tools", "languages & tools",
        "programming languages", "software skills", "hard skills", "soft skills",
        "areas of expertise", "expertise",
    ],
    "experience": [
        "experience", "work experience", "professional experience",
        "internship experience", "employment", "employment history",
        "work history", "career history", "career experience",
        "relevant experience", "industry experience", "job experience",
        "positions held",
    ],
    "education": [
        "education", "academic background", "academics", "qualification",
        "qualifications", "educational background", "educational qualifications",
        "academic qualifications", "degrees", "schooling", "training",
        "academic history",
    ],
    "projects": [
        "projects", "personal projects", "academic projects", "key projects",
        "notable projects", "selected projects", "side projects",
        "open source projects", "portfolio", "project work",
    ],
    "certifications": [
        "certifications", "certificates", "licenses", "credentials",
        "professional certifications", "professional development",
        "certifications and licenses", "courses",
    ],
    "achievements": [
        "achievements", "awards", "honors", "accomplishments",
        "recognition", "awards and honors", "awards & recognition",
        "honors and awards", "key achievements",
    ],
    "activities": [
        "activities", "extracurricular", "extracurricular activities",
        "leadership", "volunteering", "volunteer experience",
        "community involvement", "interests", "hobbies",
        "clubs and organizations", "clubs & organizations",
    ],
    "publications": [
        "publications", "papers", "research", "research papers",
        "journal articles", "conference papers", "patents",
    ],
    "languages": [
        "languages", "spoken languages", "language proficiency",
        "foreign languages",
    ],
    "references": [
        "references", "referees", "reference list",
        "professional references", "available upon request",
    ],
}

# Pre-build flat reverse map (alias → canonical section name)
_ALIAS_MAP: dict[str, str] = {
    alias: section
    for section, aliases in SECTION_ALIASES.items()
    for alias in aliases
}

# ── tunables ──────────────────────────────────────────────────────────────────
MAX_HEADING_CHARS   = 55      # lines longer than this are never headings
HEADING_MAX_WORDS   = 6       # real headings are short; gates suffix/title/fuzzy checks
FUZZY_THRESHOLD     = 0.85    # SequenceMatcher ratio to accept fuzzy match (raised from .82)
FUZZY_WORD_LIMIT    = HEADING_MAX_WORDS   # only fuzzy-check short lines
FUZZY_MAX_WORD_DIFF = 2       # skip aliases whose word-count is too far from the line's

# Inline hyphenation ("Extra-Curricular", "Co-Curricular") should read the
# same as its spaced-out equivalent, since it is the same heading either way.
_INLINE_HYPHEN_RE = re.compile(r"(?<=[a-zA-Z])-(?=[a-zA-Z])")


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _normalize(line: str) -> str:
    """Lowercase, merge inline hyphenation, collapse whitespace, strip punctuation borders."""
    merged = _INLINE_HYPHEN_RE.sub("", line)   # "Extra-Curricular" -> "ExtraCurricular"
    n = re.sub(r"[^a-z0-9 +/#.&-]", " ", merged.lower())
    n = re.sub(r"\s+", " ", n).strip().strip(":|-").strip()
    return n


def _looks_heading_styled(line: str, normalized: str) -> bool:
    """
    Gate applied before suffix / title-case / fuzzy matching so that ordinary
    body sentences never get mistaken for section headings.

    This is what fixes the "section swallows the next section's content" bug:
    a line like "5 years of experience" used to suffix-match the "experience"
    alias and get treated as a brand-new EXPERIENCE heading mid-paragraph,
    cutting the real section short. Exact alias matches skip this gate
    entirely (handled separately in _detect_heading) because equality already
    proves the *whole* line is nothing but the heading text.
    """
    stripped = line.strip()
    if not stripped:
        return False

    words = normalized.split()
    if not words or len(words) > HEADING_MAX_WORDS:
        return False

    if stripped[-1] in ".,;":                       # sentences end this way, headings don't
        return False
    if re.match(r"^[\u2022•\-\*\d]", stripped):     # bullets / numbered list items
        return False
    if "@" in stripped:                             # email addresses
        return False

    # Real resume headings are almost always styled distinctly from body
    # text — either ALL CAPS or Title Case. Ordinary sentences are neither.
    return stripped.isupper() or stripped.istitle()


# Short words that legitimately precede/follow an alias in a heading variant
# ("Additional Skills", "Key Achievements", "Core Technical Skills"). Used to
# distinguish real heading variants from ordinary phrases/names that merely
# contain an alias word — e.g. an org name ending in "Technologies" is NOT a
# Skills heading just because "technologies" happens to be in the alias list.
_HEADING_QUALIFIERS = {
    "additional", "other", "key", "core", "relevant", "further", "more",
    "primary", "main", "general", "technical", "software", "hard", "soft",
    "professional", "personal", "academic", "selected", "notable", "recent",
    "related", "extra", "prior", "past", "overall", "detailed",
}


def _qualifier_guarded_match(normalized: str) -> Optional[str]:
    """
    Match a heading whose words are exactly an alias plus nothing but short
    heading qualifiers (see _HEADING_QUALIFIERS) — e.g. "Additional Skills"
    or "Core Technical Skills" both resolve to "skills". Anything else
    surrounding the alias (a real word, a name, a number) fails the match,
    which is what keeps this from firing on lines like "Emertxe Information
    Technologies" just because "technologies" is a listed alias.
    """
    words = normalized.split()
    if not words or len(words) > HEADING_MAX_WORDS:
        return None

    for alias, section in _ALIAS_MAP.items():
        alias_words = alias.split()
        n = len(alias_words)
        if n > len(words):
            continue
        for i in range(len(words) - n + 1):
            if words[i:i + n] == alias_words:
                remainder = words[:i] + words[i + n:]
                if all(w in _HEADING_QUALIFIERS for w in remainder):
                    return section
    return None


def _fuzzy_match(normalized: str) -> Optional[str]:
    """
    Fast token-level fuzzy match against aliases of a similar length.
    Returns canonical section name or None.
    Uses difflib.SequenceMatcher – no external deps.
    """
    words = normalized.split()
    if not words or len(words) > FUZZY_WORD_LIMIT:
        return None

    best_ratio = 0.0
    best_section: Optional[str] = None
    for alias, section in _ALIAS_MAP.items():
        # Comparing "summary" against a 6-word alias (or vice versa) rarely
        # reflects a real typo — skip it to cut down on coincidental matches.
        if abs(len(alias.split()) - len(words)) > FUZZY_MAX_WORD_DIFF:
            continue
        ratio = SequenceMatcher(None, normalized, alias, autojunk=False).ratio()
        if ratio > best_ratio:
            best_ratio = ratio
            best_section = section
    return best_section if best_ratio >= FUZZY_THRESHOLD else None


# ─────────────────────────────────────────────────────────────────────────────
# Multi-column support
# ─────────────────────────────────────────────────────────────────────────────
def flatten_multicolumn(text: str, col_gap: int = 6, min_ratio: float = 0.15) -> str:
    """
    Best-effort fallback for flattening a two-column layout where left/right
    column text still shares physical lines, separated by a wide run of
    spaces (e.g. plain .txt exports, or PDFs read without layout awareness).

    IMPORTANT: TextExtractor now does true geometry-based column detection
    (using block/word x-positions) at extraction time and already returns
    column-ordered single-stream text for PDFs and multi-column DOCX files.
    Call this with multicolumn=True only for text that has NOT already gone
    through that geometry-aware extraction — running a second, cruder
    line-splitting pass over text that's already correctly ordered can
    re-split it incorrectly and corrupt section boundaries. See the note in
    SectionParser.parse().

    Two safety checks were added beyond the original "at least 3 split
    lines" rule, because that alone was prone to false positives on ordinary
    single-column resumes that just happen to have a few right-aligned dates
    (e.g. "Senior Engineer — Acme Corp        Jan 2021 – Present"), which
    would otherwise get misread as two columns and shredded:
      1. min_ratio — the split lines must be a real proportion of the page,
         not just 3 out of 200 lines.
      2. gutter-position consistency — a genuine column layout keeps its
         split point in roughly the same place line after line; wildly
         varying split positions usually mean we caught aligned trailing
         text, not a real column boundary.
    """
    lines = text.splitlines()
    if not lines:
        return text

    gap_re = re.compile(r"( {" + str(col_gap) + r",})")

    left_col: list[str] = []
    right_col: list[str] = []
    single: list[str] = []
    split_positions: list[int] = []
    substantial = 0

    for line in lines:
        if len(line) < 20:
            single.append(line)
            continue
        substantial += 1

        matches = list(gap_re.finditer(line))
        if not matches:
            single.append(line)
            continue

        # Split at THIS line's own largest gap, not a shared page-wide pivot.
        # Avoids cutting mid-word when column widths vary line to line.
        biggest = max(matches, key=lambda m: len(m.group()))
        left_part = line[: biggest.start()].rstrip()
        right_part = line[biggest.end():].lstrip()

        if left_part and right_part:
            left_col.append(left_part)
            right_col.append(right_part)
            split_positions.append(biggest.start())
        else:
            single.append(line)

    two_col_line_count = len(split_positions)
    if substantial == 0 or two_col_line_count < 3:
        return text  # not really two-column, bail out

    if two_col_line_count / substantial < min_ratio:
        return text  # too few two-column lines relative to the page

    mean_pos = sum(split_positions) / len(split_positions)
    variance = sum((p - mean_pos) ** 2 for p in split_positions) / len(split_positions)
    if variance ** 0.5 > col_gap * 6:
        return text  # gutter jumps around too much to be a real column split

    return "\n".join(single + [""] + left_col + [""] + right_col)

# ─────────────────────────────────────────────────────────────────────────────
# Main parser
# ─────────────────────────────────────────────────────────────────────────────

class SectionParser:
    """
    Parse a plain-text resume into labelled sections.

    Detection pipeline (in order):
      1. Exact alias match                          — no gate needed
      2. Heading-style gate (_looks_heading_styled)  — must pass before 3-4
      3. Suffix / short-compound alias match  ("additional skills" → "skills")
      4. Fuzzy match  (difflib, no deps)

    The old step 5 (spaCy NER fallback) has been removed from the pipeline —
    see the module docstring for why. `use_spacy` is kept only so existing
    call sites that pass it don't break; it no longer does anything.
    """

    def __init__(self, fuzzy: bool = True, use_spacy: bool = False) -> None:
        self.fuzzy = fuzzy
        self.use_spacy = use_spacy  # deprecated no-op, kept for call-site compatibility

    # ── public ────────────────────────────────────────────────────────────────

    def parse(self, text: str, multicolumn: bool = False) -> dict[str, str]:
        """
        Parse *text* into {section_name: body_text} dict.

        Parameters
        ----------
        text        : plain-text resume content.
        multicolumn : set True only if *text* has NOT already been through
                      TextExtractor's geometry-aware column detection (i.e.
                      raw same-line-paired two-column text). TextExtractor
                      now flattens real two-column PDFs/DOCX itself before
                      this parser ever runs, so for text that came from it,
                      leave this False — re-flattening already-ordered text
                      can re-split it incorrectly. See flatten_multicolumn().
        """
        if multicolumn:
            text = flatten_multicolumn(text)

        lines = text.splitlines()
        heading_indexes: list[tuple[int, str]] = []

        for idx, line in enumerate(lines):
            section = self._detect_heading(line)
            if section:
                heading_indexes.append((idx, section))

        if not heading_indexes:
            return self._fallback_parse(text)

        sections: OrderedDict[str, list[str]] = OrderedDict()

        # Walk heading_indexes, grouping any run of headings that sit on
        # back-to-back lines with nothing in between (e.g. a resume that
        # stacks "Achievements" directly above "Extra-Curricular Activities"
        # as one combined block header). Without this, the first heading in
        # such a stack computes an empty body and gets silently dropped from
        # the output entirely by the `if body` filter below — the content
        # then only ends up attributed to the last heading in the stack.
        # Grouping instead gives every heading in the stack the same body.
        i = 0
        n = len(heading_indexes)
        while i < n:
            j = i
            while j + 1 < n and heading_indexes[j + 1][0] == heading_indexes[j][0] + 1:
                j += 1
            group_sections = list(dict.fromkeys(sec for _, sec in heading_indexes[i:j + 1]))
            end = heading_indexes[j + 1][0] if j + 1 < n else len(lines)
            body = [l for l in lines[heading_indexes[j][0] + 1: end] if l.strip()]
            for sec in group_sections:
                sections.setdefault(sec, []).extend(body)
            i = j + 1

        # Text before the first heading → contact block
        before_first = "\n".join(lines[: heading_indexes[0][0]]).strip()
        if before_first:
            sections["contact"] = [before_first] + sections.get("contact", [])

        return {name: "\n".join(body).strip() for name, body in sections.items() if body}

    # ── heading detection ─────────────────────────────────────────────────────

    def _detect_heading(self, line: str) -> Optional[str]:
        normalized = _normalize(line)
        if not normalized or len(normalized) > MAX_HEADING_CHARS:
            return None

        # 1. Exact alias match. Safe with no further gating: if the entire
        #    normalized line equals an alias, the line contains nothing but
        #    the heading text, regardless of how it's capitalized.
        if normalized in _ALIAS_MAP:
            return _ALIAS_MAP[normalized]

        # Everything below this point risks matching part of an ordinary
        # sentence (e.g. "...5 years of experience" ends with the
        # "experience" alias), so we require the line to actually look like
        # a standalone heading first — short, no sentence-ending punctuation,
        # and styled like a heading (ALL CAPS or Title Case). This single
        # gate is what stops a body sentence from being misread as the start
        # of a new section and truncating the section actually in progress.
        if not _looks_heading_styled(line, normalized):
            return None

        # 2. Qualifier-guarded compound match: catches real heading variants
        #    like "Additional Skills" or "Key Achievements" WITHOUT falling
        #    for organisation names that happen to end in a generic alias
        #    word — e.g. "Emertxe Information Technologies" contains the
        #    "technologies" alias as its last word, and a plain substring or
        #    endswith() check used to misread that as a Skills heading,
        #    which silently glued the entire real Experience section onto
        #    Skills. Now the words *around* the alias must themselves be
        #    short heading qualifiers (additional, core, key, ...), not
        #    arbitrary words, before a partial match is accepted.
        section = _qualifier_guarded_match(normalized)
        if section:
            return section

        # 3. Fuzzy match — last resort, for headings with minor typos/
        #    formatting drift that don't already match an alias exactly.
        if self.fuzzy:
            result = _fuzzy_match(normalized)
            if result:
                return result

        # (spaCy NER fallback intentionally removed — see module docstring)
        return None

    # ── fallback ──────────────────────────────────────────────────────────────

    def _fallback_parse(self, text: str) -> dict[str, str]:
        """Last-resort: keyword scan when no headings are found at all."""
        lower = text.lower()
        sections: dict[str, str] = {"contact": "\n".join(text.splitlines()[:5])}
        for section, aliases in SECTION_ALIASES.items():
            for alias in aliases:
                if alias in lower:
                    sections.setdefault(section, text)
                    break
        return sections


# ─────────────────────────────────────────────────────────────────────────────
# Demo
# ─────────────────────────────────────────────────────────────────────────────

SAMPLE_RESUME = """
Jane Doe
jane.doe@email.com | +1-555-0100 | linkedin.com/in/janedoe | github.com/janedoe

PROFESSIONAL SUMMARY
Results-driven software engineer with 5 years of experience building scalable
web applications. Passionate about clean code and developer tooling.

Technical Skills
Python, JavaScript, TypeScript, Go
AWS, Docker, Kubernetes, Terraform
PostgreSQL, Redis, MongoDB

Work Experience
Senior Software Engineer — Acme Corp  (Jan 2021 – Present)
  • Led migration of monolith to microservices, reducing deploy time by 40 %.
  • Mentored 3 junior engineers.

Software Engineer — StartupXYZ  (Jun 2019 – Dec 2020)
  • Built REST API serving 2 M requests/day.

Academic Background
B.Sc. Computer Science — State University (2015 – 2019)

Key Projects
ResumeParser  — open-source Python library for CV text extraction.
PriceTracker  — serverless price-alert bot (AWS Lambda + DynamoDB).

Certifications and Licenses
AWS Certified Solutions Architect – Associate (2022)
Google Professional Cloud Developer (2023)

Awards & Recognition
Dean's List — State University (2017, 2018)
Hackathon Winner — HackState 2019

Extracurricular Activities
President, Coding Club (2018 – 2019)
Volunteer tutor, local community centre

References
Available upon request.
"""


if __name__ == "__main__":
    parser = SectionParser(fuzzy=True, use_spacy=True)
    result = parser.parse(SAMPLE_RESUME)

    print("=" * 60)
    print("PARSED SECTIONS")
    print("=" * 60)
    for section, body in result.items():
        print(f"\n── {section.upper()} ──")
        # Print first 120 chars of each section to keep demo tidy
        preview = body if len(body) <= 120 else body[:120] + " …"
        print(preview)
    print("\n" + "=" * 60)
    print(f"Total sections found: {len(result)}")
    print("Sections:", list(result.keys()))