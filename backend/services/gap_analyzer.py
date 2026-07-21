"""
GapAnalyzer (production-quality revision)

Same public architecture as the original:
  - class GapAnalyzer(skill_extractor)
  - .analyze(profile, job_description) -> dict
  - ._prioritize(...), ._missing_project_domains(...), ._roadmap(...) kept as
    private helper names so anything already calling into them (tests, other
    services) keeps working.

CHANGELOG (original 1-11 notes preserved, new fixes appended as 12-15):

1. Priority assignment logic — sentence-local keyword matching instead of
   scanning the whole JD as one blob.
2. Duplicates / case-insensitivity — `_normalize_skills` dedupes
   case-insensitively while preserving first-seen display casing.
3. Matched + missing skills — `analyze()` returns "matched_skills" too.
4. Gap percentage — safe against ZeroDivisionError.
5. Roadmap personalization — priority-ordered, gap-size-aware messaging.
6. Project-domain detection — looks at name + description + technologies.
7-10. SOLID structure, injectable config, backward-compatible keys.
11. SKILL_SYNONYM_GROUPS — synonym/alias-aware matching (DSA vs "Data
    Structures and Algorithms", etc.) so equivalent skills aren't
    wrongly reported as gaps.

12. Display-name casing (NEW)
    OLD: `area.title()` was used for both missing_experience and
         missing_project_domains. Python's `.title()` capitalizes after
         EVERY non-letter character, so "ci/cd".title() -> "Ci/Cd" instead
         of "CI/CD". This produced inconsistent casing for the same skill
         across different parts of the response (e.g. "CI/CD" in
         missing_skills vs "Ci/Cd" in missing_experience).
    NEW: `_DISPLAY_OVERRIDES` + `_display_case()` special-case known
         acronyms/compounds and fall back to `.title()` otherwise. Fully
         injectable via the constructor, same pattern as the other keyword
         lists.

13. Composite/merged skill artifacts (NEW)
    OLD: nothing guarded against an upstream extractor emitting a merged
         string like "CD Pipelines Nginx API" (multiple real skills glued
         into one bogus "skill").
    NEW: `_drop_composite_artifacts()` flags and removes any extracted
         skill that is 3+ words long AND contains 2+ OTHER already-known
         skills as whole-word substrings - a strong signal of a
         concatenation bug rather than a genuine single skill.

14. Cross-list duplication between missing_skills and missing_experience (NEW)
    OLD: `experience_areas` (e.g. "agile") and the skill extractor's output
         are independent taxonomies with no cross-check, so the exact same
         gap (e.g. "Agile") could appear once in missing_skills and again
         in missing_experience, then again as two separate roadmap lines.
    NEW: missing_experience now excludes any area that's already reported
         as a missing skill, so each real gap is only surfaced once.

15. Roadmap silently dropping High Priority items (NEW)
    OLD: `ordered_skills[:5]` — if there were more than 5 High Priority
         skills, the extras were silently dropped from the roadmap with no
         indication anything was left out.
    NEW: ALL High Priority items are guaranteed a roadmap line; only the
         remaining slots (if any) are filled with Medium/Low priority
         items, and a summary line notes how many more gaps exist beyond
         what's itemized.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field

from models.schemas import ResumeProfile
from services.skill_extractor import SkillExtractor

# ---------------------------------------------------------------------- #
# NOTE (#11 - fixes "OOP in resume but DSA still shown as missing" style
# bugs): exact string equality is too strict for real-world JDs/resumes.
# SKILL_SYNONYM_GROUPS lets the matcher treat every phrase in a group as
# the SAME skill. Injectable via GapAnalyzer.__init__.
# ---------------------------------------------------------------------- #
SKILL_SYNONYM_GROUPS: list[list[str]] = [
    ["dsa", "data structures and algorithms", "data structures & algorithms", "data structures"],
    ["oop", "oops", "object oriented programming", "object-oriented programming", "object oriented design"],
    ["js", "javascript"],
    ["ts", "typescript"],
    ["ml", "machine learning"],
    ["dl", "deep learning"],
    ["ai", "artificial intelligence"],
    ["nlp", "natural language processing"],
    ["cv", "computer vision"],
    ["db", "database", "databases"],
    ["sql", "structured query language"],
    ["ci/cd", "ci cd", "continuous integration and continuous deployment", "continuous integration", "continuous delivery"],
    ["k8s", "kubernetes"],
    ["api", "apis", "application programming interface", "restful api", "rest api", "rest"],
    ["ui", "user interface"],
    ["ux", "user experience"],
    ["oo", "object oriented"],
]

EXPERIENCE_AREAS = [
    "cloud deployment",
    "api development",
    "database design",
    "testing",
    "ci/cd",
    "system design",
    "machine learning",
    "data analysis",
    "microservices",
    "agile",
]

CERTIFICATIONS = ["AWS Certified", "Azure Fundamentals", "Google Cloud Certified", "Scrum", "TensorFlow"]

PROJECT_DOMAINS = ["e-commerce", "dashboard", "analytics", "chatbot", "recommendation", "deployment", "automation"]

HIGH_PRIORITY_PHRASES = [
    "required", "must have", "must-have", "mandatory", "essential",
    "minimum qualification", "strong proficiency", "strong knowledge of",
    "expert in", "hands-on experience with",
]
LOW_PRIORITY_PHRASES = [
    "preferred", "nice to have", "nice-to-have", "bonus", "plus",
    "advantageous", "good to have", "a plus",
]

_PRIORITY_RANK = {"Low Priority": 0, "Medium Priority": 1, "High Priority": 2}

# Splits the JD into sentence/line-sized chunks so keyword matching stays
# local to where the skill is actually mentioned.
_SENTENCE_SPLIT_RE = re.compile(r"[\n\r]+|(?<=[.!?;])\s+")

# NOTE (#12): known acronyms/compounds that `.title()` would otherwise
# mangle (e.g. "ci/cd".title() -> "Ci/Cd"). Injectable via the constructor
# so callers can extend this for other job families without editing the
# file.
DISPLAY_OVERRIDES: dict[str, str] = {
    "ci/cd": "CI/CD",
    "api": "API",
    "api development": "API Development",
    "ui": "UI",
    "ux": "UX",
    "aws": "AWS",
    "sql": "SQL",
    "dsa": "DSA",
    "oop": "OOP",
    "ml": "ML",
    "ai": "AI",
    "nlp": "NLP",
    "db": "DB",
}


@dataclass
class SkillMatch:
    """Small value object for a prioritized skill - clearer than a bare dict
    while still being trivially convertible to one for API compatibility."""
    skill: str
    priority: str

    def to_dict(self) -> dict:
        return {"skill": self.skill, "priority": self.priority}


class GapAnalyzer:
    def __init__(
        self,
        skill_extractor: SkillExtractor,
        experience_areas: list[str] | None = None,
        certifications: list[str] | None = None,
        project_domains: list[str] | None = None,
        high_priority_phrases: list[str] | None = None,
        low_priority_phrases: list[str] | None = None,
        skill_synonym_groups: list[list[str]] | None = None,
        display_overrides: dict[str, str] | None = None,
        fuzzy_match_threshold: float = 0.87,
        roadmap_high_priority_unlimited: bool = True,
        roadmap_max_items: int = 5,
    ) -> None:
        self.skill_extractor = skill_extractor
        self.experience_areas = experience_areas or EXPERIENCE_AREAS
        self.certifications = certifications or CERTIFICATIONS
        self.project_domains = project_domains or PROJECT_DOMAINS
        self.high_priority_phrases = [p.lower() for p in (high_priority_phrases or HIGH_PRIORITY_PHRASES)]
        self.low_priority_phrases = [p.lower() for p in (low_priority_phrases or LOW_PRIORITY_PHRASES)]

        # NOTE (#11): pre-build phrase -> group_id lookup once.
        self._synonym_groups = skill_synonym_groups or SKILL_SYNONYM_GROUPS
        self._alias_index: dict[str, int] = {}
        for group_id, group in enumerate(self._synonym_groups):
            for phrase in group:
                self._alias_index[phrase.lower().strip()] = group_id
        self.fuzzy_match_threshold = fuzzy_match_threshold

        # NOTE (#12): injectable display-name overrides.
        self._display_overrides = {
            k.lower(): v for k, v in (display_overrides or DISPLAY_OVERRIDES).items()
        }

        # NOTE (#15): roadmap sizing behavior, injectable.
        self.roadmap_high_priority_unlimited = roadmap_high_priority_unlimited
        self.roadmap_max_items = roadmap_max_items

    # ------------------------------------------------------------------ #
    # Public entry point (unchanged signature)
    # ------------------------------------------------------------------ #
    def analyze(self, profile: ResumeProfile, job_description: str) -> dict:
        jd_skills_raw = self.skill_extractor.find_skills(job_description)
        resume_skills_raw = list(profile.skills.all)

        # NOTE (#2): dedupe + case-insensitive comparison.
        jd_skills = self._normalize_skills(jd_skills_raw)
        resume_skills_norm = self._normalize_skills(resume_skills_raw)

        # NOTE (#13): drop merged/concatenated skill artifacts from the
        # extractor (e.g. "CD Pipelines Nginx API") before they get
        # reported as a fake compound skill.
        jd_skills = self._drop_composite_artifacts(jd_skills)

        jd_lower = job_description.lower()
        resume_lower = profile.raw_text.lower()

        missing_skills = [
            s for s in jd_skills if not self._skill_is_present(s, resume_skills_norm, resume_lower)
        ]
        matched_skills = [
            s for s in jd_skills if self._skill_is_present(s, resume_skills_norm, resume_lower)
        ]

        # NOTE (#14): dedupe experience areas against already-missing
        # skills so the same gap isn't reported twice (e.g. "Agile" showing
        # up in both missing_skills and missing_experience).
        missing_skill_keys = {s.lower() for s in missing_skills}
        missing_experience = [
            self._display_case(area)
            for area in self.experience_areas
            if area in jd_lower and area not in resume_lower and area.lower() not in missing_skill_keys
        ]

        missing_certifications = [
            cert
            for cert in self.certifications
            if cert.lower() in jd_lower and cert.lower() not in resume_lower
        ]
        missing_project_domains = self._missing_project_domains(jd_lower, profile)

        prioritized = self._prioritize(missing_skills, job_description)

        total_required = len(jd_skills)
        gap_percentage = round((len(missing_skills) / total_required) * 100, 1) if total_required else 0.0

        roadmap = self._roadmap(
            prioritized, missing_experience, missing_project_domains, missing_certifications, gap_percentage
        )

        return {
            "missing_skills": [m.to_dict() if isinstance(m, SkillMatch) else m for m in prioritized],
            "missing_experience": missing_experience,
            "missing_project_domains": missing_project_domains,
            "missing_certifications": missing_certifications,
            "roadmap": roadmap,
            "matched_skills": matched_skills,
            "gap_percentage": gap_percentage,
        }

    # ------------------------------------------------------------------ #
    # Skill normalization (#2)
    # ------------------------------------------------------------------ #
    @staticmethod
    def _normalize_skills(skills: list[str]) -> list[str]:
        """Dedupe case-insensitively while keeping first-seen original casing."""
        seen: dict[str, str] = {}
        for raw in skills:
            if not raw:
                continue
            key = raw.strip().lower()
            if key and key not in seen:
                seen[key] = raw.strip()
        return list(seen.values())

    # ------------------------------------------------------------------ #
    # Composite/merged skill artifact filtering (#13)
    # ------------------------------------------------------------------ #
    def _drop_composite_artifacts(self, skills: list[str]) -> list[str]:
        """Defensive filter: if the extractor emits a merged string like
        'CD Pipelines Nginx API' that contains 2+ OTHER skills already in
        the list as whole-word substrings, treat it as a parsing artifact
        and drop it rather than reporting a fake compound skill.
        """
        lowered = [s.lower() for s in skills]
        cleaned = []
        for skill, skill_lower in zip(skills, lowered):
            others_contained = 0
            for other in lowered:
                if other == skill_lower:
                    continue
                if re.search(rf"\b{re.escape(other)}\b", skill_lower):
                    others_contained += 1
            # 3+ words AND contains 2+ other known skills => almost
            # certainly a concatenation bug, not a real single skill.
            if len(skill.split()) >= 3 and others_contained >= 2:
                continue
            cleaned.append(skill)
        return cleaned

    # ------------------------------------------------------------------ #
    # Display-name casing (#12)
    # ------------------------------------------------------------------ #
    def _display_case(self, phrase: str) -> str:
        """Title-case a phrase, but respect known acronyms/overrides instead
        of blindly capitalizing after every non-letter character (the cause
        of bugs like "ci/cd".title() -> "Ci/Cd")."""
        key = phrase.strip().lower()
        if key in self._display_overrides:
            return self._display_overrides[key]
        return phrase.title()

    # ------------------------------------------------------------------ #
    # Skill matching - synonym-aware, raw-text fallback, fuzzy (#11)
    # ------------------------------------------------------------------ #
    def _skill_is_present(self, skill: str, resume_skills_norm: list[str], resume_text_lower: str) -> bool:
        skill_norm = skill.lower().strip()
        resume_set = {s.lower().strip() for s in resume_skills_norm}

        if skill_norm in resume_set:
            return True

        skill_group = self._alias_index.get(skill_norm)
        if skill_group is not None:
            for resume_skill in resume_set:
                if self._alias_index.get(resume_skill) == skill_group:
                    return True
            for phrase in self._synonym_groups[skill_group]:
                if self._phrase_in_text(phrase, resume_text_lower):
                    return True

        if self._phrase_in_text(skill_norm, resume_text_lower):
            return True

        for resume_skill in resume_set:
            ratio = difflib.SequenceMatcher(None, skill_norm, resume_skill).ratio()
            if ratio >= self.fuzzy_match_threshold:
                return True

        return False

    @staticmethod
    def _phrase_in_text(phrase: str, text_lower: str) -> bool:
        if not phrase:
            return False
        parts = [re.escape(p) for p in re.split(r"[\s\-]+", phrase) if p]
        if not parts:
            return False
        pattern = r"\b" + r"[\s\-]+".join(parts) + r"\b"
        return re.search(pattern, text_lower) is not None

    # ------------------------------------------------------------------ #
    # Priority assignment (#1)
    # ------------------------------------------------------------------ #
    def _prioritize(self, skills: list[str], jd: str) -> list[dict]:
        sentences = [s for s in _SENTENCE_SPLIT_RE.split(jd.lower()) if s.strip()]
        result = []
        for skill in skills:
            priority = self._priority_for_skill(skill, sentences)
            result.append({"skill": skill, "priority": priority})
        return result

    def _priority_for_skill(self, skill: str, sentences: list[str]) -> str:
        skill_pattern = re.compile(rf"\b{re.escape(skill.lower())}\b")
        best = "Medium Priority"
        best_rank = _PRIORITY_RANK[best]

        for sentence in sentences:
            if not skill_pattern.search(sentence):
                continue

            candidate = None
            if any(phrase in sentence for phrase in self.high_priority_phrases):
                candidate = "High Priority"
            elif any(phrase in sentence for phrase in self.low_priority_phrases):
                candidate = "Low Priority"

            if candidate and _PRIORITY_RANK[candidate] > best_rank:
                best = candidate
                best_rank = _PRIORITY_RANK[candidate]

        return best

    # ------------------------------------------------------------------ #
    # Project domain detection (#6)
    # ------------------------------------------------------------------ #
    def _missing_project_domains(self, jd_lower: str, profile: ResumeProfile) -> list[str]:
        project_text_parts = []
        for project in profile.projects:
            name = getattr(project, "name", "") or ""
            description = getattr(project, "description", "") or ""
            technologies = getattr(project, "technologies", None) or []
            if isinstance(technologies, str):
                technologies = [technologies]
            project_text_parts.append(" ".join([name, description, " ".join(technologies)]))

        project_text = " ".join(project_text_parts).lower()
        return [
            self._display_case(domain)
            for domain in self.project_domains
            if domain in jd_lower and domain not in project_text
        ]

    # ------------------------------------------------------------------ #
    # Roadmap generation (#5, #15)
    # ------------------------------------------------------------------ #
    def _roadmap(
        self,
        missing_skills: list[dict],
        missing_experience: list[str],
        missing_project_domains: list[str],
        missing_certifications: list[str],
        gap_percentage: float = 0.0,
    ) -> list[str]:
        roadmap = []

        ordered_skills = sorted(
            missing_skills, key=lambda item: _PRIORITY_RANK.get(item["priority"], 1), reverse=True
        )

        # NOTE (#15): guarantee every High Priority skill gets a roadmap
        # line; only spend remaining slots on Medium/Low priority items.
        high = [i for i in ordered_skills if i["priority"] == "High Priority"]
        rest = [i for i in ordered_skills if i["priority"] != "High Priority"]

        if self.roadmap_high_priority_unlimited:
            remaining_slots = max(0, self.roadmap_max_items - len(high))
            shown = high + rest[:remaining_slots]
        else:
            shown = ordered_skills[: self.roadmap_max_items]

        for item in shown:
            tag = f"[{item['priority']}]"
            roadmap.append(
                f"{tag} Build one focused mini-project using {item['skill']} and add measurable outcomes."
            )

        remaining = len(ordered_skills) - len(shown)
        if remaining > 0:
            roadmap.append(
                f"...and {remaining} more skill gap(s) not itemized above - see missing_skills for the full list."
            )

        for area in missing_experience[:3]:
            roadmap.append(f"Add experience evidence for {area}, preferably with deployment or business impact.")

        for domain in missing_project_domains[:2]:
            roadmap.append(f"Create or document a {domain} project aligned with the target role.")

        for cert in missing_certifications[:2]:
            roadmap.append(f"Consider completing {cert} if this job family appears repeatedly in your targets.")

        if gap_percentage >= 60:
            roadmap.append(
                "Your skill gap is large for this role - consider a structured 4-6 week upskilling "
                "plan covering the High Priority items above before applying."
            )
        elif gap_percentage >= 30:
            roadmap.append(
                "You're moderately aligned with this role - focus first on the High Priority skills "
                "above, they'll close most of the gap."
            )
        elif ordered_skills:
            roadmap.append(
                "You're close to a strong match - the remaining items above are quick wins to round out your profile."
            )

        return roadmap