import React from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  PolarAngleAxis,
  PolarGrid,
  Radar,
  RadarChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  Award,
  Briefcase,
  Building2,
  CircleDollarSign,
  Lightbulb,
  MessageCircleQuestion,
  Route,
  Sparkles,
  Target,
  TrendingDown,
  TrendingUp,
} from "lucide-react";
import { Card, ListItems, SectionTitle, Badge } from "../ui/Card.jsx";
import CircularProgress, { ProgressBar } from "../ui/Progress.jsx";
import {
  buildAtsPieData,
  buildMatchBarData,
  buildRadarData,
  computeGapPercentage,
  computeResumeStrength,
  deriveStrengths,
  deriveWeaknesses,
  deriveSuitableCompanies,
  deriveSuitableRoles,
  estimateSalaryRange,
} from "../../utils/computeMetrics.js";
import {
  extractCertifications,
  extractHrQuestions,
  extractInterviewQuestions,
  extractMissingKeywords,
  extractProjectRecommendations,
  parseSuggestions,
} from "../../utils/parseSuggestions.js";

const PIE_COLORS = ["#6366f1", "#22d3ee", "#34d399", "#fbbf24", "#fb7185", "#a78bfa"];

function SuggestionCard({ icon: Icon, title, items, tone = "brand" }) {
  const toneClasses = {
    brand: "from-brand-500/15 to-accent-violet/10",
    emerald: "from-emerald-500/15 to-accent-cyan/10",
    amber: "from-amber-500/15 to-orange-400/10",
    rose: "from-rose-500/15 to-pink-400/10",
  };

  return (
    <Card className={`bg-gradient-to-br ${toneClasses[tone]}`}>
      <SectionTitle icon={Icon} title={title} />
      <ListItems items={items} emptyText="No suggestions in this category yet." />
    </Card>
  );
}

function priorityTone(priority = "") {
  if (priority.startsWith("High")) return "high";
  if (priority.startsWith("Low")) return "low";
  return "medium";
}

export default React.memo(function ResultsDashboard({ result, jobDescription }) {
  const metrics = React.useMemo(() => {
    const suggestions = parseSuggestions(result.llm_suggestions);
    suggestions.learningRoadmap = result.roadmap || [];

    return {
      gapPercentage: computeGapPercentage(result),
      resumeStrength: computeResumeStrength(result),
      strengths: deriveStrengths(result),
      weaknesses: deriveWeaknesses(result),
      suggestions,
      missingKeywords: extractMissingKeywords(suggestions.ats, result.missing_skills),
      certifications: extractCertifications(suggestions.career),
      projectRecommendations: extractProjectRecommendations(suggestions.projects),
      interviewQuestions: extractInterviewQuestions(suggestions.interview),
      hrQuestions: extractHrQuestions(suggestions.interview, suggestions.career),
      suitableRoles: deriveSuitableRoles(result, jobDescription),
      suitableCompanies: deriveSuitableCompanies(result),
      salaryRange: estimateSalaryRange(result, jobDescription),
      radarData: buildRadarData(result),
      barData: buildMatchBarData(result),
      pieData: buildAtsPieData(result),
    };
  }, [result, jobDescription]);

  return (
    <div className="space-y-6">
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Card gradient className="flex justify-center">
          <CircularProgress value={result.match_score} label="Overall Match" tone="brand" />
        </Card>
        <Card gradient className="flex justify-center">
          <CircularProgress value={result.ats_score} label="ATS Score" tone="emerald" />
        </Card>
        <Card gradient className="flex justify-center">
          <CircularProgress value={metrics.resumeStrength} label="Resume Strength" tone="violet" />
        </Card>
        <Card gradient className="flex justify-center">
          <CircularProgress value={metrics.gapPercentage} label="Gap Percentage" tone="amber" />
        </Card>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <SectionTitle icon={Target} title="Match Radar" subtitle="Multi-dimensional fit across resume dimensions" />
          <ResponsiveContainer width="100%" height={280}>
            <RadarChart data={metrics.radarData}>
              <PolarGrid stroke="#94a3b8" />
              <PolarAngleAxis dataKey="subject" tick={{ fill: "#64748b", fontSize: 12 }} />
              <Radar dataKey="value" stroke="#6366f1" fill="#6366f1" fillOpacity={0.35} />
              <Tooltip />
            </RadarChart>
          </ResponsiveContainer>
        </Card>

        <Card>
          <SectionTitle icon={Sparkles} title="Match Breakdown" subtitle="Category-wise semantic alignment" />
          <ResponsiveContainer width="100%" height={280}>
            <BarChart data={metrics.barData}>
              <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#33415533" />
              <XAxis dataKey="name" tick={{ fill: "#64748b", fontSize: 12 }} />
              <YAxis domain={[0, 100]} tick={{ fill: "#64748b", fontSize: 12 }} />
              <Tooltip />
              <Bar dataKey="value" radius={[8, 8, 0, 0]} fill="url(#barGradient)" />
              <defs>
                <linearGradient id="barGradient" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="#6366f1" />
                  <stop offset="100%" stopColor="#22d3ee" />
                </linearGradient>
              </defs>
            </BarChart>
          </ResponsiveContainer>
        </Card>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <SectionTitle icon={Award} title="ATS Factors" subtitle="Parser-friendly resume quality signals" />
          <ResponsiveContainer width="100%" height={260}>
            <PieChart>
              <Pie data={metrics.pieData} dataKey="value" nameKey="name" innerRadius={55} outerRadius={90}>
                {metrics.pieData.map((entry, index) => (
                  <Cell key={entry.name} fill={PIE_COLORS[index % PIE_COLORS.length]} />
                ))}
              </Pie>
              <Tooltip />
            </PieChart>
          </ResponsiveContainer>
        </Card>

        <Card>
          <SectionTitle icon={Target} title="Dimension Progress" subtitle="Quick scan of each scoring area" />
          <div className="space-y-4">
            {metrics.barData.map((item) => (
              <ProgressBar key={item.name} label={item.name} value={item.value} tone="brand" />
            ))}
          </div>
        </Card>
      </div>

      <div className="grid gap-6 md:grid-cols-2">
        <Card className="bg-gradient-to-br from-emerald-500/10 to-transparent">
          <SectionTitle icon={TrendingUp} title="Strengths" />
          <ListItems items={metrics.strengths} />
        </Card>
        <Card className="bg-gradient-to-br from-rose-500/10 to-transparent">
          <SectionTitle icon={TrendingDown} title="Weaknesses" />
          <ListItems items={metrics.weaknesses} />
        </Card>
      </div>

      <Card>
        <SectionTitle icon={Target} title="Missing Skills" subtitle="Prioritized gaps from semantic analysis" />
        <div className="flex flex-wrap gap-2">
          {(result.missing_skills || []).length ? (
            result.missing_skills.map((item) => (
              <Badge key={item.skill} tone={priorityTone(item.priority)}>
                {item.skill} · {item.priority}
              </Badge>
            ))
          ) : (
            <p className="text-sm text-slate-500">No major skill gaps detected.</p>
          )}
        </div>
      </Card>

      <div className="grid gap-6 md:grid-cols-2">
        <Card>
          <SectionTitle icon={Lightbulb} title="Missing Keywords" />
          <ListItems items={metrics.missingKeywords} emptyText="Keyword coverage looks strong." />
        </Card>
        <Card>
          <SectionTitle icon={Award} title="Recommended Certifications" />
          <ListItems items={metrics.certifications.length ? metrics.certifications : result.roadmap?.slice(0, 4)} />
        </Card>
      </div>

      <div className="grid gap-6 md:grid-cols-2">
        <Card>
          <SectionTitle icon={Briefcase} title="Missing Experience" />
          <ListItems items={result.missing_experience} emptyText="No experience gaps detected." />
        </Card>
        <Card>
          <SectionTitle icon={Briefcase} title="Missing Project Domains" />
          <ListItems items={result.missing_project_domains} emptyText="Project coverage looks aligned." />
        </Card>
      </div>

      <div className="grid gap-6 md:grid-cols-2 xl:grid-cols-3">
        <SuggestionCard icon={Sparkles} title="Skills" items={metrics.suggestions.skills} tone="brand" />
        <SuggestionCard icon={Briefcase} title="Projects" items={metrics.suggestions.projects} tone="emerald" />
        <SuggestionCard icon={Target} title="Resume" items={metrics.suggestions.resume} tone="amber" />
        <SuggestionCard icon={Award} title="ATS" items={metrics.suggestions.ats} tone="rose" />
        <SuggestionCard icon={TrendingUp} title="Career" items={metrics.suggestions.career} tone="brand" />
        <SuggestionCard icon={MessageCircleQuestion} title="Interview" items={metrics.suggestions.interview} tone="emerald" />
      </div>

      <Card gradient>
        <SectionTitle icon={Route} title="Learning Roadmap" subtitle="Step-by-step plan from gap analysis" />
        <ListItems items={metrics.suggestions.learningRoadmap} emptyText="Roadmap will appear after analysis." />
      </Card>

      <div className="grid gap-6 md:grid-cols-2">
        <Card>
          <SectionTitle icon={Briefcase} title="Project Recommendations" />
          <ListItems items={metrics.projectRecommendations} />
        </Card>
        <Card>
          <SectionTitle icon={MessageCircleQuestion} title="Interview Questions" />
          <ListItems items={metrics.interviewQuestions.length ? metrics.interviewQuestions : metrics.suggestions.interview} />
        </Card>
      </div>

      <div className="grid gap-6 md:grid-cols-2 xl:grid-cols-4">
        <Card>
          <SectionTitle icon={MessageCircleQuestion} title="HR Questions" />
          <ListItems items={metrics.hrQuestions} />
        </Card>
        <Card>
          <SectionTitle icon={Building2} title="Suitable Companies" />
          <ListItems items={metrics.suitableCompanies} />
        </Card>
        <Card>
          <SectionTitle icon={Briefcase} title="Suitable Job Roles" />
          <ListItems items={metrics.suitableRoles} />
        </Card>
        <Card>
          <SectionTitle icon={CircleDollarSign} title="Estimated Salary Range" />
          <p className="rounded-xl border border-brand-500/20 bg-brand-500/10 px-4 py-3 text-sm font-medium text-brand-800 dark:text-brand-200">
            {metrics.salaryRange}
          </p>
        </Card>
      </div>
    </div>
  );
});

export function ResultsSkeleton() {
  return (
    <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
      {Array.from({ length: 8 }).map((_, index) => (
        <div key={index} className="glass-card h-40 animate-pulse bg-slate-200/50 dark:bg-slate-800/50" />
      ))}
    </div>
  );
}
