const STOPWORDS = new Set([
  "the", "and", "for", "with", "you", "your", "our", "are", "will", "have",
  "this", "that", "from", "who", "what", "into", "able", "team", "role",
  "work", "years", "year", "experience", "job", "using", "use", "including",
  "strong", "good", "such", "etc", "all", "any", "can", "must", "should",
]);

function extractKeywords(text, topN = 20) {
  const words = (text || "").match(/[A-Za-z][A-Za-z0-9+.#/-]{1,}/g) || [];
  const counts = {};

  for (const word of words) {
    const lowered = word.toLowerCase();
    if (STOPWORDS.has(lowered) || lowered.length < 3) continue;
    counts[lowered] = (counts[lowered] || 0) + 1;
  }

  return Object.entries(counts)
    .sort((a, b) => b[1] - a[1])
    .slice(0, topN)
    .map(([word]) => word);
}

export function computeGapPercentage(result) {
  const missing = result?.missing_skills?.length || 0;
  const profileSkills = result?.profile?.skills?.all?.length || 0;
  const total = missing + profileSkills;
  if (!total) return 0;
  return Math.round((missing / total) * 100);
}

export function computeResumeStrength(result) {
  const breakdown = result?.match_breakdown || {};
  const atsBreakdown = result?.ats_breakdown || {};
  const matchAvg =
    (breakdown.skill_match +
      breakdown.project_match +
      breakdown.experience_match +
      breakdown.education_match +
      breakdown.achievement_match) /
    5;
  const atsAvg =
    Object.values(atsBreakdown).reduce((sum, val) => sum + val, 0) /
    Math.max(Object.keys(atsBreakdown).length, 1);

  return Math.round(matchAvg * 0.6 + atsAvg * 0.4);
}

export function deriveStrengths(result) {
  const strengths = [];
  const breakdown = result?.match_breakdown || {};

  if (breakdown.skill_match >= 75) strengths.push("Strong skill alignment with the job description.");
  if (breakdown.project_match >= 75) strengths.push("Projects demonstrate relevant domain experience.");
  if (breakdown.experience_match >= 75) strengths.push("Experience depth matches role expectations.");
  if (breakdown.education_match >= 75) strengths.push("Educational background fits the role requirements.");
  if (result?.ats_score >= 80) strengths.push("Resume structure is ATS-friendly.");
  if (result?.profile?.contact?.github) strengths.push("GitHub profile link helps recruiters verify work.");
  if (result?.profile?.contact?.linkedin) strengths.push("LinkedIn presence adds professional credibility.");

  if (!strengths.length) {
    strengths.push("Solid foundation — targeted improvements can significantly boost fit.");
  }

  return strengths.slice(0, 6);
}

export function deriveWeaknesses(result) {
  const weaknesses = [];
  const breakdown = result?.match_breakdown || {};

  if (breakdown.experience_match < 60) weaknesses.push("Experience depth is below what this role expects.");
  if (breakdown.project_match < 60) weaknesses.push("Projects don't strongly mirror the job's core use cases.");
  if (breakdown.skill_match < 60) weaknesses.push("Several must-have skills from the JD are missing.");
  if (result?.ats_score < 70) weaknesses.push("ATS compatibility needs improvement.");
  if (!result?.profile?.contact?.linkedin && !result?.profile?.contact?.github) {
    weaknesses.push("Missing LinkedIn/GitHub links reduces recruiter trust.");
  }

  for (const item of result?.missing_skills?.slice(0, 3) || []) {
    weaknesses.push(`Gap in ${item.skill} (${item.priority}).`);
  }

  return [...new Set(weaknesses)].slice(0, 8);
}

export function deriveSuitableRoles(result, jobDescription) {
  const skills = result?.profile?.skills?.all || [];
  const keywords = extractKeywords(jobDescription, 8);
  const roles = [];

  if (skills.some((s) => /react|frontend|vue|angular/i.test(s))) roles.push("Frontend Developer");
  if (skills.some((s) => /node|fastapi|django|backend|spring/i.test(s))) roles.push("Backend Developer");
  if (skills.some((s) => /aws|azure|gcp|docker|kubernetes/i.test(s))) roles.push("Cloud / DevOps Engineer");
  if (skills.some((s) => /machine learning|nlp|tensorflow|pytorch/i.test(s))) roles.push("ML Engineer");
  if (skills.some((s) => /sql|spark|airflow|data/i.test(s))) roles.push("Data Engineer");

  if (keywords.includes("full") || keywords.includes("stack")) roles.push("Full Stack Developer");
  if (!roles.length) roles.push("Software Engineer", "Associate Developer");

  return [...new Set(roles)].slice(0, 5);
}

export function deriveSuitableCompanies(result) {
  const skills = (result?.profile?.skills?.all || []).join(" ").toLowerCase();
  const companies = [];

  if (/aws|cloud|kubernetes|docker/.test(skills)) {
    companies.push("Amazon Web Services", "Microsoft Azure teams", "Google Cloud partners");
  }
  if (/react|node|typescript/.test(skills)) {
    companies.push("Product-led SaaS startups", "Fintech scale-ups");
  }
  if (/python|fastapi|django/.test(skills)) {
    companies.push("AI/ML product companies", "Enterprise software firms");
  }

  if (!companies.length) {
    companies.push("Mid-size tech companies", "Product startups", "IT services with modern stacks");
  }

  return companies.slice(0, 5);
}

export function estimateSalaryRange(result, jobDescription) {
  const score = result?.match_score || 0;
  const jd = jobDescription.toLowerCase();
  let base = 6;
  let spread = 4;

  if (/senior|lead|architect|5\+|6\+/.test(jd)) {
    base = 14;
    spread = 8;
  } else if (/mid|2\+|3\+/.test(jd)) {
    base = 10;
    spread = 6;
  }

  const adjustment = Math.round((score - 50) / 10);
  const low = Math.max(3, base + adjustment - 1);
  const high = low + spread;

  return `₹${low}–${high} LPA (estimated based on match score & JD seniority)`;
}

export function buildRadarData(result) {
  return [
    { subject: "Skills", value: result.skill_match, fullMark: 100 },
    { subject: "Projects", value: result.project_match, fullMark: 100 },
    { subject: "Experience", value: result.experience_match, fullMark: 100 },
    { subject: "Education", value: result.education_match, fullMark: 100 },
    { subject: "Achievements", value: result.achievement_match, fullMark: 100 },
  ];
}

export function buildMatchBarData(result) {
  return [
    { name: "Skills", value: result.skill_match },
    { name: "Projects", value: result.project_match },
    { name: "Experience", value: result.experience_match },
    { name: "Education", value: result.education_match },
    { name: "Achievements", value: result.achievement_match },
  ];
}

export function buildAtsPieData(result) {
  return Object.entries(result?.ats_breakdown || {}).map(([key, value]) => ({
    name: key.replaceAll("_", " ").replace(/\b\w/g, (c) => c.toUpperCase()),
    value,
  }));
}
