import React from "react";
import { Link, NavLink } from "react-router-dom";
import { BrainCircuit, Moon, Sun, Sparkles } from "lucide-react";
import { useTheme } from "../../context/ThemeContext.jsx";
import { Button } from "../ui/Card.jsx";

const navLinkClass = ({ isActive }) =>
  `rounded-lg px-3 py-2 text-sm font-medium transition ${
    isActive
      ? "bg-brand-500/15 text-brand-700 dark:text-brand-300"
      : "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
  }`;

export default function Navbar() {
  const { isDark, toggleTheme } = useTheme();

  return (
    <header className="sticky top-0 z-50 border-b border-white/10 bg-white/70 backdrop-blur-xl dark:bg-slate-950/70">
      <div className="mx-auto flex max-w-7xl items-center justify-between px-4 py-4 sm:px-6 lg:px-8">
        <Link to="/" className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-br from-brand-500 to-accent-violet text-white shadow-lg shadow-brand-500/30">
            <BrainCircuit className="h-5 w-5" />
          </div>
          <div>
            <p className="text-sm font-bold text-slate-900 dark:text-white">AI Resume Matcher</p>
            <p className="text-xs text-slate-500">ATS · Semantic Fit · Gap Intelligence</p>
          </div>
        </Link>

        <nav className="hidden items-center gap-1 md:flex">
          <NavLink to="/" className={navLinkClass} end>
            Home
          </NavLink>
          <NavLink to="/analyze" className={navLinkClass}>
            Analyze
          </NavLink>
        </nav>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={toggleTheme}
            aria-label="Toggle theme"
            className="rounded-xl border border-slate-200 p-2.5 text-slate-600 transition hover:bg-slate-100 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
          >
            {isDark ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
          </button>
          <Link to="/analyze" className="hidden sm:block">
            <Button className="py-2.5">
              <Sparkles className="h-4 w-4" />
              Start Analysis
            </Button>
          </Link>
        </div>
      </div>
    </header>
  );
}
