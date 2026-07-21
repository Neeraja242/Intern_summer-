import re
from difflib import SequenceMatcher

# ── structural patterns ──────────────────────────────────────────────────────

# Bullets: -, *, •, ▪, ●, ○, ‣, · ... plus numbered ("1.", "2)") and
# lettered ("a.", "b)") list markers. Capped at 1-2 digits so a 4-digit
# year or percentage at the start of a wrapped continuation line ("2025 —"
# or "75%.") is never mistaken for a numbered-list marker.
#
# The dash is deliberately only treated as a bullet when followed by
# whitespace or end-of-line ("- Did X", "-"). A dash glued directly to the
# next letter ("-based", "-driven") is virtually never a real bullet — it's
# almost always a hyphenated compound word that got split across a wrapped
# line ("location" / "-based platform"), which _CONTINUATION_START_RE below
# treats as a merge signal instead.
_BULLET_PREFIX_RE = re.compile(r"^\s*(?:[*•▪●○‣·]\s*|-(?=\s|$)\s*|\d{1,2}[.)]\s*|[a-zA-Z][.)]\s*)")

# A next line that starts with one of these is almost never the beginning
# of a brand-new, independent achievement — it's a continuation of the
# previous line that got broken by OCR/PDF text-extraction line wrapping
# (e.g. "Improved system performance by\n75%", "Ranked in the top 1%\n(All
# India)", "location\n-based platform"). Note "-" only counts here when it
# is glued directly to the next character (no space) — a "- " with a space
# is caught by _BULLET_PREFIX_RE above and treated as a real bullet instead.
_CONTINUATION_START_RE = re.compile(r"^\s*(?:\d|[(\[{&,.]|-(?!\s))")

# A previous line ending in one of these words is almost certainly not
# finished yet ("... organized by Microsoft and" / "... ranked 1st in") —
# used to force-merge a wrapped continuation even when the next line
# happens to start with a capital letter (e.g. a proper noun).
_DANGLING_END_RE = re.compile(
    r"\b(and|or|for|at|by|with|of|in|to|from|on|the|a|an|among|between)$", re.I
)

_SENTENCE_END_CHARS = (".", "!", "?", ":")

# ── keyword vocabulary (requirement #11) ─────────────────────────────────────
_ACHIEVEMENT_KEYWORDS = [
    "won", "winner", "finalist", "semi-finalist", "semifinalist", "award",
    "awarded", "achievement", "certified", "certification", "certificate",
    "scholarship", "patent", "publication", "published", "hackathon",
    "rank", "ranked", "ranking", "merit", "gold medal", "silver medal",
    "bronze medal", "recognition", "honor", "honour", "accomplishment",
    "distinction", "medal", "trophy",
    "1st place", "2nd place", "3rd place", "first place", "second place", "third place",
]
_KEYWORD_RE = re.compile(r"\b(" + "|".join(re.escape(k) for k in _ACHIEVEMENT_KEYWORDS) + r")\b", re.I)

# Signals that a line is describing a ROLE (extracurricular, leadership, or
# a plain participant credit) rather than an achievement, even if it
# physically sits inside an "Achievements" heading on a loosely-formatted
# resume (requirement #9). E.g. "Locus Team Member - Worked on a
# location-based community platform" belongs in Experience/Activities, not
# Achievements — it describes a position held, not something won or earned.
_ROLE_ONLY_RE = re.compile(
    r"\b(team member|club member|society member|committee member|"
    r"volunteer(?:ed|ing)?|member of|participated in|participant|attended|"
    r"hobby|hobbies|nss|ncc|cultural club|sports club|organizing member|"
    r"coordinator|organizer)\b",
    re.I,
)

# If one of the ROLE_ONLY phrases above co-occurs with a genuinely strong
# achievement keyword, the line is kept anyway — e.g. "Volunteer of the
# Year Award" or "Selected as Coordinator among 500 applicants" really is
# an achievement, not just a role credit.
_STRONG_ACHIEVEMENT_RE = re.compile(
    r"\b(winner|award(?:ed)?|selected|finalist|ranked|rank|medal|scholarship|certified)\b",
    re.I,
)

# Canonical section keys this extractor reads from. This assumes the same
# SectionParser aliasing used elsewhere in the project, where headings like
# "Awards", "Honors", "Recognition", "Key Achievements" etc. are already
# normalized to the "achievements" key, and "Certifications"/"Publications"
# are their own canonical keys. If your SectionParser uses different key
# names, update this tuple (see note at the bottom of the file).
_ACHIEVEMENT_SECTION_KEYS = ("achievements", "certifications", "publications")

# When no achievement-ish heading exists at all, we fall back to scanning
# the full resume text — but we must not re-mine content that already
# belongs to other sections (that's the #10 false-positive requirement).
_EXCLUDE_SECTION_KEYS = ("experience", "projects", "education", "skills", "activities", "contact", "summary")

_MIN_WORDS = 3


class AchievementExtractor:
    def extract(self, sections: dict[str, str], text: str) -> list[str]:
        block_text = "\n".join(
            sections.get(key, "") for key in _ACHIEVEMENT_SECTION_KEYS if sections.get(key)
        )

        if block_text.strip():
            entries = self._parse_block(block_text)
        else:
            # No achievements/certifications/publications heading was found
            # anywhere in the resume — fall back to keyword-based detection
            # over the raw text (requirement #14).
            entries = self._fallback_from_raw_text(sections, text)

        return self._dedupe(entries)

    # ------------------------------------------------------------------
    # Parsing a known achievements/certifications/publications block
    # ------------------------------------------------------------------

    def _parse_block(self, block_text: str) -> list[str]:
        merged = self._merge_wrapped_lines(block_text.splitlines())
        normalized = [self._normalize(line) for line in merged]
        return [line for line in normalized if self._is_valid_achievement(line)]

    def _merge_wrapped_lines(self, raw_lines: list[str]) -> list[str]:
        """
        Reconstruct full achievement entries out of raw lines, handling:
          - bulleted lists (each bullet = one entry)
          - numbered/lettered lists
          - blank-line-separated plain text (each paragraph = one entry)
          - wrapped plain text with NO bullets and NO blank lines, where a
            long achievement description simply word-wraps onto the next
            line with no visual marker at all.

        The hard part is telling a "wrapped continuation" apart from "the
        next, separate, plain-text achievement" when neither bullets nor
        blank lines are present. We use three heuristics together:
          1. The next line starts with a digit, percentage, year, opening
             bracket, "&", comma, period, or dash — a near-certain sign of
             OCR/PDF wrap breaking mid-sentence ("...improved throughput by\n
             75%", "...ranked 1st\n(All India)"). This overrides even a
             sentence-ending previous line, since these tokens essentially
             never start a genuinely new achievement.
          2. Otherwise, a continuation line usually starts with a lowercase
             letter, because a wrap happens mid-sentence, not at a sentence
             start.
          3. Even if the continuation starts with a capital letter (e.g. a
             proper noun right after the wrap point), the PREVIOUS line
             often ends in a dangling conjunction/preposition ("and", "of",
             "by", "for", ...) that gives away it isn't finished yet.
        A blank line is always treated as a hard boundary, since two
        genuinely separate plain-text achievements are almost always
        separated by one.
        """
        merged: list[str] = []
        force_new = True  # start of block always begins a new entry

        for raw in raw_lines:
            if not raw.strip():
                force_new = True
                continue

            is_bullet = bool(_BULLET_PREFIX_RE.match(raw))
            stripped = _BULLET_PREFIX_RE.sub("", raw).strip()
            if not stripped:
                continue

            if merged and not force_new and not is_bullet:
                if _CONTINUATION_START_RE.match(stripped):
                    # Digit/percentage/year/bracket/comma/period lead-in, or
                    # a glued hyphen ("-based"), is a strong OCR/PDF-wrap
                    # signal — merge unconditionally, even if the previous
                    # line happened to end with a sentence-ending character.
                    # No inserted space before a glued hyphen continuation
                    # ("location" + "-based" -> "location-based", not
                    # "location -based").
                    glue = "" if stripped.startswith("-") else " "
                    merged[-1] = f"{merged[-1]}{glue}{stripped}".strip()
                    force_new = False
                    continue
                if not merged[-1].endswith(_SENTENCE_END_CHARS):
                    starts_lower = stripped[0].islower()
                    prev_dangling = bool(_DANGLING_END_RE.search(merged[-1].rstrip(".,;: ")))
                    if starts_lower or prev_dangling:
                        merged[-1] = f"{merged[-1]} {stripped}".strip()
                        force_new = False
                        continue

            merged.append(stripped)
            force_new = False

        return merged

    def _is_valid_achievement(self, line: str) -> bool:
        if not line:
            return False
        if _ROLE_ONLY_RE.search(line) and not _STRONG_ACHIEVEMENT_RE.search(line):
            return False
        if len(line.split()) < _MIN_WORDS:
            # Still keep very short lines if they clearly contain a strong
            # achievement keyword (e.g. "AWS Certified" as a 2-word bullet).
            return bool(_KEYWORD_RE.search(line))
        return True

    # ------------------------------------------------------------------
    # Fallback: no achievements-like heading found anywhere (requirement #14)
    # ------------------------------------------------------------------

    def _fallback_from_raw_text(self, sections: dict[str, str], text: str) -> list[str]:
        excluded_text = "\n".join(sections.get(key, "") for key in _EXCLUDE_SECTION_KEYS if sections.get(key))
        excluded_lines = {
            self._normalize(line) for line in excluded_text.splitlines() if line.strip()
        }

        merged = self._merge_wrapped_lines(text.splitlines())
        candidates = []
        for line in merged:
            normalized = self._normalize(line)
            if not normalized or normalized in excluded_lines:
                continue
            if _ROLE_ONLY_RE.search(normalized) and not _STRONG_ACHIEVEMENT_RE.search(normalized):
                continue
            if len(normalized.split()) < _MIN_WORDS:
                continue
            if _KEYWORD_RE.search(normalized):
                candidates.append(normalized)
        return candidates

    # ------------------------------------------------------------------
    # Normalization + dedup
    # ------------------------------------------------------------------

    def _normalize(self, line: str) -> str:
        line = _BULLET_PREFIX_RE.sub("", line)
        # Normalize common "smart" punctuation to plain ASCII equivalents
        # and collapse whitespace (requirement #13). Deliberately does NOT
        # trim words or truncate content — only formatting is touched, so
        # the full achievement text is preserved (requirement #5).
        line = line.replace("\u2019", "'").replace("\u2018", "'")
        line = line.replace("\u201c", '"').replace("\u201d", '"')
        line = line.replace("\u2013", "-").replace("\u2014", "-")
        line = re.sub(r"\s+", " ", line).strip()
        line = re.sub(r"([.!?]){2,}$", r"\1", line)  # "...." / "!!" -> single mark
        line = line.strip(" -*\t")
        return line

    def _dedupe(self, entries: list[str]) -> list[str]:
        """
        Remove exact and near-duplicate entries while preserving the
        original order (requirement #8) of first occurrence.
        Near-duplicate check catches things like the same certification
        listed once under "Certifications" and again, slightly reworded,
        under "Achievements".
        """
        seen_keys: list[str] = []
        result: list[str] = []
        for entry in entries:
            key = re.sub(r"[^a-z0-9]", "", entry.lower())
            if not key:
                continue
            if any(key == seen or SequenceMatcher(None, key, seen).ratio() > 0.92 for seen in seen_keys):
                continue
            seen_keys.append(key)
            result.append(entry)
        return result
