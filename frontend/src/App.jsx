import React, { Suspense } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import Navbar from "./components/layout/Navbar.jsx";
import { ThemeProvider } from "./context/ThemeContext.jsx";
import { AnalysisProvider } from "./context/AnalysisContext.jsx";
import { ToastProvider } from "./context/ToastContext.jsx";
import { Skeleton } from "./components/ui/Card.jsx";

const LandingPage = React.lazy(() => import("./pages/LandingPage.jsx"));
const AnalyzePage = React.lazy(() => import("./pages/AnalyzePage.jsx"));
const ResultsPage = React.lazy(() => import("./pages/ResultsPage.jsx"));

function PageLoader() {
  return (
    <div className="mx-auto max-w-7xl space-y-4 px-4 py-16 sm:px-6">
      <Skeleton className="h-10 w-64" />
      <Skeleton className="h-64 w-full" />
      <Skeleton className="h-64 w-full" />
    </div>
  );
}

function AppLayout({ children }) {
  return (
    <div className="min-h-screen bg-gradient-to-br from-slate-50 via-white to-brand-50 text-slate-900 dark:from-slate-950 dark:via-slate-900 dark:to-slate-950 dark:text-slate-100">
      <Navbar />
      <Suspense fallback={<PageLoader />}>{children}</Suspense>
    </div>
  );
}

export default function App() {
  return (
    <ThemeProvider>
      <AnalysisProvider>
        <ToastProvider>
          <BrowserRouter>
            <AppLayout>
              <Routes>
                <Route path="/" element={<LandingPage />} />
                <Route path="/analyze" element={<AnalyzePage />} />
                <Route path="/results" element={<ResultsPage />} />
                <Route path="*" element={<Navigate to="/" replace />} />
              </Routes>
            </AppLayout>
          </BrowserRouter>
        </ToastProvider>
      </AnalysisProvider>
    </ThemeProvider>
  );
}
