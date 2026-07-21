import React from "react";
import { motion } from "framer-motion";
import { FileText, Upload, X } from "lucide-react";

export default function UploadCard({ resume, onFileSelect, onClear }) {
  const [dragActive, setDragActive] = React.useState(false);
  const inputRef = React.useRef(null);

  const handleDrop = React.useCallback(
    (event) => {
      event.preventDefault();
      setDragActive(false);
      const file = event.dataTransfer.files?.[0];
      if (file) onFileSelect(file);
    },
    [onFileSelect],
  );

  return (
    <div
      onDragEnter={(e) => {
        e.preventDefault();
        setDragActive(true);
      }}
      onDragOver={(e) => e.preventDefault()}
      onDragLeave={(e) => {
        e.preventDefault();
        setDragActive(false);
      }}
      onDrop={handleDrop}
      className={`glass-card relative cursor-pointer border-2 border-dashed transition ${
        dragActive
          ? "border-brand-500 bg-brand-500/10"
          : "border-slate-300/70 hover:border-brand-400 dark:border-slate-600"
      }`}
      onClick={() => inputRef.current?.click()}
      role="button"
      tabIndex={0}
      onKeyDown={(e) => e.key === "Enter" && inputRef.current?.click()}
    >
      <input
        ref={inputRef}
        type="file"
        accept=".pdf,.docx,.txt"
        className="hidden"
        onChange={(e) => onFileSelect(e.target.files?.[0] || null)}
      />

      <div className="flex flex-col items-center gap-4 py-8 text-center">
        <motion.div
          animate={{ y: dragActive ? -4 : 0 }}
          className="rounded-2xl bg-gradient-to-br from-brand-500 to-accent-violet p-4 text-white shadow-lg shadow-brand-500/30"
        >
          <Upload className="h-7 w-7" />
        </motion.div>
        <div>
          <p className="text-lg font-semibold text-slate-900 dark:text-white">
            {resume ? resume.name : "Drag & drop your resume"}
          </p>
          <p className="mt-1 text-sm text-slate-500">PDF, DOCX, or TXT — click to browse</p>
        </div>
        {resume && (
          <div className="flex items-center gap-2 rounded-full bg-emerald-500/10 px-3 py-1 text-sm text-emerald-700 dark:text-emerald-300">
            <FileText className="h-4 w-4" />
            Ready to analyze
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                onClear();
              }}
              className="ml-1 rounded-full p-0.5 hover:bg-emerald-500/20"
              aria-label="Remove file"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        )}
      </div>
    </div>
  );
}

export function JobDescriptionEditor({ value, onChange }) {
  return (
    <div className="glass-card">
      <label htmlFor="job-description" className="mb-3 block text-sm font-semibold text-slate-900 dark:text-white">
        Job Description
      </label>
      <textarea
        id="job-description"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        rows={12}
        placeholder="Paste the complete job description here — responsibilities, requirements, and preferred skills..."
        className="w-full resize-y rounded-xl border border-slate-200 bg-white/70 px-4 py-3 text-sm text-slate-800 outline-none ring-brand-500/30 transition focus:ring-2 dark:border-slate-700 dark:bg-slate-900/50 dark:text-slate-100"
      />
      <p className="mt-2 text-xs text-slate-500">{value.trim().split(/\s+/).filter(Boolean).length} words</p>
    </div>
  );
}

export function AnalysisProgress({ progress, loading }) {
  if (!loading) return null;

  const steps = [
    "Extracting resume text",
    "Parsing sections & skills",
    "Running semantic match",
    "Scoring ATS readiness",
    "Generating suggestions",
  ];

  const activeStep = Math.min(steps.length - 1, Math.floor((progress / 100) * steps.length));

  return (
    <div className="glass-card">
      <div className="mb-3 flex items-center justify-between text-sm">
        <span className="font-medium text-slate-700 dark:text-slate-200">Analysis in progress</span>
        <span className="text-brand-600 dark:text-brand-400">{Math.round(progress)}%</span>
      </div>
      <div className="mb-4 h-2 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-700">
        <motion.div
          className="h-full rounded-full bg-gradient-to-r from-brand-500 via-accent-violet to-accent-cyan"
          animate={{ width: `${progress}%` }}
          transition={{ ease: "easeOut" }}
        />
      </div>
      <ul className="space-y-2">
        {steps.map((step, index) => (
          <li
            key={step}
            className={`flex items-center gap-2 text-sm ${
              index <= activeStep ? "text-brand-600 dark:text-brand-300" : "text-slate-400"
            }`}
          >
            <span
              className={`h-2 w-2 rounded-full ${
                index <= activeStep ? "bg-brand-500 animate-pulse" : "bg-slate-300 dark:bg-slate-600"
              }`}
            />
            {step}
          </li>
        ))}
      </ul>
    </div>
  );
}

export function LoadingOverlay() {
  return (
    <div className="flex flex-col items-center justify-center gap-4 py-20">
      <motion.div
        className="h-16 w-16 rounded-full border-4 border-brand-500/30 border-t-brand-500"
        animate={{ rotate: 360 }}
        transition={{ repeat: Infinity, duration: 1, ease: "linear" }}
      />
      <p className="text-lg font-medium text-slate-700 dark:text-slate-200">Running semantic analysis...</p>
      <p className="text-sm text-slate-500">Extracting sections, scoring ATS readiness, and finding gaps.</p>
    </div>
  );
}
