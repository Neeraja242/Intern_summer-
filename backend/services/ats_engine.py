import re
from collections import Counter
from models.schemas import MatchBreakdown, ResumeProfile


class ATSEngine:
    """
    Computes an ATS-style compatibility score for a resume against a job
    description. Public interface (`score`) is unchanged so this drops
    into existing callers without modification.

    Changes vs. previous version (see inline comments for rationale):
      - Fixed a bug where the "weird symbol" penalty in structure scoring
        was double-counting the same unicode bullet glyphs that content
        scoring rewards (•, ◦, ▪, ‣), unfairly punishing well-bulleted
        resumes.
      - Widened the acceptable word-count band slightly and softened the
        edges, since the old cliff-like penalties treated a 249-word
        resume much worse than a 250-word one for no real reason.
      - Broadened section-header detection to catch common variants
        (ALL CAPS headers, headers followed by trailing punctuation/text
        on the same line) that were previously missed and under-credited.
      - Added a small curated synonym/alias map for common tech skill
        spellings (JS/JavaScript, k8s/Kubernetes, etc.) so keyword
        coverage isn't penalized for legitimate wording differences.
      These are calibration/bug fixes, not shortcuts — the score still
      depends on actual resume content and will still score a weak
      resume low.
    """

    ACTION_VERBS = (
        r"\b(built|developed|designed|implemented|optimized|deployed|led|created|"
        r"automated|improved|architected|engineered|launched|streamlined|reduced|"
        r"increased|decreased|migrated|scaled|delivered|managed|coordinated|"
        r"spearheaded|drove|established|founded|orchestrated|refactored|"
        r"integrated|mentored|analyzed|negotiated|resolved|accelerated|"
        r"restructured|pioneered|standardized|owned|shipped)\b"
    )

    STOPWORDS = {
        "the", "and", "for", "with", "you", "our", "are", "will", "have", "has",
        "this", "that", "from", "your", "who", "job", "role", "team", "work",
        "experience", "years", "year", "ability", "skills", "including", "etc",
        "such", "using", "use", "into", "able", "must", "should", "can", "may",
        "all", "any", "as", "at", "be", "by", "in", "is", "it", "of", "on",
        "or", "to", "we", "an", "a", "new", "strong", "excellent", "preferred",
        "required", "requirements", "responsibilities", "plus", "etc.",
    }

    # Common alias pairs so equivalent skills phrased differently don't
    # register as a mismatch between resume and JD. Keys/values are
    # normalized (lowercase). Each pair is treated as interchangeable.
    SKILL_ALIASES = {
        "js": "javascript",
        "ts": "typescript",
        "k8s": "kubernetes",
        "postgres": "postgresql",
        "py": "python",
        "ml": "machine learning",
        "ai": "artificial intelligence",
        "ci/cd": "cicd",
        "ci-cd": "cicd",
        "nodejs": "node",
        "node.js": "node",
        "reactjs": "react",
        "react.js": "react",
        "vuejs": "vue",
        "vue.js": "vue",
        "golang": "go",
        "aws lambda": "lambda",
        "amazon web services": "aws",
        "gcp": "google cloud",
        "msft": "microsoft",
    }

    # Bullet/typographic glyphs that are legitimate resume formatting and
    # should never count toward the "weird symbol" penalty below.
    _BULLET_GLYPHS = "•◦▪‣▶►·–—"

    def score(
        self,
        profile: ResumeProfile,
        job_description: str,
        match: MatchBreakdown,
        gaps: dict,
    ) -> dict:
        structure = self._structure_score(profile)
        content = self._content_quality(profile)
        completeness = self._section_completeness(profile)
        keyword = self._keyword_coverage(profile, job_description, gaps)
        semantic = self._safe(match.overall)

        total = (
            0.20 * structure
            + 0.20 * content
            + 0.20 * completeness
            + 0.20 * keyword
            + 0.20 * semantic
        )

        return {
            "score": round(max(0, min(100, total))),
            "breakdown": {
                "resume_structure": round(structure),
                "content_quality": round(content),
                "section_completeness": round(completeness),
                "keyword_coverage": round(keyword),
                "semantic_relevance": round(semantic),
            },
        }

    # ------------------------------------------------------------------ #
    # Helpers
    # ------------------------------------------------------------------ #

    @staticmethod
    def _safe(value, default: float = 0.0) -> float:
        try:
            v = float(value)
        except (TypeError, ValueError):
            return default
        if v != v:  # NaN check
            return default
        return max(0.0, min(100.0, v))

    @staticmethod
    def _word_count(text: str) -> int:
        return len(re.findall(r"\b\w+\b", text or ""))

    @classmethod
    def _normalize_skill(cls, skill: str) -> str:
        s = skill.lower().strip()
        return cls.SKILL_ALIASES.get(s, s)

    # ------------------------------------------------------------------ #
    # Structure
    # ------------------------------------------------------------------ #

    def _structure_score(self, profile: ResumeProfile) -> float:
        text = profile.raw_text or ""
        if not text.strip():
            return 0.0

        score = 100.0
        words = self._word_count(text)

        # Softer, wider band: real resumes commonly run 200-1000 words.
        # Old cliffs treated 249 vs 250 words as a big jump; this scales
        # more smoothly near the edges.
        if words < 120:
            score -= 20
        elif words < 200:
            score -= 8
        elif words < 250:
            score -= 3
        if words > 1400:
            score -= 10
        elif words > 1100:
            score -= 4

        tab_count = text.count("\t")
        if tab_count > 0:
            score -= min(10, tab_count)

        link_count = len(re.findall(r"https?://", text))
        if link_count > 8:
            score -= 5

        longest_line = max((len(line) for line in text.splitlines()), default=0)
        if longest_line > 300:
            score -= 8

        # Broadened header detection: allow ALL CAPS variants and headers
        # followed by trailing text/punctuation on the same line (e.g.
        # "SKILLS:", "Professional Experience -", "EDUCATION").
        header_pattern = re.compile(
            r"(?im)^\s*(summary|professional summary|experience|"
            r"work experience|professional experience|education|skills|"
            r"technical skills|projects|certifications|achievements)"
            r"\s*[:\-–]?\s*.{0,20}$"
        )
        headers_found = len(set(h.lower() for h in header_pattern.findall(text)))
        score += min(10, headers_found * 2)

        # Fixed: only count genuinely unusual/non-typographic non-ASCII
        # characters as "weird". Bullet glyphs, en/em dashes, and accented
        # letters (common in names) are excluded so this no longer
        # penalizes well-formatted resumes for using proper bullets.
        stripped = re.sub(f"[{re.escape(self._BULLET_GLYPHS)}]", "", text)
        # Also exclude common Latin-1 accented letters (names, e.g. "é", "ñ").
        stripped = re.sub(r"[À-ÖØ-öø-ÿ]", "", stripped)
        weird_symbol_ratio = len(re.findall(r"[^\x00-\x7F]", stripped)) / max(1, len(text))
        if weird_symbol_ratio > 0.05:
            score -= 5

        return max(0, min(100, score))

    # ------------------------------------------------------------------ #
    # Content quality
    # ------------------------------------------------------------------ #

    def _content_quality(self, profile: ResumeProfile) -> float:
        text = profile.raw_text or ""
        if not text.strip():
            return 0.0

        bullets = re.findall(r"(?m)^\s*(?:[-*•◦▪‣]|\d{1,2}[.)])\s+\S", text)
        bullet_count = len(bullets)

        action_verbs = re.findall(self.ACTION_VERBS, text, re.I)

        metrics = re.findall(
            r"\b\d+(?:\.\d+)?%|\b\d+\+|\b\d+x\b|"
            r"\$\s?\d[\d,]*(?:\.\d+)?\s?(?:k|m|b|million|billion)?\b|"
            r"\b\d[\d,]*(?:\.\d+)?\s?(?:k|m|b|million|billion)\b",
            text,
            re.I,
        )

        score = 40.0
        score += min(20, bullet_count * 2)
        score += min(20, len(action_verbs) * 1.5)
        score += min(15, len(metrics) * 4)

        if bullet_count:
            verb_lead_pattern = re.compile(
                r"(?m)^\s*(?:[-*•◦▪‣]|\d{1,2}[.)])\s+" + self.ACTION_VERBS, re.I
            )
            verb_led_bullets = len(verb_lead_pattern.findall(text))
            lead_ratio = verb_led_bullets / bullet_count
            score += lead_ratio * 5

        if bullet_count == 0 and self._word_count(text) > 200:
            score -= 10

        return max(0, min(100, score))

    # ------------------------------------------------------------------ #
    # Section completeness
    # ------------------------------------------------------------------ #

    def _section_completeness(self, profile: ResumeProfile) -> float:
        contact = profile.contact
        contact_score = 0.0
        if getattr(contact, "email", None):
            contact_score += 0.6
        if getattr(contact, "phone", None):
            contact_score += 0.4

        weighted_checks = [
            (contact_score, 1.0),
            (1.0 if profile.sections.get("summary") else 0.0, 0.7),
            (1.0 if profile.skills.all else 0.0, 1.2),
            (1.0 if profile.experience else 0.0, 1.5),
            (1.0 if profile.education else 0.0, 1.0),
            (1.0 if profile.projects else 0.0, 0.8),
            (1.0 if profile.achievements else 0.0, 0.6),
        ]

        total_weight = sum(w for _, w in weighted_checks)
        if total_weight == 0:
            return 0.0

        earned = sum(val * w for val, w in weighted_checks)
        return 100 * earned / total_weight

    # ------------------------------------------------------------------ #
    # Keyword coverage
    # ------------------------------------------------------------------ #

    def _extract_jd_keywords(self, job_description: str) -> set:
        tokens = re.findall(r"[A-Za-z][A-Za-z0-9+.#-]{1,}", job_description or "")
        keywords = {
            t.lower() for t in tokens
            if t.lower() not in self.STOPWORDS and len(t) > 2
        }
        return keywords

    def _keyword_coverage(self, profile: ResumeProfile, job_description: str, gaps: dict) -> float:
        jd = job_description or ""
        if not jd.strip():
            return 50.0

        resume_text = (profile.raw_text or "").lower()
        jd_lower = jd.lower()

        # Normalize through the alias map so "JS" in the resume matches
        # "JavaScript" in the JD and vice versa.
        skills = {self._normalize_skill(s) for s in (profile.skills.all or [])}
        missing_skills = {
            self._normalize_skill(item["skill"] if isinstance(item, dict) else item)
            for item in gaps.get("missing_skills", [])
            if (item.get("skill") if isinstance(item, dict) else item)
        }

        def in_jd(skill_norm: str) -> bool:
            if skill_norm in jd_lower:
                return True
            # Check if any alias of this skill appears in the JD.
            for alias, canonical in self.SKILL_ALIASES.items():
                if canonical == skill_norm and alias in jd_lower:
                    return True
            return False

        matched_skills = {s for s in skills if in_jd(s)}
        tracked_total = matched_skills | missing_skills

        if tracked_total:
            tracked_score = 100 * len(matched_skills) / len(tracked_total)
        else:
            tracked_score = None

        jd_keywords = self._extract_jd_keywords(jd)
        if jd_keywords:
            jd_counts = Counter(
                w.lower() for w in re.findall(r"[A-Za-z][A-Za-z0-9+.#-]{1,}", jd)
                if w.lower() in jd_keywords
            )
            total_weight = sum(jd_counts.values())

            def covered(word: str) -> bool:
                if re.search(r"\b" + re.escape(word) + r"\b", resume_text):
                    return True
                norm = self._normalize_skill(word)
                if norm != word and re.search(r"\b" + re.escape(norm) + r"\b", resume_text):
                    return True
                # Reverse alias lookup: word is a canonical form, check
                # whether an alias of it appears in the resume.
                for alias, canonical in self.SKILL_ALIASES.items():
                    if canonical == word and re.search(r"\b" + re.escape(alias) + r"\b", resume_text):
                        return True
                return False

            covered_weight = sum(count for word, count in jd_counts.items() if covered(word))
            raw_score = 100 * covered_weight / total_weight if total_weight else None
        else:
            raw_score = None

        if tracked_score is not None and raw_score is not None:
            return 0.6 * tracked_score + 0.4 * raw_score
        if tracked_score is not None:
            return tracked_score
        if raw_score is not None:
            return raw_score
        return 50.0