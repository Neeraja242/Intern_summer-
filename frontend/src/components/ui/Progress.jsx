import React from "react";
import { motion } from "framer-motion";

const COLORS = {
  brand: "stroke-brand-500 text-brand-600 dark:text-brand-400",
  emerald: "stroke-emerald-500 text-emerald-600 dark:text-emerald-400",
  amber: "stroke-amber-500 text-amber-600 dark:text-amber-400",
  rose: "stroke-rose-500 text-rose-600 dark:text-rose-400",
  violet: "stroke-violet-500 text-violet-600 dark:text-violet-400",
};

export default React.memo(function CircularProgress({
  value,
  label,
  size = 120,
  strokeWidth = 10,
  tone = "brand",
}) {
  const radius = (size - strokeWidth) / 2;
  const circumference = 2 * Math.PI * radius;
  const offset = circumference - (value / 100) * circumference;

  return (
    <div className="flex flex-col items-center gap-2">
      <div className="relative" style={{ width: size, height: size }}>
        <svg width={size} height={size} className="-rotate-90">
          <circle
            cx={size / 2}
            cy={size / 2}
            r={radius}
            fill="none"
            strokeWidth={strokeWidth}
            className="stroke-slate-200 dark:stroke-slate-700"
          />
          <motion.circle
            cx={size / 2}
            cy={size / 2}
            r={radius}
            fill="none"
            strokeWidth={strokeWidth}
            strokeLinecap="round"
            className={COLORS[tone]}
            initial={{ strokeDashoffset: circumference }}
            animate={{ strokeDashoffset: offset }}
            transition={{ duration: 1, ease: "easeOut" }}
            strokeDasharray={circumference}
          />
        </svg>
        <div className="absolute inset-0 flex flex-col items-center justify-center">
          <span className={`text-2xl font-bold ${COLORS[tone].split(" ").slice(1).join(" ")}`}>{value}</span>
          <span className="text-[10px] uppercase tracking-wide text-slate-500">/ 100</span>
        </div>
      </div>
      {label && <p className="text-center text-sm font-medium text-slate-700 dark:text-slate-200">{label}</p>}
    </div>
  );
});

export function ProgressBar({ value, label, tone = "brand" }) {
  const barColors = {
    brand: "bg-gradient-to-r from-brand-500 to-accent-violet",
    emerald: "bg-gradient-to-r from-emerald-500 to-accent-cyan",
    amber: "bg-gradient-to-r from-amber-500 to-orange-400",
    rose: "bg-gradient-to-r from-rose-500 to-pink-400",
  };

  return (
    <div>
      <div className="mb-1 flex items-center justify-between text-sm">
        <span className="font-medium text-slate-700 dark:text-slate-200">{label}</span>
        <span className="text-slate-500">{value}%</span>
      </div>
      <div className="h-2.5 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-700">
        <motion.div
          className={`h-full rounded-full ${barColors[tone]}`}
          initial={{ width: 0 }}
          animate={{ width: `${value}%` }}
          transition={{ duration: 0.8, ease: "easeOut" }}
        />
      </div>
    </div>
  );
}
