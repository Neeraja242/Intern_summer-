# AI Resume Matcher, ATS Analyzer & Skill Gap Intelligence Platform

Production-style full-stack NLP project for analyzing PDF, DOCX, and TXT resumes against job descriptions.

## Features

- Resume ingestion with PyMuPDF, pdfplumber, python-docx, and TXT support
- Section detection with aliases and fallback parsing
- Contact, skills, education, experience, project, and achievement extraction
- Skill ontology with alias normalization and phrase extraction
- Semantic match scoring with `all-MiniLM-L6-v2` when available
- TF-IDF cosine fallback for machines without transformer models
- ATS score with structure, quality, completeness, keyword, and semantic factors
- Skill gap, missing experience, missing project domain, and roadmap generation
- Optional OpenAI or Gemini suggestions with deterministic fallback
- React dashboard with upload, job description input, charts, gaps, and suggestions

## Backend

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
uvicorn main:app --reload
```

Optional spaCy model:

```bash
python -m spacy download en_core_web_sm
```

Optional LLM environment variables:

```bash
set OPENAI_API_KEY=your_key
set GEMINI_API_KEY=your_key
```

Optional transformer model download:

```bash
set ALLOW_MODEL_DOWNLOAD=1
```

Without this flag, the backend avoids network calls during startup/analysis and uses TF-IDF cosine similarity as a semantic fallback unless the sentence-transformer model is already cached locally.

## Frontend

```bash
cd frontend
npm install
npm run dev
```

The frontend uses `http://localhost:8000` by default. Override with `VITE_API_BASE_URL`.

## API Endpoints

- `POST /analyze`
- `POST /ats`
- `POST /match`
- `POST /gap-analysis`
- `POST /suggestions`

Each endpoint accepts multipart form data:

- `resume`: PDF, DOCX, or TXT file
- `job_description`: full job description text
