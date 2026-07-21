from models.schemas import ContactInfo, MatchBreakdown, ResumeProfile
from services.ats_engine import ATSEngine
from services.contact_extractor import ContactExtractor
from services.section_parser import SectionParser
from services.skill_extractor import SkillExtractor


SAMPLE_RESUME = """
Jane Doe
jane@example.com
+1 555 123 4567
https://github.com/janedoe

Technical Skills
ReactJS, NodeJS, Python, PostgreSQL, AWS

Projects
Resume Matcher
Built a FastAPI and React dashboard using NLP and AWS deployment.

Education
B.Tech Computer Science
Example University
CGPA: 8.8/10
2025
"""


def test_section_and_skill_extraction():
    sections = SectionParser().parse(SAMPLE_RESUME)
    skills = SkillExtractor().extract(SAMPLE_RESUME, sections)
    assert sections["skills"]
    assert "React" in skills.all
    assert "Node.js" in skills.all
    assert "AWS" in skills.cloud


def test_contact_extraction():
    contact = ContactExtractor().extract(SAMPLE_RESUME, ["https://github.com/janedoe"])
    assert contact.email == "jane@example.com"
    assert contact.github == "https://github.com/janedoe"


def test_ats_shape():
    sections = SectionParser().parse(SAMPLE_RESUME)
    skills = SkillExtractor().extract(SAMPLE_RESUME, sections)
    profile = ResumeProfile(
        raw_text=SAMPLE_RESUME,
        sections=sections,
        contact=ContactInfo(email="jane@example.com", phone="+1 555 123 4567"),
        skills=skills,
    )
    match = MatchBreakdown(
        skill_match=80,
        project_match=70,
        experience_match=50,
        education_match=80,
        achievement_match=30,
        overall=65,
    )
    score = ATSEngine().score(profile, "React Node AWS developer", match, {"missing_skills": []})
    assert 0 <= score["score"] <= 100
