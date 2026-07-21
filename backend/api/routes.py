from fastapi import APIRouter, File, Form, UploadFile

from services.analysis_service import AnalysisService

router = APIRouter()
analysis_service = AnalysisService()


@router.post("/analyze")
async def analyze_resume(
    resume: UploadFile = File(...),
    job_description: str = Form(...),
) -> dict:
    return await analysis_service.analyze(resume, job_description)


@router.post("/ats")
async def ats_score(
    resume: UploadFile = File(...),
    job_description: str = Form(...),
) -> dict:
    result = await analysis_service.analyze(resume, job_description, include_llm=False)
    return {"ats_score": result["ats_score"], "ats_breakdown": result["ats_breakdown"]}


@router.post("/match")
async def match_score(
    resume: UploadFile = File(...),
    job_description: str = Form(...),
) -> dict:
    result = await analysis_service.analyze(resume, job_description, include_llm=False)
    return {
        "match_score": result["match_score"],
        "skill_match": result["skill_match"],
        "project_match": result["project_match"],
        "experience_match": result["experience_match"],
        "education_match": result["education_match"],
        "achievement_match": result["achievement_match"],
        "match_breakdown": result["match_breakdown"],
    }


@router.post("/gap-analysis")
async def gap_analysis(
    resume: UploadFile = File(...),
    job_description: str = Form(...),
) -> dict:
    result = await analysis_service.analyze(resume, job_description, include_llm=False)
    return {
        "missing_skills": result["missing_skills"],
        "missing_experience": result["missing_experience"],
        "missing_project_domains": result["missing_project_domains"],
        "roadmap": result["roadmap"],
    }


@router.post("/suggestions")
async def suggestions(
    resume: UploadFile = File(...),
    job_description: str = Form(...),
) -> dict:
    result = await analysis_service.analyze(resume, job_description, include_llm=True)
    return {"llm_suggestions": result["llm_suggestions"]}
