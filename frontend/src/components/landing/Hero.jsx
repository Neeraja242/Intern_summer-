import React from "react";
import { Link } from "react-router-dom";
import { motion } from "framer-motion";
import {
  BarChart3,
  Brain,
  FileSearch,
  ShieldCheck,
  Sparkles,
  Target,
  Upload,
  Zap,
} from "lucide-react";
import { Button } from "../ui/Card.jsx";

const features = [
  {
    icon: FileSearch,
    title: "Smart Parsing",
    description: "Extracts sections, skills, experience, projects, and contact details from PDF, DOCX, or TXT.",
  },
  {
    icon: Target,
    title: "Semantic Matching",
    description: "Sentence-transformer embeddings score how closely your resume aligns with the job description.",
  },
  {
    icon: ShieldCheck,
    title: "ATS Scoring",
    description: "Evaluates structure, keyword coverage, formatting, and semantic relevance for ATS systems.",
  },
  {
    icon: Brain,
    title: "Gap Analysis",
    description: "Surfaces missing skills, experience areas, project domains, and a personalized learning roadmap.",
  },
  {
    icon: Sparkles,
    title: "AI Suggestions",
    description: "Gemini-powered coaching when configured; deterministic recommendations work out of the box.",
  },
  {
    icon: BarChart3,
    title: "Visual Dashboard",
    description: "Radar charts, progress rings, and categorized insights to prioritize your next improvements.",
  },
];

export default function HeroSection() {
  return (
    <section className="relative overflow-hidden px-4 pb-20 pt-16 sm:px-6 lg:px-8">
      <div className="pointer-events-none absolute inset-0">
        <div className="absolute -left-20 top-10 h-72 w-72 rounded-full bg-brand-500/20 blur-3xl" />
        <div className="absolute right-0 top-32 h-80 w-80 rounded-full bg-accent-cyan/20 blur-3xl" />
      </div>

      <div className="relative mx-auto grid max-w-7xl items-center gap-12 lg:grid-cols-2">
        <motion.div initial={{ opacity: 0, x: -24 }} animate={{ opacity: 1, x: 0 }} transition={{ duration: 0.6 }}>
          <span className="mb-4 inline-flex items-center gap-2 rounded-full border border-brand-500/20 bg-brand-500/10 px-3 py-1 text-xs font-semibold uppercase tracking-wide text-brand-700 dark:text-brand-300">
            <Zap className="h-3.5 w-3.5" />
            Production-ready AI career intelligence
          </span>
          <h1 className="mb-5 text-4xl font-bold leading-tight text-slate-900 dark:text-white sm:text-5xl lg:text-6xl">
            Match your resume to any role with{" "}
            <span className="gradient-text">precision AI insights</span>
          </h1>
          <p className="mb-8 max-w-xl text-lg text-slate-600 dark:text-slate-300">
            Upload your resume, paste a job description, and get ATS scores, semantic fit analysis,
            skill gaps, and actionable coaching — instantly.
          </p>
          <div className="flex flex-wrap gap-3">
            <Link to="/analyze">
              <Button>
                <Upload className="h-4 w-4" />
                Upload & Analyze
              </Button>
            </Link>
            <a href="#features">
              <Button variant="secondary">Explore Features</Button>
            </a>
          </div>
        </motion.div>

        <motion.div
          initial={{ opacity: 0, scale: 0.95 }}
          animate={{ opacity: 1, scale: 1 }}
          transition={{ duration: 0.6, delay: 0.15 }}
          className="glass-card relative overflow-hidden bg-gradient-to-br from-brand-500/10 via-slate-900/5 to-accent-cyan/10 p-8 dark:from-brand-500/20 dark:via-slate-900/40"
        >
          <div className="mb-6 grid grid-cols-2 gap-4">
            {[
              { label: "Match Score", value: "87", color: "text-brand-500" },
              { label: "ATS Score", value: "92", color: "text-emerald-500" },
              { label: "Resume Strength", value: "84", color: "text-violet-500" },
              { label: "Gap %", value: "18", color: "text-amber-500" },
            ].map((stat) => (
              <div key={stat.label} className="rounded-xl border border-white/20 bg-white/60 p-4 dark:bg-slate-900/50">
                <p className="text-xs uppercase tracking-wide text-slate-500">{stat.label}</p>
                <p className={`text-3xl font-bold ${stat.color}`}>{stat.value}</p>
              </div>
            ))}
          </div>
          <p className="text-sm text-slate-600 dark:text-slate-300">
            Powered by FastAPI, SentenceTransformers, and optional Gemini coaching — with deterministic
            fallback when no API key is configured.
          </p>
        </motion.div>
      </div>
    </section>
  );
}

export function FeatureCards() {
  return (
    <section id="features" className="px-4 py-16 sm:px-6 lg:px-8">
      <div className="mx-auto max-w-7xl">
        <div className="mb-10 text-center">
          <h2 className="text-3xl font-bold text-slate-900 dark:text-white">Everything you need to land the role</h2>
          <p className="mt-3 text-slate-600 dark:text-slate-400">
            End-to-end resume intelligence without changing your existing backend architecture.
          </p>
        </div>
        <div className="grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
          {features.map((feature, index) => (
            <motion.div
              key={feature.title}
              initial={{ opacity: 0, y: 20 }}
              whileInView={{ opacity: 1, y: 0 }}
              viewport={{ once: true }}
              transition={{ delay: index * 0.05 }}
              className="glass-card group hover:-translate-y-1 hover:shadow-2xl hover:shadow-brand-500/10 transition"
            >
              <div className="mb-4 inline-flex rounded-xl bg-brand-500/15 p-3 text-brand-600 dark:text-brand-300">
                <feature.icon className="h-5 w-5" />
              </div>
              <h3 className="mb-2 text-lg font-semibold text-slate-900 dark:text-white">{feature.title}</h3>
              <p className="text-sm leading-relaxed text-slate-600 dark:text-slate-400">{feature.description}</p>
            </motion.div>
          ))}
        </div>
      </div>
    </section>
  );
}
