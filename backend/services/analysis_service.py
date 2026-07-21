import logging

from fastapi import UploadFile

from models.schemas import ResumeProfile
from services.achievement_extractor import AchievementExtractor
from services.ats_engine import ATSEngine
from services.contact_extractor import ContactExtractor
from services.education_extractor import EducationExtractor
from services.experience_extractor import ExperienceExtractor
from services.gap_analyzer import GapAnalyzer
from services.llm_suggestions import LLMSuggestionEngine
from services.match_engine import MatchEngine
from services.project_extractor import ProjectExtractor
from services.section_parser import SectionParser
from services.skill_extractor import SkillExtractor
from services.text_extractor import TextExtractor

logger = logging.getLogger(__name__)


class AnalysisService:
    def __init__(self) -> None:
        self.text_extractor = TextExtractor()
        self.section_parser = SectionParser()
        self.contact_extractor = ContactExtractor()
        self.skill_extractor = SkillExtractor()
        self.education_extractor = EducationExtractor()
        self.experience_extractor = ExperienceExtractor()
        self.project_extractor = ProjectExtractor(self.skill_extractor)
        self.achievement_extractor = AchievementExtractor()
        self.match_engine = MatchEngine()
        self.gap_analyzer = GapAnalyzer(self.skill_extractor)
        self.ats_engine = ATSEngine()
        self.llm_engine = LLMSuggestionEngine()

    async def analyze(
        self,
        resume: UploadFile,
        job_description: str,
        include_llm: bool = True,
    ) -> dict:
        raw_text, links = await self.text_extractor.extract(resume)
        sections = self.section_parser.parse(raw_text)

        profile = ResumeProfile(
            raw_text=raw_text,
            links=links,
            sections=sections,
            contact=self.contact_extractor.extract(raw_text, links),
            skills=self.skill_extractor.extract(raw_text, sections),
            education=self.education_extractor.extract(sections, raw_text),
            experience=self.experience_extractor.extract(sections, raw_text),
            projects=self.project_extractor.extract(sections, raw_text),
            achievements=self.achievement_extractor.extract(sections, raw_text),
        )

        match = self.match_engine.score(profile, job_description)
        gaps = self.gap_analyzer.analyze(profile, job_description)
        ats = self.ats_engine.score(profile, job_description, match, gaps)
        suggestions: list[str] = []
        if include_llm:
            try:
                suggestions = await self.llm_engine.generate(
                    profile, job_description, match, ats, gaps
                )
            except Exception as exc:  # noqa: BLE001 - analysis must always complete
                logger.exception(
                    "LLM suggestion engine failed during analysis; returning empty suggestions: %s",
                    exc,
                )
                suggestions = []

        return {
            "ats_score": round(ats["score"]),
            "match_score": round(match.overall),
            "skill_match": round(match.skill_match),
            "project_match": round(match.project_match),
            "experience_match": round(match.experience_match),
            "education_match": round(match.education_match),
            "achievement_match": round(match.achievement_match),
            "missing_skills": gaps["missing_skills"],
            "missing_experience": gaps["missing_experience"],
            "missing_project_domains": gaps["missing_project_domains"],
            "roadmap": gaps["roadmap"],
            "llm_suggestions": suggestions,
            "ats_breakdown": ats["breakdown"],
            "match_breakdown": match.model_dump(),
            "profile": profile.model_dump(),
        }
