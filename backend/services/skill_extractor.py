"""
Skill extraction engine for resume parsing.

Extracts a normalized, categorized, deduplicated inventory of technical
skills from raw resume text (and optionally pre-parsed sections such as
Skills / Projects / Experience / Summary / Certifications / Achievements).

Public interface preserved:
    SkillExtractor().extract(text, sections) -> SkillInventory
    SkillExtractor().find_skills(text)       -> list[str]

CHANGELOG (review pass):
  - Fixed a false-positive source in the dynamic named-tech detector: the
    "Platform"/"Engine" suffixes matched generic descriptive phrases like
    "Video Communication Platform" or "Personalized Health Platform".
    Those suffixes are now removed, and a GENERIC_DESCRIPTOR_WORDS blocklist
    rejects any candidate whose name contains a generic descriptive word,
    not just a leading filler word.
  - Added missing modern technologies to the static ontology (MediaPipe,
    Socket.IO, Stream Chat, Stream Video, Gemini API, ImageKit, Mailtrap,
    YouTube API) so they're matched deterministically instead of relying on
    the dynamic heuristic.
  - Split "languages", "concepts", and third-party "integrations" into their
    own schema buckets (languages / concepts / apis) instead of collapsing
    them into "tools", per categorization requirements. Requires 3 new
    optional fields on SkillInventory (see note at bottom of file).
  - Fixed a normalization gap where descriptive bullet phrasing like
    "Integrated Gemini API" or "Implemented Stripe SDK" was captured
    verbatim by the dynamic named-tech detector instead of being resolved
    to its canonical form ("Gemini API"). Added common resume action-verbs
    to the leading-word stopword list, and the detector now resolves the
    stripped name/phrase against known aliases/ontology entries before
    treating it as a new skill, so it's always a single canonical string
    with no descriptive-phrase duplicates.
"""

import re
import logging
from collections import defaultdict, OrderedDict
from functools import lru_cache
from typing import Optional

try:
    from rapidfuzz import process as rf_process, fuzz
    RAPIDFUZZ_AVAILABLE = True
except ImportError:
    RAPIDFUZZ_AVAILABLE = False
    logging.warning("rapidfuzz not installed. Fuzzy matching disabled. Run: pip install rapidfuzz")

try:
    import spacy
    _nlp = spacy.load("en_core_web_sm")
    SPACY_AVAILABLE = True
except (ImportError, OSError):
    _nlp = None
    SPACY_AVAILABLE = False
    logging.warning(
        "spaCy model not available. NER-based extraction disabled. "
        "Run: pip install spacy && python -m spacy download en_core_web_sm"
    )

from models.schemas import SkillInventory


# ---------------------------------------------------------------------------
# 1. SKILL ONTOLOGY
# ---------------------------------------------------------------------------
# Expanded to cover modern stacks commonly seen across ATS, Europass,
# Overleaf, Canva, and college-style resumes. Multi-word entries are safe:
# matching is done with word-boundary-aware regex over normalized text, not
# naive substring search.
SKILL_ONTOLOGY: dict[str, list[str]] = {
    "frontend": [
        "HTML", "CSS", "JavaScript", "TypeScript",
        "React.js", "Angular", "Vue.js", "Svelte", "Next.js", "Nuxt.js",
        "Tailwind CSS", "Redux", "Redux Toolkit", "Zustand",
        "Webpack", "Vite", "Babel", "SASS", "LESS",
        "Bootstrap", "Material UI", "Chakra UI", "shadcn/ui",
        "jQuery", "Three.js", "D3.js", "Framer Motion",
        "Progressive Web Apps", "WebSockets", "WebAssembly",
    ],
    # Backend now holds only backend frameworks/protocols/infra concerns —
    # NOT raw programming languages or abstract CS concepts (see "languages"
    # and "concepts" below), so e.g. "Python" or "OOP" no longer surface
    # under Backend in the grouped output.
    "backend": [
        "Node.js", "Express.js", "NestJS", "FastAPI", "Django",
        "Flask", "Spring", "Spring Boot", ".NET", "ASP.NET",
        "Laravel", "Ruby on Rails",
        "REST API", "GraphQL", "gRPC", "SOAP",
        "WebSocket API", "Socket.IO", "Microservices", "Serverless",
        "Message Queues", "RabbitMQ", "Apache Kafka", "Celery",
        "Gin",  # NOTE: excluded from bare full-text scanning (see
        # AMBIGUOUS_BARE_TERMS) because "gin" is a common English word;
        # only matched via explicit alias ("Gin framework") or when it
        # appears as its own item in a skills/tech list.
    ],
    # Programming languages, kept separate from frameworks/backend so they
    # aren't miscategorized as "Backend". Routed to their own schema bucket
    # at output time (see INTERNAL_TO_SCHEMA).
    "languages": [
        "Python", "Java", "C++", "C#", "Golang", "Rust",
        "Ruby", "PHP", "Kotlin", "Swift", "Scala", "Perl",
        "Go", "C", "R",  # NOTE: single-letter/common-word language names are
        # excluded from bare full-text scanning (see AMBIGUOUS_BARE_TERMS);
        # they only match via alias phrases ("Go language", "R programming")
        # or as an explicit item in a skills list.
    ],
    # Core CS concepts — conceptual skills, not tools or backend frameworks.
    # Routed to their own schema bucket at output time.
    "concepts": [
        "Object-Oriented Programming", "OOP", "Functional Programming",
        "Data Structures", "Algorithms", "DSA",
        "System Design", "Design Patterns", "Multithreading",
    ],
    "database": [
        "SQL", "NoSQL", "MySQL", "PostgreSQL", "MongoDB",
        "Redis", "SQLite", "Oracle Database", "Microsoft SQL Server",
        "DynamoDB", "Cassandra", "Elasticsearch", "Neo4j",  # NOTE: "Cassandra" is
        # also a common first name; exact-match alone can't disambiguate context.
        # Acceptable trade-off here since false-negative risk (missing a real
        # DB skill) outweighs this narrow false-positive risk in resume text.
        "Firebase Firestore", "Supabase", "MariaDB", "CockroachDB",
        "Database Design", "Database Normalization",
        "Indexing",  # NOTE: excluded from bare full-text scanning — "indexing"
        # is a common generic word; only matched via alias ("database
        # indexing") or as an explicit skills-list item.
    ],
    "cloud": [
        "AWS", "Microsoft Azure", "Google Cloud",
        "Firebase", "Heroku", "Vercel", "Netlify",
        "Cloudflare", "DigitalOcean", "Alibaba Cloud", "IBM Cloud",
        "AWS Lambda", "Amazon S3", "Amazon EC2", "Amazon RDS",
        "Azure Functions", "Google Kubernetes Engine",
    ],
    "devops": [
        "Docker", "Kubernetes", "CI/CD", "GitHub Actions",
        "GitLab CI", "Jenkins", "CircleCI", "Travis CI",
        "Linux", "Unix", "Bash", "Shell Scripting", "PowerShell",
        "Nginx", "Apache", "Terraform", "Ansible", "Puppet", "Chef",
        "Helm", "ArgoCD", "Prometheus", "Grafana", "Datadog",
        "ELK Stack", "Vagrant",
    ],
    "ai_ml": [
        "Machine Learning", "Deep Learning",
        "Natural Language Processing", "Computer Vision",
        "Reinforcement Learning", "Generative AI",
        "TensorFlow", "PyTorch", "Keras", "scikit-learn",
        "XGBoost", "LightGBM", "Pandas", "NumPy", "SciPy",
        "Matplotlib", "Seaborn", "OpenCV", "MediaPipe", "spaCy", "NLTK",
        "LLM", "Hugging Face",
        "LangChain", "LlamaIndex", "OpenAI API", "RAG",
        "Vector Databases", "Pinecone", "FAISS", "Weaviate",
        "Prompt Engineering", "MLOps", "Apache Spark", "Hadoop",
        "Jupyter", "Data Analysis", "Data Visualization",
        "Statistics", "A/B Testing",
    ],
    "security": [
        "JWT", "OAuth2", "OpenID Connect",
        "Authentication", "Authorization", "RBAC",
        "SSO", "SAML", "bcrypt", "Passport.js",
        "Cybersecurity", "Penetration Testing", "OWASP",
        "SSL/TLS", "Encryption", "Vulnerability Assessment",
    ],
    "tools": [
        "Git", "GitHub", "GitLab", "Bitbucket",
        "Jira", "Confluence", "Trello", "Asana", "Notion",
        "Postman", "Insomnia", "Swagger", "OpenAPI",
        "Figma", "Adobe XD", "Sketch", "Canva",
        "VS Code", "IntelliJ IDEA", "PyCharm", "Eclipse",
        "Microsoft Excel", "Power BI", "Tableau",
        "Google Analytics", "Slack", "Microsoft Office",
        "Agile", "Scrum", "Kanban",
    ],
    # Named third-party APIs/SDKs common in project & experience bullets.
    # Routed to their own "apis" schema bucket at output time (NOT "tools" —
    # see INTERNAL_TO_SCHEMA). Supplements the dynamic detector
    # (_detect_named_tech_mentions) with well-known, statically recognized
    # names so they match even without a trailing "API"/"SDK" in the text.
    "integrations": [
        "Stripe", "Twilio", "PayPal", "SendGrid", "Auth0", "Plaid",
        "Firebase Cloud Messaging", "Google Maps API", "Boto3", "AWS SDK",
        "Stream Chat", "Stream Video", "Gemini API", "ImageKit", "Mailtrap",
        "YouTube API",
    ],
}

# Internal ontology categories that don't have a 1:1 schema field are mapped
# here to the correct SkillInventory bucket. Languages, CS concepts, and
# third-party integrations/APIs each get their OWN bucket now — none of them
# fall into "tools" — per the categorization requirement that programming
# languages, APIs/SDKs, and CS concepts must not be labeled as Tools.
#
# NOTE: this requires SkillInventory to expose three additional fields:
#   languages: list[str] = []
#   concepts:  list[str] = []
#   apis:      list[str] = []
# (all optional, default empty list — fully backward compatible with
# existing callers that only read `all` or the original fields).
#
# If you'd rather not touch the schema right now, you can revert to the
# previous (less correct) behavior by changing the three lines below to
# map to "tools" instead — nothing else in this file depends on it.
INTERNAL_TO_SCHEMA: dict[str, str] = {
    "frontend": "frontend",
    "backend": "backend",
    "database": "database",
    "cloud": "cloud",
    "devops": "devops",
    "ai_ml": "ai_ml",
    "security": "security",
    "tools": "tools",
    "languages": "languages",       # CHANGED: was "tools"
    "concepts": "concepts",         # CHANGED: was "tools"
    "integrations": "apis",         # CHANGED: was "tools"
}

# Canonical (lowercased) terms that are also common English words or highly
# ambiguous out of context. These are deliberately excluded from the bare,
# full-text ontology scan (Pass 2), the fuzzy-match candidate pool (Pass 4),
# and the spaCy fallback (Pass 5) — matching them there would flag ordinary
# prose ("I will go home", "Vitamin C", "R&D") as a skill. They remain
# fully detectable via:
#   (a) explicit alias phrases with disambiguating context
#       ("Go language", "Gin framework", "database indexing", ...), and
#   (b) Pass 3, when the term appears as its own item in a delimited
#       skills/tech list (e.g. "Skills: Python, Go, R, Gin") — that
#       formatting is itself the "explicit mention" signal.
AMBIGUOUS_BARE_TERMS: set[str] = {"gin", "indexing", "go", "r", "c"}

# ---------------------------------------------------------------------------
# 2. ALIASES — lowercase variant -> canonical skill name
# ---------------------------------------------------------------------------
ALIASES: dict[str, str] = {
    # Frontend
    "reactjs": "React.js", "react js": "React.js", "react": "React.js",
    "vuejs": "Vue.js", "vue js": "Vue.js", "vue": "Vue.js",
    "next": "Next.js", "nextjs": "Next.js", "next js": "Next.js",
    "nuxtjs": "Nuxt.js", "nuxt": "Nuxt.js",
    "angularjs": "Angular", "angular js": "Angular",
    "tailwind": "Tailwind CSS", "tailwindcss": "Tailwind CSS",
    "shadcn": "shadcn/ui", "shadcn ui": "shadcn/ui",
    "threejs": "Three.js", "three js": "Three.js",
    "d3": "D3.js", "d3js": "D3.js",
    "ts": "TypeScript", "js": "JavaScript", "es6": "JavaScript",
    "ecmascript": "JavaScript",
    "pwa": "Progressive Web Apps", "pwas": "Progressive Web Apps",
    "wasm": "WebAssembly", "websocket": "WebSockets", "websockets": "WebSockets",

    # Backend / languages
    "nodejs": "Node.js", "node.js": "Node.js", "node": "Node.js",
    "expressjs": "Express.js", "express.js": "Express.js", "express js": "Express.js",
    "nestjs": "NestJS", "nest.js": "NestJS", "nest js": "NestJS",
    "golang": "Go",
    "go language": "Go", "go programming": "Go", "go programming language": "Go",
    "gin framework": "Gin", "gin gonic": "Gin", "gin-gonic": "Gin",
    "c language": "C", "c programming": "C", "c programming language": "C",
    "r language": "R", "r programming": "R", "rstats": "R",
    "dotnet": ".NET", ".net core": ".NET", "asp.net core": "ASP.NET",
    "rails": "Ruby on Rails", "ror": "Ruby on Rails",
    # REST API / RESTful API are the same technology — normalize to one
    # canonical name instead of surfacing both as separate skills.
    "restful": "REST API", "rest api": "REST API",
    "restful apis": "REST API", "rest apis": "REST API",
    "restful api": "REST API", "restful web services": "REST API",
    "rest": "REST API", "http api": "REST API", "graphql api": "GraphQL",
    "oop": "OOP", "oops": "OOP",
    "object oriented programming": "Object-Oriented Programming",
    "object oriented": "Object-Oriented Programming",
    "oop concepts": "OOP",
    "functional programming": "Functional Programming",
    "data structures and algorithms": "DSA",
    "data structures & algorithms": "DSA", "ds&a": "DSA", "dsa": "DSA",
    "microservice": "Microservices", "microservices architecture": "Microservices",
    "message queue": "Message Queues", "rabbit mq": "RabbitMQ",
    "kafka": "Apache Kafka",
    "multi-threading": "Multithreading", "multi threading": "Multithreading",
    "socketio": "Socket.IO", "socket io": "Socket.IO", "socket.io": "Socket.IO",

    # Database
    "postgres": "PostgreSQL", "postgressql": "PostgreSQL", "psql": "PostgreSQL",
    "mongo": "MongoDB", "mongo db": "MongoDB",
    "mssql": "Microsoft SQL Server", "sql server": "Microsoft SQL Server",
    "oracle": "Oracle Database", "oracle db": "Oracle Database",
    "no sql": "NoSQL", "nosql db": "NoSQL",
    "es": "Elasticsearch", "elastic search": "Elasticsearch",
    "firestore": "Firebase Firestore",
    "database indexing": "Indexing", "db indexing": "Indexing",
    "data indexing": "Indexing", "index optimization": "Indexing",

    # Cloud
    "amazon web services": "AWS", "aws cloud": "AWS",
    "azure": "Microsoft Azure",
    "google cloud platform": "Google Cloud", "gcp": "Google Cloud",
    "s3": "Amazon S3", "ec2": "Amazon EC2", "rds": "Amazon RDS",
    "lambda": "AWS Lambda", "aws lambda functions": "AWS Lambda",
    "gke": "Google Kubernetes Engine",

    # DevOps
    "ci cd": "CI/CD", "ci/cd pipelines": "CI/CD", "cicd": "CI/CD",
    "k8s": "Kubernetes",
    "github actions": "GitHub Actions",
    "gitlab ci/cd": "GitLab CI", "gitlab-ci": "GitLab CI",
    "shell script": "Shell Scripting", "bash scripting": "Shell Scripting",
    "iac": "Terraform", "infrastructure as code": "Terraform",
    "elk": "ELK Stack",

    # AI / ML
    "ml": "Machine Learning", "machine learning algorithms": "Machine Learning",
    "dl": "Deep Learning", "deep learning models": "Deep Learning",
    "nlp": "Natural Language Processing",
    "cv": "Computer Vision", "computer-vision": "Computer Vision",
    "genai": "Generative AI", "gen ai": "Generative AI",
    "generative ai": "Generative AI",
    "tf": "TensorFlow", "tensor flow": "TensorFlow",
    "sklearn": "scikit-learn", "scikit learn": "scikit-learn",
    "hf": "Hugging Face", "huggingface": "Hugging Face",
    "langchain": "LangChain",
    "llm": "LLM", "llms": "LLM",
    "large language model": "LLM", "large language models": "LLM",
    "openai": "OpenAI API", "chatgpt api": "OpenAI API",
    "rag": "RAG", "retrieval augmented generation": "RAG",
    "vector db": "Vector Databases", "vector database": "Vector Databases",
    "faiss": "FAISS",
    "prompt engineering": "Prompt Engineering",
    "spark": "Apache Spark", "pyspark": "Apache Spark",
    "jupyter notebook": "Jupyter", "jupyter notebooks": "Jupyter",
    "ab testing": "A/B Testing", "a-b testing": "A/B Testing",
    "mediapipe": "MediaPipe", "media pipe": "MediaPipe",

    # Security
    "json web token": "JWT", "json web tokens": "JWT", "jwt tokens": "JWT",
    "oauth": "OAuth2", "oauth 2": "OAuth2", "oauth 2.0": "OAuth2", "oauth2.0": "OAuth2",
    "open id connect": "OpenID Connect", "oidc": "OpenID Connect",
    "role based access control": "RBAC", "role-based access control": "RBAC",
    "single sign on": "SSO", "single sign-on": "SSO",
    "pen testing": "Penetration Testing", "pentest": "Penetration Testing",
    "pentesting": "Penetration Testing",
    "ssl": "SSL/TLS", "tls": "SSL/TLS",

    # Tools
    "ms excel": "Microsoft Excel", "excel": "Microsoft Excel",
    "power bi": "Power BI", "powerbi": "Power BI",
    "vscode": "VS Code", "visual studio code": "VS Code",
    "intellij": "IntelliJ IDEA",
    "google analytics": "Google Analytics", "ga4": "Google Analytics",
    "ms office": "Microsoft Office", "msoffice": "Microsoft Office",
    "adobe xd": "Adobe XD",
    "agile methodology": "Agile", "agile methodologies": "Agile",
    "scrum master": "Scrum",

    # Third-party integrations / named APIs
    "gemini": "Gemini API", "geminiapi": "Gemini API",
    "google gemini": "Gemini API", "gemini api": "Gemini API",
    "gemini pro": "Gemini API",
    "imagekit": "ImageKit", "imagekit.io": "ImageKit", "image kit": "ImageKit",
    "mailtrap": "Mailtrap",
    "youtube api": "YouTube API", "youtube data api": "YouTube API",
    "yt api": "YouTube API", "youtube data api v3": "YouTube API",
    "streamchat": "Stream Chat", "stream-chat": "Stream Chat",
    "getstream chat": "Stream Chat", "getstream": "Stream Chat",
    "streamvideo": "Stream Video", "stream-video": "Stream Video",
    "getstream video": "Stream Video",
}

# Longest-alias-first ordering avoids a shorter alias (e.g. "next") from
# shadowing a longer, more specific one (e.g. "next js") during phrase
# matching; also improves precision of the compiled combined-regex pass.
_SORTED_ALIASES: list[tuple[str, str]] = sorted(
    ALIASES.items(), key=lambda kv: len(kv[0]), reverse=True
)

FUZZY_THRESHOLD = 90          # WRatio score cutoff (0-100); conservative to avoid FPs
FUZZY_MIN_TOKEN_LEN = 4        # skip very short tokens (handled by exact pass already)
FUZZY_LEN_RATIO_MIN = 0.6      # guards against short-vs-long substring false positives

# spaCy entity labels worth checking against the ontology/aliases
_SPACY_LABELS = {"ORG", "PRODUCT", "WORK_OF_ART"}

# Suffix keywords that, when preceded by a capitalized name, strongly signal
# a named technology mention (e.g. "Stripe API", "Twilio SDK") even when
# that name isn't in our fixed ontology. Used by _detect_named_tech_mentions
# to catch project/experience bullets that reference tools we don't have
# hardcoded.
#
# CHANGED: "Platform" and "Engine" were removed. They are almost always
# generic *product descriptions* in resume text ("Video Communication
# Platform", "Recommendation Engine", "Personalized Health Platform"), not
# real technology-name suffixes, and were the single biggest source of
# false positives in this detector. API/SDK/CLI/Toolkit are high-signal
# suffixes; Framework/Library are kept but guarded by
# GENERIC_DESCRIPTOR_WORDS below.
_TECH_SUFFIX_KEYWORDS = ("API", "SDK", "Framework", "Library", "CLI", "Toolkit")
_NAMED_TECH_PATTERN = re.compile(
    r"\b((?:[A-Z][A-Za-z0-9]*\s+){0,2}[A-Z][A-Za-z0-9]*)\s+"
    rf"({'|'.join(_TECH_SUFFIX_KEYWORDS)})\b"
)

# Leading filler words to strip from a captured name before treating it as
# a real technology, e.g. "The Stripe API" -> base name "Stripe" (not "The
# Stripe"). Prevents generic phrases like "The API" or "Our Platform" from
# being treated as a discovered skill.
_GENERIC_NAME_STOPWORDS = {
    "the", "this", "that", "these", "those", "a", "an", "our", "your",
    "new", "old", "existing", "legacy", "internal", "external", "custom",
    "core", "main", "primary", "following", "above", "below", "web", "app",
    "backend", "frontend", "client", "server", "public", "private",
    # NEW: common resume action-verbs/adverbs that precede a real tech name
    # in bullet points ("Integrated Gemini API", "Successfully Implemented
    # Stripe SDK"). Without stripping these, the captured "name" becomes
    # "Integrated Gemini" instead of "Gemini", which produced a separate,
    # non-canonical duplicate skill instead of resolving to "Gemini API".
    "integrated", "integrating", "implemented", "implementing", "built",
    "building", "developed", "developing", "designed", "designing",
    "created", "creating", "used", "using", "utilized", "utilizing",
    "leveraged", "leveraging", "deployed", "deploying", "configured",
    "configuring", "engineered", "engineering", "architected", "wrote",
    "writing", "authored", "added", "adding", "enabled", "enabling",
    "adopted", "adopting", "employed", "employing", "incorporated",
    "incorporating", "applied", "applying", "established", "establishing",
    "constructed", "constructing", "produced", "delivered", "delivering",
    "shipped", "shipping", "launched", "launching", "maintained",
    "maintaining", "optimized", "optimizing", "migrated", "migrating",
    "automated", "automating", "streamlined", "streamlining",
    "successfully", "recently", "currently", "actively", "extensively",
    "primarily", "also", "additionally",
}

# NEW: Generic descriptive words that show up constantly in resume "built a
# ___ platform/system" project descriptions. Unlike _GENERIC_NAME_STOPWORDS
# (which only strips LEADING filler words so the rest of the phrase can
# still match), this blocklist is checked against EVERY word in the
# candidate name — if any word matches, the whole candidate is rejected as
# a descriptive phrase rather than a real technology name. This is what
# stops things like "Video Communication Platform", "Air Quality Health
# Platform", "Personalized Health Platform", "Real Time Communication
# Platform", and "Language Learning Platform" from ever being treated as
# skills, and also guards the remaining Framework/Library suffixes against
# similar generic phrasing ("Testing Framework", "UI Component Library").
# Not exhaustive by design — extend as you see new false positives.
GENERIC_DESCRIPTOR_WORDS: set[str] = {
    "video", "audio", "health", "air", "quality", "personalized", "real",
    "time", "language", "learning", "communication", "chat", "calling",
    "management", "tracking", "detection", "recognition", "analysis",
    "recommendation", "booking", "payment", "social", "media", "content",
    "user", "customer", "data", "search", "notification", "email",
    "messaging", "file", "image", "photo", "music", "weather", "news",
    "shopping", "commerce", "ecommerce", "food", "delivery", "travel",
    "fitness", "finance", "banking", "education", "gaming", "game",
    "testing", "design", "system", "platform", "service", "application",
    "mobile", "dashboard", "portal", "network", "monitoring", "scheduling",
    "reservation", "inventory", "task", "project", "workflow",
    "automation", "chatbot", "bot", "assistant", "matching", "resume",
    "job", "hiring", "recruitment", "analytics", "sharing", "streaming",
}

# OCR-driven noise: collapse common misreads before matching. Conservative
# and targeted at tokens that would otherwise silently fail to match.
_OCR_CHAR_FIXES = {
    "\u2019": "'", "\u2018": "'",   # curly quotes
    "\u201c": '"', "\u201d": '"',
    "\u2013": "-", "\u2014": "-",   # en/em dash -> hyphen
    "\u00a0": " ",                   # non-breaking space
    "\ufb01": "fi", "\ufb02": "fl",  # ligatures
}


class SkillExtractor:
    """
    Extracts, normalizes, categorizes, and deduplicates technical skills
    from resume text.

    Matching pipeline (each pass only adds skills the previous passes missed):
        1. Alias exact match (word-boundary regex over normalized text)
        2. Ontology exact match
        3. Phrase-candidate exact match (handles comma/pipe/newline separated lists)
        4. RapidFuzz fuzzy match   (optional, catches typos/OCR noise)
        5. spaCy NER fallback      (optional, catches named tech entities)
        6. Dynamic named-tech detection (catches unlisted APIs/SDKs/
           frameworks mentioned in project/experience prose, e.g.
           "Stripe API", "Twilio SDK")
    """

    def __init__(self, fuzzy: bool = True, use_spacy: bool = True) -> None:
        self._fuzzy_enabled = fuzzy and RAPIDFUZZ_AVAILABLE
        self._spacy_enabled = use_spacy and SPACY_AVAILABLE

        self.skill_to_category: dict[str, str] = {
            skill.lower(): category
            for category, skills in SKILL_ONTOLOGY.items()
            for skill in skills
        }

        self.canonical_skills: dict[str, str] = {
            skill.lower(): skill
            for skills in SKILL_ONTOLOGY.values()
            for skill in skills
        }

        # Fuzzy candidate pool excludes ambiguous bare terms (see
        # AMBIGUOUS_BARE_TERMS) so typo-tolerant matching can't reintroduce
        # exactly what the exact-match pass deliberately excludes.
        self._all_canonical: list[str] = sorted(
            k for k in self.canonical_skills if k not in AMBIGUOUS_BARE_TERMS
        )

        # Pre-compile per-term regex patterns once (huge win vs. compiling
        # inside the hot loop on every extract() call across many resumes).
        self._alias_patterns: list[tuple[re.Pattern, str]] = [
            (self._boundary_pattern(alias), canonical)
            for alias, canonical in _SORTED_ALIASES
        ]
        # Ambiguous bare terms (e.g. "gin", "indexing", "go", "r", "c") are
        # deliberately skipped here: they must not match as a loose
        # substring anywhere in free-flowing prose. They're still found via
        # aliases above (with disambiguating context) or Pass 3 below (when
        # they appear as a standalone item in a delimited skills list).
        self._ontology_patterns: list[tuple[re.Pattern, str]] = [
            (self._boundary_pattern(lower), canonical)
            for lower, canonical in sorted(
                self.canonical_skills.items(), key=lambda kv: len(kv[0]), reverse=True
            )
            if lower not in AMBIGUOUS_BARE_TERMS
        ]

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def extract(self, text: str, sections: dict[str, str] | None = None) -> SkillInventory:
        """
        Extract skills from resume text and optional pre-parsed sections.

        Skills-bearing sections are weighted first (skills, projects,
        experience, summary, certifications, achievements) then the full
        raw text is appended as a catch-all, so nothing is missed even if
        section detection upstream was imperfect.
        """
        section_keys = (
            "skills", "projects", "experience",
            "summary", "certifications", "achievements",
        )
        candidate_text = "\n".join(
            part
            for part in (
                [sections.get(key, "") for key in section_keys] if sections else []
            ) + [text]
            if part
        )

        found = self.find_skills(candidate_text)

        grouped: dict[str, list[str]] = defaultdict(list)
        for skill in found:
            # CHANGED: default fallback category is now "integrations"
            # (-> "apis" bucket) instead of "tools". The only skills that
            # ever hit this fallback are ones NOT in the static ontology at
            # all — i.e. results from Pass 6 (dynamic named-tech mentions),
            # which are almost always unlisted third-party APIs/SDKs. Those
            # belong in "apis", not "tools", per the categorization
            # requirement.
            internal_category = self.skill_to_category.get(skill.lower(), "integrations")
            schema_bucket = INTERNAL_TO_SCHEMA.get(internal_category, "apis")
            grouped[schema_bucket].append(skill)

        return SkillInventory(
            all=found,
            frontend=grouped.get("frontend", []),
            backend=grouped.get("backend", []),
            database=grouped.get("database", []),
            cloud=grouped.get("cloud", []),
            devops=grouped.get("devops", []),
            ai_ml=grouped.get("ai_ml", []),
            tools=grouped.get("tools", []),
            security=grouped.get("security", []),
            languages=grouped.get("languages", []),  # NEW — requires schema field
            concepts=grouped.get("concepts", []),      # NEW — requires schema field
            apis=grouped.get("apis", []),              # NEW — requires schema field
        )

    def find_skills(self, text: str) -> list[str]:
        """
        Returns a deduplicated, order-preserving list of canonical skill
        names found in `text`. Order reflects first occurrence in the text
        so downstream consumers relying on ordering (e.g. "primary skills
        first") behave predictably; ties are broken alphabetically only in
        the underlying set operations, not in final output.
        """
        if not text or not text.strip():
            return []

        cleaned = self._clean_ocr_noise(text)
        normalized = self._normalize(cleaned)

        # Use an OrderedDict-as-ordered-set to preserve first-seen order
        # while still getting O(1) membership checks.
        found: "OrderedDict[str, None]" = OrderedDict()

        def add(canonical: str) -> None:
            found.setdefault(canonical, None)

        # ── Pass 1: alias exact match (pre-compiled patterns) ────────────
        for pattern, canonical in self._alias_patterns:
            if pattern.search(normalized):
                add(canonical)

        # ── Pass 2: ontology exact match (pre-compiled patterns) ─────────
        for pattern, canonical in self._ontology_patterns:
            if pattern.search(normalized):
                add(canonical)

        # ── Pass 3: phrase-candidate exact match ──────────────────────────
        # Catches multi-word skills that straddle punctuation oddly (common
        # after OCR or PDF-to-text flattening), e.g. "Spring  Boot" or
        # "Node .js" with irregular whitespace, by looking at cleaned chunks
        # rather than the fully-stripped normalized string.
        for phrase in self._phrase_candidates(cleaned):
            lower = re.sub(r"\s+", " ", phrase.lower()).strip()
            if lower in ALIASES:
                add(ALIASES[lower])
            elif lower in self.canonical_skills:
                add(self.canonical_skills[lower])

        already = {s.lower() for s in found}

        # ── Pass 4: RapidFuzz fuzzy matching ──────────────────────────────
        if self._fuzzy_enabled:
            for canonical in self._fuzzy_match(cleaned, already_found=already):
                add(canonical)
                already.add(canonical.lower())

        # ── Pass 5: spaCy NER fallback ─────────────────────────────────────
        if self._spacy_enabled:
            for canonical in self._spacy_extract(cleaned, already_found=already):
                add(canonical)
                already.add(canonical.lower())

        # ── Pass 6: dynamic named-tech mention detection ─────────────────
        # Catches APIs/SDKs/frameworks/tools mentioned in project or
        # experience bullets that aren't in the fixed ontology at all
        # (e.g. "integrated the Stripe API", "used the Twilio SDK"),
        # which none of the above passes can find since they only match
        # against a known list.
        for mention in self._detect_named_tech_mentions(cleaned, already_found=already):
            add(mention)
            already.add(mention.lower())

        return list(found.keys())

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _boundary_pattern(term: str) -> re.Pattern:
        """
        Word-boundary-aware pattern for a normalized (lowercase, limited
        charset) term. Uses (?<![\\w.]) on the left instead of a plain \\w
        boundary so that short aliases (e.g. "js", "ts", "go") don't
        spuriously match inside dotted names like "Node.js" or "Next.js".
        The right side stays a plain (?!\\w) boundary — excluding '.' there
        too would incorrectly block matches right before an ordinary
        sentence-ending period (e.g. "...built it in TypeScript."). Canonical
        names that themselves contain a dot are now single ontology entries
        (e.g. "React.js", "Vue.js", "Express.js") rather than a short bare
        form plus a separate dotted form, which is what actually prevents
        the "Vue" vs "Vue.js" prefix-collision this pattern used to guard
        against on the right side.
        """
        escaped = re.escape(term)
        return re.compile(rf"(?<![\w.]){escaped}(?!\w)")

    @staticmethod
    def _clean_ocr_noise(text: str) -> str:
        """
        Normalizes common OCR/PDF-extraction artifacts (curly quotes, en/em
        dashes, non-breaking spaces, ligatures) and collapses stray internal
        line-breaks that OCR engines insert mid-word (e.g. "Java-\nScript"),
        without altering intentional word boundaries.
        """
        for bad, good in _OCR_CHAR_FIXES.items():
            text = text.replace(bad, good)
        # Rejoin hyphen/line-break splits produced by OCR/PDF wrapping,
        # e.g. "Type-\nScript" -> "TypeScript". Deliberately narrow (only
        # a hyphen directly before the line break) so it doesn't swallow
        # genuine newline delimiters between skills-list items — those are
        # left intact for _phrase_candidates to split on. The bare-word/
        # alias regex passes don't need this either: _normalize() already
        # collapses any newline into a space for that matching path.
        text = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", text)
        return text

    @staticmethod
    @lru_cache(maxsize=4096)
    def _normalize(text: str) -> str:
        return re.sub(r"[^a-z0-9+/#.-]+", " ", text.lower())

    @staticmethod
    def _phrase_candidates(text: str) -> set[str]:
        phrases: set[str] = set()
        for chunk in re.split(r"[,;:|\n()/•·]+", text):
            clean = re.sub(r"\s+", " ", chunk).strip(" -:").strip()
            if clean and 1 <= len(clean.split()) <= 4:
                phrases.add(clean)
        return phrases

    def _fuzzy_match(self, text: str, already_found: set[str]) -> set[str]:
        """
        Catches near-matches from typos or OCR misreads (e.g. "Djnago" ->
        "Django", "Postgress" -> "PostgreSQL"). Deliberately conservative:
        raised score cutoff, minimum token length, and a length-ratio guard
        prevent short/unrelated tokens from matching long canonical names
        via partial substring overlap (e.g. "and" -> "Cassandra").
        """
        if not RAPIDFUZZ_AVAILABLE:
            return set()

        extra: set[str] = set()

        tokens: list[str] = re.findall(r"[A-Za-z0-9][A-Za-z0-9.#+\-]*", text)
        candidates: list[str] = list(tokens)
        for n in (2, 3):
            candidates += [" ".join(tokens[i: i + n]) for i in range(len(tokens) - n + 1)]

        already_lower = set(already_found)
        seen_candidates: set[str] = set()

        for candidate in candidates:
            c_lower = candidate.lower()
            if (
                c_lower in already_lower
                or c_lower in seen_candidates
                or len(c_lower) < FUZZY_MIN_TOKEN_LEN
            ):
                continue
            seen_candidates.add(c_lower)

            result = rf_process.extractOne(
                c_lower,
                self._all_canonical,
                scorer=fuzz.WRatio,
                score_cutoff=FUZZY_THRESHOLD,
            )
            if not result:
                continue

            matched_lower, _score, _idx = result

            shorter = min(len(c_lower), len(matched_lower))
            longer = max(len(c_lower), len(matched_lower))
            if longer == 0 or shorter / longer < FUZZY_LEN_RATIO_MIN:
                continue

            canonical = self.canonical_skills[matched_lower]
            extra.add(canonical)
            already_lower.add(matched_lower)

        return extra

    def _detect_named_tech_mentions(self, text: str, already_found: set[str]) -> set[str]:
        """
        Scans the ORIGINAL-cased (not lowercased) text for capitalized
        name(s) immediately followed by a suffix keyword like "API", "SDK",
        "Framework", or "Library" — e.g. "Stripe API", "Twilio SDK",
        "Plaid API" — and treats the full phrase as a discovered skill.

        This targets exactly the gap the fixed ontology can't cover:
        specific third-party integrations mentioned in project/experience
        bullets that are impossible to fully enumerate in advance.

        Deliberately conservative to avoid noise:
          - requires a capitalized name (proper-noun heuristic), not just
            any lowercase word, so "the api" / "internal library" can't match;
          - strips leading filler words ("The Stripe API" -> "Stripe API");
          - rejects the ENTIRE candidate if any word in the name is a
            generic descriptor (see GENERIC_DESCRIPTOR_WORDS) — this is
            what stops "Video Communication Platform"-style project
            descriptions from being extracted as skills;
          - skips a match entirely if the base name is already a known
            alias/canonical (e.g. "REST API", "React Framework") since
            those are already correctly captured with their real canonical
            name and category by the earlier passes — this pass only adds
            genuinely new, unlisted technologies.
        """
        extra: set[str] = set()
        already_lower = set(already_found)

        for match in _NAMED_TECH_PATTERN.finditer(text):
            raw_name, suffix = match.group(1), match.group(2)
            words = raw_name.split()

            while words and words[0].lower() in _GENERIC_NAME_STOPWORDS:
                words.pop(0)
            if not words:
                continue

            # NEW: reject the whole candidate if ANY remaining word is a
            # generic descriptor (not just the leading word). This is the
            # fix for false positives like "Personalized Health Platform"
            # or "Language Learning Platform" (pre-suffix-list-trim) and
            # "Testing Framework" / "UI Component Library" style phrases.
            if any(w.lower() in GENERIC_DESCRIPTOR_WORDS for w in words):
                continue

            base_name = " ".join(words)
            base_lower = base_name.lower()
            phrase = f"{base_name} {suffix}"
            phrase_lower = phrase.lower()

            # NEW: resolve to the canonical form if the base name OR the
            # full phrase is already a known alias/ontology entry, instead
            # of unconditionally skipping (old behavior) or unconditionally
            # keeping the raw phrase. This is what turns a descriptive
            # bullet like "Integrated Gemini API" into the single canonical
            # "Gemini API" — never a separate, non-canonical duplicate —
            # while genuinely unlisted technologies (e.g. "Plaid API") still
            # pass through unchanged since they have no canonical mapping.
            if base_lower in ALIASES:
                canonical = ALIASES[base_lower]
            elif base_lower in self.canonical_skills:
                canonical = self.canonical_skills[base_lower]
            elif phrase_lower in ALIASES:
                canonical = ALIASES[phrase_lower]
            elif phrase_lower in self.canonical_skills:
                canonical = self.canonical_skills[phrase_lower]
            else:
                canonical = phrase  # genuinely unlisted technology - keep as-is

            canonical_lower = canonical.lower()
            if canonical_lower in already_lower or base_lower in already_lower:
                continue  # already captured (usually by an earlier pass)

            extra.add(canonical)
            already_lower.add(base_lower)
            already_lower.add(canonical_lower)

        return extra

    def _spacy_extract(self, text: str, already_found: set[str]) -> set[str]:
        """
        Runs spaCy NER as a last-resort fallback for named technologies
        phrased as proper nouns that slipped past exact/fuzzy matching.
        Restricted to ORG/PRODUCT/WORK_OF_ART labels and still requires an
        exact ontology/alias hit — this pass improves recall on entity
        boundaries, not fuzzy semantic matching.
        """
        if _nlp is None:
            return set()

        extra: set[str] = set()
        already_lower = set(already_found)

        doc = _nlp(text[:100_000])

        for ent in doc.ents:
            if ent.label_ not in _SPACY_LABELS:
                continue
            e_lower = ent.text.lower().strip()
            if e_lower in already_lower or len(e_lower) < 2:
                continue

            if e_lower in ALIASES:
                extra.add(ALIASES[e_lower])
                already_lower.add(e_lower)
            elif e_lower in self.canonical_skills:
                extra.add(self.canonical_skills[e_lower])
                already_lower.add(e_lower)

        return extra


# ---------------------------------------------------------------------------
# REQUIRED SCHEMA CHANGE (models/schemas.py)
# ---------------------------------------------------------------------------
# SkillInventory needs three new optional fields so languages, CS concepts,
# and third-party API/SDK integrations stop being mislabeled as "tools".
# This is additive and backward compatible — existing code reading `.all`,
# `.frontend`, `.tools`, etc. is unaffected.
#
#   class SkillInventory(BaseModel):
#       ...existing fields...
#       languages: list[str] = Field(default_factory=list)
#       concepts:  list[str] = Field(default_factory=list)
#       apis:      list[str] = Field(default_factory=list)
#
# If SkillInventory is a dataclass instead of a Pydantic model, use:
#       languages: list[str] = field(default_factory=list)
#       concepts:  list[str] = field(default_factory=list)
#       apis:      list[str] = field(default_factory=list)
#
# If you'd rather not touch the schema right now, revert the three lines
# in INTERNAL_TO_SCHEMA above ("languages"/"concepts"/"integrations") back
# to "tools", and change the extract() fallback back to "tools" — the rest
# of this file works unchanged either way.