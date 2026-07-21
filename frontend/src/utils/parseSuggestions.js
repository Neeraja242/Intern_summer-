const CATEGORY_PATTERN = /^\[(Skills|Projects|Resume|ATS|Career|Interview)\]\s*(.*)$/i;

const CATEGORY_MAP = {
  skills: "skills",
  projects: "projects",
  resume: "resume",
  ats: "ats",
  career: "career",
  interview: "interview",
};

export function parseSuggestions(suggestions = []) {
  const categorized = {
    skills: [],
    projects: [],
    resume: [],
    ats: [],
    career: [],
    interview: [],
    learningRoadmap: [],
    uncategorized: [],
  };

  for (const item of suggestions) {
    const match = item.match(CATEGORY_PATTERN);
    if (match) {
      const key = CATEGORY_MAP[match[1].toLowerCase()];
      categorized[key]?.push(match[2].trim());
    } else {
      categorized.uncategorized.push(item);
    }
  }

  return categorized;
}

export function extractCertifications(careerSuggestions = []) {
  return careerSuggestions
    .filter((item) => /certif|certificate|professional/i.test(item))
    .slice(0, 6);
}

export function extractInterviewQuestions(interviewSuggestions = []) {
  return interviewSuggestions
    .filter((item) => /question|expect|prepare|probe|story|star/i.test(item))
    .slice(0, 8);
}

export function extractHrQuestions(interviewSuggestions = [], careerSuggestions = []) {
  const combined = [...interviewSuggestions, ...careerSuggestions];
  return combined
    .filter((item) => /team|company|culture|role|roadmap|sprint|apply/i.test(item))
    .slice(0, 6);
}

export function extractMissingKeywords(atsSuggestions = [], missingSkills = []) {
  const fromAts = atsSuggestions
    .flatMap((item) => {
      const match = item.match(/missing from your resume:\s*(.+?)\s*—/i);
      return match ? match[1].split(",").map((k) => k.trim()) : [];
    })
    .filter(Boolean);

  if (fromAts.length) return fromAts.slice(0, 12);

  return missingSkills.map((item) => item.skill).slice(0, 12);
}

export function extractProjectRecommendations(projectSuggestions = []) {
  return projectSuggestions.slice(0, 6);
}
