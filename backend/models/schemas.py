from pydantic import BaseModel, Field


class ContactInfo(BaseModel):
    name: str | None = None
    email: str | None = None
    phone: str | None = None
    linkedin: str | None = None
    github: str | None = None
    portfolio: str | None = None


class EducationItem(BaseModel):
    college: str | None = None
    degree: str | None = None
    minor_degree: str | None = None
    cgpa: str | None = None
    graduation_years: list[str] = Field(default_factory=list)


class ExperienceItem(BaseModel):
    company_name: str | None = None
    role: str | None = None
    duration: str | None = None
    responsibilities: list[str] = Field(default_factory=list)


class ProjectItem(BaseModel):
    name: str | None = None
    technologies: list[str] = Field(default_factory=list)
    description: str | None = None

    github_url: str | None = None
    live_url: str | None = None
    impact: list[str] = Field(default_factory=list)
    date_range: str | None = None


class SkillInventory(BaseModel):
    all: list[str] = Field(default_factory=list)
    frontend: list[str] = Field(default_factory=list)
    backend: list[str] = Field(default_factory=list)
    database: list[str] = Field(default_factory=list)
    cloud: list[str] = Field(default_factory=list)
    devops: list[str] = Field(default_factory=list)
    ai_ml: list[str] = Field(default_factory=list)
    security: list[str] = Field(default_factory=list)  
    tools: list[str] = Field(default_factory=list)


class ResumeProfile(BaseModel):
    raw_text: str
    links: list[str] = Field(default_factory=list)
    sections: dict[str, str] = Field(default_factory=dict)
    contact: ContactInfo
    skills: SkillInventory
    education: list[EducationItem] = Field(default_factory=list)
    experience: list[ExperienceItem] = Field(default_factory=list)
    projects: list[ProjectItem] = Field(default_factory=list)
    achievements: list[str] = Field(default_factory=list)


class MatchBreakdown(BaseModel):
    skill_match: float
    project_match: float
    experience_match: float
    education_match: float
    achievement_match: float
    overall: float
