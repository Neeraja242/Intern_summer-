import React from "react";
import { useNavigate } from "react-router-dom";
import { AlertCircle, BarChart3 } from "lucide-react";
import UploadCard, {
  AnalysisProgress,
  JobDescriptionEditor,
} from "../components/analyze/UploadSection.jsx";
import { Button } from "../components/ui/Card.jsx";
import { useAnalysis } from "../context/AnalysisContext.jsx";
import { useToast } from "../context/ToastContext.jsx";
import { analyzeResume } from "../utils/api.js";

export default function AnalyzePage() {
  const navigate = useNavigate();
  const { showToast } = useToast();
  const {
    resume,
    setResume,
    jobDescription,
    setJobDescription,
    loading,
    setLoading,
    error,
    setError,
    progress,
    setProgress,
    setResult,
  } = useAnalysis();

  React.useEffect(() => {
    if (!loading) return undefined;

    setProgress(8);
    const interval = window.setInterval(() => {
      setProgress((current) => (current >= 92 ? current : current + Math.random() * 8));
    }, 700);

    return () => window.clearInterval(interval);
  }, [loading, setProgress]);

  async function handleAnalyze(event) {
    event.preventDefault();

    if (!resume || !jobDescription.trim()) {
      setError("Upload a resume and paste the job description.");
      showToast("Please upload a resume and job description.", "error");
      return;
    }

    setLoading(true);
    setError("");
    setProgress(5);

    try {
      const data = await analyzeResume(resume, jobDescription);
      setResult(data);
      setProgress(100);
      showToast("Analysis completed successfully!", "success");
      navigate("/results");
    } catch (err) {
      setError(err.message);
      showToast(err.message, "error");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="mx-auto max-w-7xl px-4 py-10 sm:px-6 lg:px-8">
      <div className="mb-8">
        <h1 className="text-3xl font-bold text-slate-900 dark:text-white">Analyze Your Resume</h1>
        <p className="mt-2 text-slate-600 dark:text-slate-400">
          Upload your resume and job description to generate ATS scores, semantic fit, and AI coaching.
        </p>
      </div>

      <form onSubmit={handleAnalyze} className="grid gap-6 lg:grid-cols-2">
        <div className="space-y-6">
          <UploadCard
            resume={resume}
            onFileSelect={setResume}
            onClear={() => setResume(null)}
          />
          {error && (
            <div className="flex items-start gap-2 rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-sm text-rose-700 dark:text-rose-300">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
              {error}
            </div>
          )}
          <Button type="submit" disabled={loading} className="w-full">
            <BarChart3 className="h-4 w-4" />
            {loading ? "Analyzing..." : "Analyze Resume"}
          </Button>
        </div>

        <div className="space-y-6">
          <JobDescriptionEditor value={jobDescription} onChange={setJobDescription} />
          <AnalysisProgress progress={progress} loading={loading} />
        </div>
      </form>
    </div>
  );
}
