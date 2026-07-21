import React from "react";
import { Link } from "react-router-dom";
import { ArrowLeft, RefreshCw } from "lucide-react";
import ResultsDashboard, { ResultsSkeleton } from "../components/results/ResultsDashboard.jsx";
import { LoadingOverlay } from "../components/analyze/UploadSection.jsx";
import { Button } from "../components/ui/Card.jsx";
import { useAnalysis } from "../context/AnalysisContext.jsx";

export default function ResultsPage() {
  const { result, loading, jobDescription } = useAnalysis();

  if (loading) {
    return (
      <div className="mx-auto max-w-7xl px-4 py-10 sm:px-6 lg:px-8">
        <LoadingOverlay />
        <ResultsSkeleton />
      </div>
    );
  }

  if (!result) {
    return (
      <div className="mx-auto max-w-3xl px-4 py-20 text-center sm:px-6">
        <h1 className="text-2xl font-bold text-slate-900 dark:text-white">No results yet</h1>
        <p className="mt-2 text-slate-600 dark:text-slate-400">
          Run an analysis first to see your dashboard.
        </p>
        <Link to="/analyze" className="mt-6 inline-block">
          <Button>
            <RefreshCw className="h-4 w-4" />
            Start Analysis
          </Button>
        </Link>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-7xl px-4 py-10 sm:px-6 lg:px-8">
      <div className="mb-8 flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-3xl font-bold text-slate-900 dark:text-white">Analysis Dashboard</h1>
          <p className="mt-1 text-slate-600 dark:text-slate-400">
            Comprehensive resume intelligence powered by semantic matching and gap analysis.
          </p>
        </div>
        <Link to="/analyze">
          <Button variant="secondary">
            <ArrowLeft className="h-4 w-4" />
            New Analysis
          </Button>
        </Link>
      </div>

      <ResultsDashboard result={result} jobDescription={jobDescription} />
    </div>
  );
}
