import React from "react";
import { Link } from "react-router-dom";
import HeroSection, { FeatureCards } from "../components/landing/Hero.jsx";
import { Button } from "../components/ui/Card.jsx";
import { Sparkles } from "lucide-react";

export default function LandingPage() {
  return (
    <>
      <HeroSection />
      <FeatureCards />
      <section className="px-4 pb-24 sm:px-6 lg:px-8">
        <div className="mx-auto max-w-4xl rounded-3xl bg-gradient-to-r from-brand-600 via-brand-500 to-accent-violet p-8 text-center text-white shadow-2xl shadow-brand-500/30 sm:p-12">
          <h2 className="text-3xl font-bold">Ready to optimize your resume?</h2>
          <p className="mx-auto mt-3 max-w-2xl text-brand-100">
            Upload once, compare against any job description, and get a full intelligence dashboard in seconds.
          </p>
          <Link to="/analyze" className="mt-6 inline-block">
            <Button variant="secondary" className="border-0 bg-white text-brand-700 hover:bg-brand-50">
              <Sparkles className="h-4 w-4" />
              Launch Analyzer
            </Button>
          </Link>
        </div>
      </section>
    </>
  );
}
