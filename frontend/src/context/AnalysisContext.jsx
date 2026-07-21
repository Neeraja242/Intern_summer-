import React from "react";

const AnalysisContext = React.createContext(null);

export function AnalysisProvider({ children }) {
  const [resume, setResume] = React.useState(null);
  const [jobDescription, setJobDescription] = React.useState("");
  const [result, setResult] = React.useState(null);
  const [loading, setLoading] = React.useState(false);
  const [error, setError] = React.useState("");
  const [progress, setProgress] = React.useState(0);

  const reset = React.useCallback(() => {
    setResume(null);
    setJobDescription("");
    setResult(null);
    setLoading(false);
    setError("");
    setProgress(0);
  }, []);

  const value = React.useMemo(
    () => ({
      resume,
      setResume,
      jobDescription,
      setJobDescription,
      result,
      setResult,
      loading,
      setLoading,
      error,
      setError,
      progress,
      setProgress,
      reset,
    }),
    [resume, jobDescription, result, loading, error, progress, reset],
  );

  return <AnalysisContext.Provider value={value}>{children}</AnalysisContext.Provider>;
}

export function useAnalysis() {
  const context = React.useContext(AnalysisContext);
  if (!context) throw new Error("useAnalysis must be used within AnalysisProvider");
  return context;
}
