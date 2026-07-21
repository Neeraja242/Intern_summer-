import React from "react";
import { motion } from "framer-motion";

export function Card({ children, className = "", gradient = false, ...props }) {
  return (
    <motion.div
      initial={{ opacity: 0, y: 16 }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true, amount: 0.2 }}
      transition={{ duration: 0.4 }}
      className={`glass-card ${gradient ? "bg-gradient-to-br from-brand-500/10 via-transparent to-accent-cyan/10" : ""} ${className}`}
      {...props}
    >
      {children}
    </motion.div>
  );
}

export function SectionTitle({ icon: Icon, title, subtitle }) {
  return (
    <div className="mb-5">
      <div className="mb-1 flex items-center gap-2">
        {Icon && <Icon className="h-5 w-5 text-brand-500" />}
        <h2 className="text-lg font-semibold text-slate-900 dark:text-white">{title}</h2>
      </div>
      {subtitle && <p className="text-sm text-slate-500 dark:text-slate-400">{subtitle}</p>}
    </div>
  );
}

export function Badge({ children, tone = "default" }) {
  const tones = {
    default: "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-200",
    high: "bg-rose-500/15 text-rose-600 dark:text-rose-300",
    medium: "bg-amber-500/15 text-amber-700 dark:text-amber-300",
    low: "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300",
    brand: "bg-brand-500/15 text-brand-700 dark:text-brand-300",
  };

  return (
    <span className={`inline-flex items-center rounded-full px-2.5 py-1 text-xs font-medium ${tones[tone]}`}>
      {children}
    </span>
  );
}

export function Button({ children, variant = "primary", className = "", ...props }) {
  const variants = {
    primary:
      "bg-gradient-to-r from-brand-600 to-brand-500 text-white shadow-lg shadow-brand-500/25 hover:from-brand-500 hover:to-brand-400",
    secondary:
      "border border-slate-200 bg-white/80 text-slate-800 hover:bg-white dark:border-slate-700 dark:bg-slate-900/60 dark:text-slate-100",
    ghost: "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800",
  };

  return (
    <button
      className={`inline-flex items-center justify-center gap-2 rounded-xl px-5 py-3 text-sm font-semibold transition disabled:cursor-not-allowed disabled:opacity-60 ${variants[variant]} ${className}`}
      {...props}
    >
      {children}
    </button>
  );
}

export function Skeleton({ className = "" }) {
  return <div className={`animate-pulse rounded-xl bg-slate-200/80 dark:bg-slate-700/60 ${className}`} />;
}

export function ListItems({ items, emptyText = "Nothing to show yet." }) {
  if (!items?.length) {
    return <p className="text-sm text-slate-500 dark:text-slate-400">{emptyText}</p>;
  }

  return (
    <ul className="space-y-2">
      {items.map((item) => (
        <li
          key={item}
          className="rounded-lg border border-slate-200/70 bg-white/50 px-3 py-2 text-sm text-slate-700 dark:border-slate-700/70 dark:bg-slate-900/40 dark:text-slate-200"
        >
          {item}
        </li>
      ))}
    </ul>
  );
}
