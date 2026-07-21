import re
from models.schemas import ExperienceItem

# ---------------------------------------------------------------------------
# Fixed seed list — kept for backward compatibility and as a fast, very
# precise first pass. It is NO LONGER the only way roles are detected
# (see ROLE_PATTERN below), which is what makes role detection scalable.
# ---------------------------------------------------------------------------
ROLE_WORDS = [
    "Software Engineer",
    "Frontend Developer",
    "Backend Developer",
    "Full Stack Developer",
    "Data Analyst",
    "Data Scientist",
    "ML Engineer",
    "Intern",
    "Developer",
    "Engineer",
]

# Generic "role keyword" suffixes. Any 0-4 title-cased words immediately
# followed by one of these (optionally with an abbreviation like "(SDE)")
# is treated as a job title. This is what lets us catch titles that were
# never hard-coded: "AI Engineer", "Cloud Engineer", "DevOps Engineer",
# "MERN Stack Developer", "Python Developer", "Android Developer",
# "Research Intern", "Graduate Engineer Trainee",
# "Software Development Engineer (SDE)", etc.
ROLE_KEYWORDS = (
    "Engineer", "Developer", "Analyst", "Scientist", "Intern", "Trainee",
    "Manager", "Consultant", "Architect", "Designer", "Administrator",
    "Specialist", "Lead", "Programmer",
)
ROLE_PATTERN = re.compile(
    rf"\b(?:[A-Z][A-Za-z\.\+#/&]*\s+){{0,4}}(?:{'|'.join(ROLE_KEYWORDS)})\b"
    rf"(?:\s*\([A-Z]{{2,6}}\))?"
)

# Month names (abbreviated or full) shared by every duration pattern below.
_MONTH = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|"
    r"Dec(?:ember)?)"
)
# NEW: season names, needed for "Summer 2025"-style internship durations
# (requirement #5), which are common on college/student resumes and were
# not previously recognized at all.
_SEASON = r"(?:Spring|Summer|Fall|Autumn|Winter)"

# Any dash-like separator: hyphen, en dash, em dash, or the word "to".
_DASH = r"(?:-|–|—|to)"
_YEAR4 = r"(?:19|20)\d{2}"
_YEAR2 = r"\d{2}"
_OPEN_END = r"(?:Present|Current|Till\s*Date|Ongoing|Now)"

# Range patterns (a start AND an end/"Present"), tried first since a range
# is the most informative and least ambiguous duration a resume can give.
# Covers: "Jan 2024 - Mar 2025", "January 2024 - Present", "2022 - 2024",
# "2023 – Current", "Feb'23 - Aug'24", "01/2023 - 12/2024",
# "Summer 2024 - Fall 2024".
_RANGE_PATTERNS = [
    rf"{_MONTH}\.?\s+{_YEAR4}\s*{_DASH}\s*(?:{_OPEN_END}|{_MONTH}\.?\s+{_YEAR4})",
    rf"{_MONTH}\.?\s*'\s*{_YEAR2}\s*{_DASH}\s*(?:{_OPEN_END}|{_MONTH}\.?\s*'\s*{_YEAR2})",
    rf"\d{{1,2}}\s*/\s*{_YEAR4}\s*{_DASH}\s*(?:{_OPEN_END}|\d{{1,2}}\s*/\s*{_YEAR4})",
    rf"{_SEASON}\s+{_YEAR4}\s*{_DASH}\s*(?:{_OPEN_END}|{_SEASON}\s+{_YEAR4}|{_YEAR4})",
    rf"{_YEAR4}\s*{_DASH}\s*(?:{_OPEN_END}|{_YEAR4})",
]

# NEW: single-date fallback patterns — a resume that just says "Summer
# 2025" or "Jan 2024" (no dash, no second date) is still a valid duration
# per requirement #5, it just isn't a range. Deliberately excludes a bare
# 4-digit year on its own (too ambiguous — could be a graduation year, a
# certification year, anything) so it stays behind the existing two-bare-
# years-in-the-block fallback at the very end of `_duration`.
_SINGLE_DATE_PATTERNS = [
    rf"{_MONTH}\.?\s+{_YEAR4}",
    rf"{_MONTH}\.?\s*'\s*{_YEAR2}",
    rf"\d{{1,2}}\s*/\s*{_YEAR4}",
    rf"{_SEASON}\s+{_YEAR4}",
]

# Used only to RECOGNIZE that a line IS a date (for heading/boundary
# detection and for excluding date lines from responsibilities) — broader
# than what `_duration()` is willing to return as the final value, since
# here we don't need to worry about picking the "best" one, just whether
# the line is date-shaped at all.
_HEADING_DATE_PATTERNS = _RANGE_PATTERNS + _SINGLE_DATE_PATTERNS
_HEADING_DATE_RE = re.compile("|".join(_HEADING_DATE_PATTERNS), re.I)

# Bullet characters used across different resume/PDF exports.
_BULLET_CHARS = "•\u2022\u25CF\u2023\u2043\\-\\*\u2013\u2014▪●○"

# NEW: Europass and some professional/college templates spell everything
# out as labeled fields instead of a free-form heading line, e.g.:
#   Employer: Acme Corp
#   Position held: Software Engineering Intern
#   Dates: Jan 2024 - Jun 2024
# These label patterns let us read that structure directly and correctly,
# instead of relying on the heuristics built for free-form headings.
_FIELD_LABELS = {
    "company": r"company(?:\s*name)?|employer|organi[sz]ation",
    "role": r"position(?:\s+held)?|designation|role|title|job\s*title",
    "duration": r"duration|period|dates?",
}
_LABEL_ALTS = "|".join(_FIELD_LABELS.values())
LABELED_FIELD_PATTERN = re.compile(rf"^(?:{_LABEL_ALTS})\s*[:\-]\s*.+$", re.I)

# NEW: common resume bullet-starting verbs. Used to decide that a
# non-bulleted line is the START of a new responsibility (not a wrapped
# continuation of the previous one) even when the previous line has no
# trailing punctuation — which is extremely common in bullet lists that
# don't use periods.
_BULLET_START_VERBS = frozenset({
    "developed", "designed", "built", "implemented", "managed", "led",
    "created", "collaborated", "worked", "assisted", "analyzed", "analysed",
    "improved", "reduced", "increased", "automated", "deployed",
    "maintained", "wrote", "coordinated", "conducted", "achieved",
    "delivered", "established", "optimized", "optimised", "streamlined",
    "spearheaded", "initiated", "executed", "facilitated", "resolved",
    "trained", "mentored", "presented", "researched", "tested", "debugged",
    "refactored", "migrated", "configured", "integrated", "handled",
    "supported", "participated", "contributed", "utilized", "utilised",
    "leveraged", "enhanced", "launched", "monitored", "documented",
    "authored", "owned", "drove", "architected", "engineered", "reviewed",
    "planned", "organized", "organised", "identified", "provided",
})

# OCR-driven noise: collapse common misreads before matching, same
# treatment as the skill extractor so both modules behave consistently on
# the same OCR'd text.
_OCR_CHAR_FIXES = {
    "\u2019": "'", "\u2018": "'",
    "\u201c": '"', "\u201d": '"',
    "\u00a0": " ",
    "\ufb01": "fi", "\ufb02": "fl",
}


class ExperienceExtractor:
    def extract(self, sections: dict[str, str], text: str) -> list[ExperienceItem]:
        experience_text = sections.get("experience", "")
        if not experience_text:
            return []
        # NEW: OCR/encoding cleanup happens once, up front, before any
        # splitting or regex matching — see _clean_ocr_noise for what it
        # fixes (curly quotes, non-breaking spaces, ligatures, hyphenated
        # word wraps from OCR line breaks).
        cleaned = self._clean_ocr_noise(experience_text)
        return [self._parse_block(block) for block in self._blocks(cleaned)]

    # ------------------------------------------------------------------
    # Block parsing
    # ------------------------------------------------------------------
    def _parse_block(self, block: str) -> ExperienceItem:
        raw_lines = [line for line in block.splitlines() if line.strip()]

        # CHANGED: lines are no longer just bullet-stripped one-by-one —
        # they're run through _merge_wrapped_lines, which (a) strips
        # bullets as before, AND (b) glues a continuation line back onto
        # the previous responsibility when it looks like a PDF/OCR line
        # wrap rather than a new bullet (requirement #2 and #6: no more
        # sentences getting truncated mid-thought into two entries).
        # Each item is (text, had_bullet) — had_bullet lets downstream
        # logic tell real bulleted content apart from heading fragments.
        merged_lines = self._merge_wrapped_lines(raw_lines)
        lines = [text for text, _ in merged_lines]

        # NEW: read explicit "Employer: X" / "Position: Y" / "Dates: Z"
        # style fields first (Europass and some professional templates use
        # these instead of a compact heading line). When present, they are
        # the most reliable signal available and take priority over the
        # heuristic heading/duration/company detectors below.
        labeled = self._labeled_fields(lines)

        duration = labeled.get("duration") or self._duration(block)
        role = labeled.get("role") or self._role(lines[:5]) or self._role([block])
        company = labeled.get("company") or self._company(lines, role, duration)
        responsibilities = self._responsibilities(merged_lines, role, company, duration)

        return ExperienceItem(
            company_name=company,
            role=role,
            duration=duration,
            responsibilities=responsibilities,
        )

    def _strip_bullet(self, line: str) -> str:
        """Remove leading bullet markers (•, -, *, en/em dash, etc.) and
        stray separators, WITHOUT touching dashes that appear inside a
        line (e.g. a date range like 'Jan 2024 - Mar 2025')."""
        return re.sub(rf"^[\s{_BULLET_CHARS}]+", "", line).strip(" |:\t")

    def _line_has_bullet(self, line: str) -> bool:
        """True if the ORIGINAL (unstripped) line starts with a bullet
        marker. This is the strongest available signal that a line is
        genuine, intentional responsibility content rather than a heading
        fragment or a wrapped continuation — used to relax over-aggressive
        length/role filters later on."""
        return bool(re.match(rf"^\s*[{_BULLET_CHARS}]", line))

    @staticmethod
    def _clean_ocr_noise(text: str) -> str:
        """Normalizes common OCR/PDF-extraction artifacts (curly quotes,
        non-breaking spaces, ligatures) and rejoins words that OCR split
        across a line break with a hyphen (e.g. 'imple-\\nmented' ->
        'implemented'), without disturbing genuine newline boundaries
        between lines/bullets."""
        for bad, good in _OCR_CHAR_FIXES.items():
            text = text.replace(bad, good)
        return re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", text)

    # ------------------------------------------------------------------
    # Blocks: split the whole "experience" section into one chunk per job
    # ------------------------------------------------------------------
    def _blocks(self, text: str) -> list[str]:
        normalized = text.replace("\r\n", "\n").replace("\r", "\n")

        # NEW: unwrap "wide gap" layouts BEFORE any other splitting. Many
        # Word/ATS templates right-align the date on the same physical line
        # as the role/company ("Software Engineer        Jan 2023 - Present"),
        # and OCR/multi-column extraction sometimes merges two columns onto
        # one physical line the same way. Splitting on a 3+ space or tab
        # gap turns that one physical line into the correct number of
        # logical lines, which is what lets every heading heuristic below
        # (which all reason line-by-line) actually see the role, company,
        # and duration as separate, matchable pieces.
        normalized = self._normalize_layout(normalized)

        # Pass 1: split on blank lines (handles cleanly-separated resumes).
        rough_blocks = re.split(r"\n\s*\n+", normalized)

        blocks: list[str] = []
        for rough in rough_blocks:
            # Pass 2: within each blank-line chunk, look for ADDITIONAL job
            # boundaries. Needed for resumes where multiple jobs are listed
            # back-to-back with no blank line (common in ATS-friendly
            # resumes and PDF-extracted text). A new entry is detected when
            # we see a fresh "heading-like" line (contains a role, plus a
            # company separator or is itself a duration) that isn't a
            # bullet/responsibility line.
            blocks.extend(self._split_by_headings(rough))

        blocks = [b.strip() for b in blocks if b.strip()]
        blocks = blocks or ([text] if text.strip() else [])

        # Blank-line splitting is naive — it will happily split a SINGLE
        # job into two pieces if the resume has a stray blank line between,
        # say, "Company / Duration" and "Role / bullets". We fix that by
        # checking whether a block is "incomplete" (no responsibility
        # content, just short heading-like lines) and, if so, gluing it
        # onto the NEXT block and re-evaluating. This repeats until every
        # merged block has real content, so fragments always end up joined
        # to the piece that completes them (requirement #1).
        return self._merge_incomplete_blocks(blocks)

    def _normalize_layout(self, text: str) -> str:
        lines: list[str] = []
        for raw_line in text.split("\n"):
            lines.extend(self._split_wide_gaps(raw_line))
        return "\n".join(lines)

    def _split_wide_gaps(self, line: str) -> list[str]:
        """Splits a single physical line into multiple logical lines on a
        tab or a 3+ space gap. Real resume prose (bullets, sentences)
        essentially never contains 3 consecutive spaces, so this is a safe,
        high-precision signal that the line actually encodes two unrelated
        pieces of information (e.g. a right-aligned date) that our
        line-based heuristics need to see separately."""
        if "\t" not in line and "   " not in line:
            return [line]
        parts = [p.strip() for p in re.split(r"\t+|\s{3,}", line) if p.strip()]
        return parts if len(parts) > 1 else [line]

    def _merge_incomplete_blocks(self, blocks: list[str]) -> list[str]:
        if not blocks:
            return blocks
        merged: list[str] = []
        buffer = blocks[0]
        for nxt in blocks[1:]:
            if self._looks_incomplete(buffer):
                buffer = buffer.strip() + "\n" + nxt.strip()
            else:
                merged.append(buffer)
                buffer = nxt
        merged.append(buffer)
        return merged

    def _looks_incomplete(self, block: str) -> bool:
        """A block is incomplete only if it's BOTH missing a core field
        (company, role, or duration) AND has no responsibility content at
        all. Requiring both conditions matters: a legitimate, separate job
        can have short one-line responsibilities — we must not merge it
        into the next job just because its bullets are brief. We reuse the
        real parser instead of a rough word-count guess so this check
        matches exactly what `_parse_block` will actually find."""
        if not block.strip():
            return True
        item = self._parse_block(block)
        missing_core_field = not (item.company_name and item.role and item.duration)
        return missing_core_field and not item.responsibilities

    def _split_by_headings(self, chunk: str) -> list[str]:
        lines = chunk.splitlines()
        if not lines:
            return []

        boundaries = [0]
        for i, line in enumerate(lines):
            if i == 0:
                continue
            if self._is_new_heading(line):
                boundaries.append(i)
        boundaries.append(len(lines))
        boundaries = sorted(set(boundaries))

        segments = []
        for start, end in zip(boundaries, boundaries[1:]):
            seg = "\n".join(lines[start:end]).strip()
            if seg:
                segments.append(seg)
        return segments

    def _is_new_heading(self, line: str) -> bool:
        """A line starts a new experience entry if it is NOT a bullet
        responsibility line and it looks like a role/company/date heading,
        or an explicit labeled field ("Employer: ...")."""
        stripped = line.strip()
        if not stripped:
            return False

        bulleted = self._line_has_bullet(line)
        has_role = bool(ROLE_PATTERN.search(stripped)) or bool(self._legacy_role(stripped))
        if bulleted and not has_role:
            return False  # bulleted lines are almost always responsibilities

        # NEW: Europass-style labeled field lines always start a new entry
        # (or a new field of the current one being read top-to-bottom) —
        # they're never responsibility prose.
        if LABELED_FIELD_PATTERN.match(stripped):
            return True

        has_separator = bool(re.search(r"\bat\b|\||\s[-–—]\s", stripped, re.I))
        is_duration_line = bool(_HEADING_DATE_RE.search(stripped))

        # NEW: a standalone, short, non-bulleted date line reliably marks
        # the start of a new entry EVEN WITHOUT a role keyword on it — this
        # is exactly the "Company Name" / "Jan 2023 - Present" two-line
        # layout (now further helped by _split_wide_gaps above splitting
        # right-aligned dates onto their own line). The length cap and the
        # "not bulleted" check keep this from mis-firing on a bullet
        # sentence that merely happens to mention a date.
        if is_duration_line and not bulleted and len(stripped.split()) <= 10:
            return True

        return (has_role and (has_separator or is_duration_line)) or (
            has_role and len(stripped.split()) <= 8
        )

    # ------------------------------------------------------------------
    # Wrapped-line merging (responsibility text integrity)
    # ------------------------------------------------------------------
    def _merge_wrapped_lines(self, raw_lines: list[str]) -> list[tuple[str, bool]]:
        """Rejoins responsibility text that PDF/OCR extraction wrapped
        across multiple physical lines with no bullet marker on the
        continuation line, e.g.:
            • Built a REST API using FastAPI and integrated it with
              the existing PostgreSQL database for faster queries.
        Without this, the extractor would emit two separate, truncated
        responsibilities instead of one complete sentence.

        Returns (text, had_bullet) pairs — one per LOGICAL line after
        merging — so downstream heading/company/duration/responsibility
        logic still knows whether a given logical line originally started
        with a bullet (a strong signal it's real content, not a heading
        fragment)."""
        merged: list[tuple[str, bool]] = []
        for raw in raw_lines:
            had_bullet = self._line_has_bullet(raw)
            text = self._strip_bullet(raw)
            if not text:
                continue

            if (
                not had_bullet
                and merged
                and not self._looks_like_heading_fragment(text)
                and self._should_join(merged[-1][0], text)
            ):
                prev_text, prev_bullet = merged[-1]
                merged[-1] = (f"{prev_text} {text}".strip(), prev_bullet)
            else:
                merged.append((text, had_bullet))
        return merged

    def _should_join(self, prev: str, current: str) -> bool:
        """Heuristic for whether `current` is a wrapped continuation of
        `prev` rather than a new, independent line."""
        if not prev:
            return False
        if self._starts_new_bullet(current):
            return False
        ends_terminal = bool(re.search(r"[.!?:;]\s*$", prev))
        starts_lower = current[:1].islower()
        return starts_lower or not ends_terminal

    def _starts_new_bullet(self, text: str) -> bool:
        first_word = re.match(r"[A-Za-z']+", text)
        return bool(first_word) and first_word.group(0).lower() in _BULLET_START_VERBS

    def _looks_like_heading_fragment(self, text: str) -> bool:
        """True if `text` looks like a role/company/duration heading rather
        than responsibility prose — stops the wrap-merge heuristic from
        accidentally swallowing the NEXT job's heading into the previous
        job's last bullet."""
        if LABELED_FIELD_PATTERN.match(text):
            return True
        if _HEADING_DATE_RE.search(text):
            return True
        if ROLE_PATTERN.search(text) and len(text.split()) <= 8:
            return True
        return False

    # ------------------------------------------------------------------
    # Labeled fields (Europass / structured templates)
    # ------------------------------------------------------------------
    def _labeled_fields(self, lines: list[str]) -> dict[str, str]:
        fields: dict[str, str] = {}
        for line in lines:
            stripped = line.strip()
            for key, alt in _FIELD_LABELS.items():
                if key in fields:
                    continue
                match = re.match(rf"^(?:{alt})\s*[:\-]\s*(.+)$", stripped, re.I)
                if match:
                    fields[key] = match.group(1).strip()
        return fields

    # ------------------------------------------------------------------
    # Role detection
    # ------------------------------------------------------------------
    def _role(self, candidates: list[str]) -> str | None:
        """Look through candidate lines/blocks for a job title.

        ROLE_PATTERN is tried FIRST, not the fixed ROLE_WORDS list: the
        generic regex captures the FULL multi-word title (e.g. "AI Engineer",
        "DevOps Engineer", "MERN Stack Developer"), whereas ROLE_WORDS only
        contains bare, single-word catch-alls like "Engineer"/"Developer".
        ROLE_WORDS is kept only as a fallback for multi-word titles the
        regex doesn't happen to construct correctly."""
        for text in candidates:
            match = ROLE_PATTERN.search(text)
            if match:
                return match.group(0).strip()
        for text in candidates:
            found = self._legacy_role(text)
            if found:
                return found
        return None

    def _legacy_role(self, text: str) -> str | None:
        for role in ROLE_WORDS:
            if re.search(rf"\b{re.escape(role)}\b", text, re.I):
                return role
        return None

    # ------------------------------------------------------------------
    # Duration detection
    # ------------------------------------------------------------------
    def _duration(self, text: str) -> str | None:
        """Range patterns are tried before single-date patterns, and both
        are tried against the heading area (first 5 lines) before the full
        block text — this stops an incidental date-like phrase inside a
        bullet ("grew signups 20% between 2023 and 2024") from being
        mistaken for the job's actual duration when a real duration exists
        in the heading."""
        head = "\n".join(text.splitlines()[:5])

        for source in (head, text):
            for pattern in _RANGE_PATTERNS:
                match = re.search(pattern, source, re.I)
                if match:
                    return match.group(0).strip()

        # NEW: single-date fallback — supports "Summer 2025", "Jan 2024",
        # "03/2024" appearing alone with no second date (requirement #5).
        for source in (head, text):
            for pattern in _SINGLE_DATE_PATTERNS:
                match = re.search(pattern, source, re.I)
                if match:
                    return match.group(0).strip()

        # Last-resort fallback: grab two bare 4-digit years, as before.
        years = re.findall(r"\b(?:19|20)\d{2}\b", text)
        return " - ".join(years[:2]) if len(years) >= 2 else None

    def _is_duration_line(self, line: str, duration: str | None) -> bool:
        """Used to make sure duration text never ends up in
        responsibilities or gets mistaken for a company/role line."""
        if duration and duration.lower() in line.lower():
            return True
        return bool(_HEADING_DATE_RE.fullmatch(line.strip()))

    # ------------------------------------------------------------------
    # Company detection
    # ------------------------------------------------------------------
    def _company(self, lines: list[str], role: str | None, duration: str | None) -> str | None:
        """Search the first few lines (heading area) for the company name.

        Handles, in priority order:
          - "<Role> at <Company>"
          - "<Company> | <Role>" / "<Role> | <Company>"
          - "<Role> - <Company>" / "<Company> - <Role>"
          - Company and role on two separate lines (either order)
          - A standalone company line with no role/date on it at all

        Never returns a candidate that IS the detected role."""
        search_lines = lines[:5]

        for i, line in enumerate(search_lines):
            if not line.strip() or (duration and self._is_duration_line(line, duration)):
                continue
            if LABELED_FIELD_PATTERN.match(line):
                continue

            has_role_here = bool(role) and re.search(rf"\b{re.escape(role)}\b", line, re.I)

            if has_role_here:
                parts = re.split(r"\s+at\s+|\s*\|\s*|\s+-\s+|\s*–\s*|\s*—\s*", line, flags=re.I)
                for part in parts:
                    candidate = part.strip(" -*|:")
                    if (
                        candidate
                        and role.lower() not in candidate.lower()
                        and len(candidate.split()) <= 6
                        and not re.search(r"\d{4}", candidate)
                    ):
                        return candidate

                for neighbor in self._neighbors(search_lines, i):
                    if (
                        neighbor
                        and not re.search(rf"\b{re.escape(role)}\b", neighbor, re.I)
                        and not (duration and self._is_duration_line(neighbor, duration))
                        and not LABELED_FIELD_PATTERN.match(neighbor)
                        and len(neighbor.split()) <= 6
                        and not re.search(r"\d{4}", neighbor)
                    ):
                        return neighbor.strip(" -*|:")
            else:
                if len(line.split()) <= 6 and not re.search(r"\d{4}", line):
                    return line.strip(" -*|:")

        for line in lines[5:]:
            if not line.strip() or (duration and self._is_duration_line(line, duration)):
                continue
            if LABELED_FIELD_PATTERN.match(line):
                continue
            if role and re.search(rf"\b{re.escape(role)}\b", line, re.I):
                continue
            if len(line.split()) <= 6 and not re.search(r"\d{4}", line):
                return line.strip(" -*|:")

        return None

    def _neighbors(self, lines: list[str], index: int):
        if index + 1 < len(lines):
            yield lines[index + 1]
        if index - 1 >= 0:
            yield lines[index - 1]

    # ------------------------------------------------------------------
    # Responsibilities
    # ------------------------------------------------------------------
    def _responsibilities(
        self,
        merged_lines: list[tuple[str, bool]],
        role: str | None,
        company: str | None,
        duration: str | None,
    ) -> list[str]:
        responsibilities: list[str] = []
        for stripped, had_bullet in merged_lines:
            if duration and self._is_duration_line(stripped, duration):
                continue
            if role and stripped.lower() == role.lower():
                continue
            if company and stripped.lower() == company.lower():
                continue
            if LABELED_FIELD_PATTERN.match(stripped):
                continue
            # A short line that still mentions the role (e.g. the combined
            # "Role - Company" heading) is a heading, not a responsibility.
            # CHANGED: gated on `not had_bullet` — a genuinely bulleted
            # sentence that happens to mention the role title (e.g. "Hired
            # as Software Engineer, later promoted to lead API design") is
            # real content and must not be dropped.
            if (
                not had_bullet
                and role
                and re.search(rf"\b{re.escape(role)}\b", stripped, re.I)
                and len(stripped.split()) <= 8
            ):
                continue
            # CHANGED: same gating — a short BULLETED line is still kept in
            # full (requirement #6: never truncate real content); only a
            # short NON-bulleted line is treated as a likely stray heading
            # fragment.
            if not had_bullet and len(stripped.split()) <= 4:
                continue

            if not had_bullet and re.search(r"[.!?]\s+[A-Z]", stripped):
                # NEW: non-bulleted paragraph text that contains multiple
                # sentences (common in Canva/college "summary style"
                # write-ups) is split into one responsibility per sentence
                # instead of one long blob — no text is lost, it's just
                # divided at real sentence boundaries.
                responsibilities.extend(
                    s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-Z])", stripped) if s.strip()
                )
            else:
                responsibilities.append(stripped)

        return responsibilities