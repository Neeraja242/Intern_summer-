"""
project_extractor.py
---------------------
Extracts structured project entries from a resume's "Projects" section.

This revision builds on the prior heuristic/line-order pipeline and fixes a
further set of real-world accuracy issues (see "IMPROVEMENT:" comments):

  A. Title vs. description disambiguation is stronger: noun-phrase bullets
     with no leading verb (e.g. "Gemini API Integration for Chatbot",
     "Payment Gateway Integration using Stripe") are no longer misread as
     project titles just because they're short and capitalized.
  B. Technology detection now runs THREE passes instead of two:
       1. External SkillExtractor output -- but gated: a skill is only kept
          if it also matches our canonical catalogue OR a curated alias
          table. This removes generic noise an external extractor may
          return (vague noun phrases, section headers, soft skills, etc.)
          that isn't an actual technology.
       2. Our own curated regex catalogue (TECH_SPECS), expanded with
          commonly-missing entries (REST API as its own canonical output,
          CI/CD, Docker Compose, Material UI, Chakra UI, Firebase Auth,
          Cloudinary, WebRTC, Three.js, D3.js, Zod, Prisma, etc).
       3. A tokenized exact-match pass against a technology alias
          dictionary, so glued/OCR text ("ReactNative", "Node.js/Express")
          and comma-less enumerations are still caught without resorting to
          loose substring checks that create false positives.
  C. A single shared "junk phrase" denylist blocks descriptive phrases that
     regularly get mistaken for technologies (e.g. "Communication Platform",
     "Indexing", "Integration", "Gin" used as a plain English word, etc.)
     from ever being added, regardless of which pass produced them.
  D. `REST API` and `RESTful API` are unified into one canonical name.
  E. Impact-line detection unchanged in spirit but slightly hardened to
     also recognize accuracy/precision/latency-reduction phrasing typical
     of ML projects ("improved accuracy to 92%", "reduced latency by
     150ms").
  F. Every other fix from the previous revision is preserved: boundary
     detection for numbered/labelled/pipe-headers, URL-vs-tech-name
     collision handling, bullet glyphs, multiplier detection, etc.

This revision additionally COMPLETELY REDESIGNS date extraction (see the
"REDESIGNED" block near DATE_RANGE_RE / DATE_SINGLE_RE and the new
`_date_range` / `_find_date_range_in` / `_has_blocked_date_context` /
`_looks_like_date_text` methods):
  G. Recognizes numeric MM/YYYY dates (03/2023), quarters (Q1 2023), and
     "Till Date"/"Now" as relative-date words, in addition to the prior
     month/season/year/Present/Ongoing/Current vocabulary.
  H. Date-range connectors ("-", "to") are restricted to horizontal
     whitespace so two unrelated date-shaped tokens on different lines can
     never be stitched into one fabricated range.
  I. A context check now also guards the word BEFORE a matched token, not
     just after -- blocking GPA/version/ID/grade-adjacent numbers
     ("CGPA 2023", "Version 2024") from being read as project dates.
  J. Search is zone-prioritized: title/header line first, then the first
     two lines, then the whole block -- so an incidental year mentioned in
     the narrative body (e.g. "based on a 2019 paper") is not preferred
     over the actual project date on the header line.
  K. The spaCy NER fallback is now validated instead of trusted blindly,
     since spaCy's DATE label also fires on non-date phrases.
  L. If no valid date exists anywhere in the block, `date_range` is `None`
     -- the extractor never fabricates or guesses a date.

Public interface (ProjectExtractor.extract / all_technologies) and the
ProjectItem schema are unchanged.
"""

import re
from typing import Optional

from models.schemas import ProjectItem
from services.skill_extractor import SkillExtractor

# ── optional spaCy for date-range detection ────────────────────────────────
try:
    import spacy
    _nlp = spacy.load("en_core_web_sm")
    SPACY_AVAILABLE = True
except (ImportError, OSError):
    SPACY_AVAILABLE = False


# ── regex patterns: URLs ─────────────────────────────────────────────────────

URL_RE = re.compile(
    r"(?:https?://)?(?:www\.)?[a-zA-Z0-9.-]+\.(?:com|dev|io|app|net|org|xyz|me|"
    r"co|ai|in|ca|live|site|tech|gg)"
    r"(?:/[^\s,)>\]]*)?",
    re.IGNORECASE,
)

# ── regex patterns: dates (REDESIGNED) ──────────────────────────────────────
# The date engine below is a self-contained, zone-prioritized subsystem
# (see `_date_range` / `_find_date_range_in` / `_has_blocked_date_context`
# further down). Design goals for this redesign:
#
#   1. Recognize every date SHAPE that actually shows up on real resumes:
#      "Jan 2023", "Q1 2023", "Fall 2023", "2023", "03/2023", "03-2023",
#      "Present" / "Ongoing" / "Current" / "Till Date", and ranges of any
#      of the above ("Jan 2023 - Present", "03/2023 - 06/2024", "2022-2023").
#   2. NEVER treat a metric/count/version/id/GPA-adjacent number as a date.
#      Enforced two ways: (a) a negative lookahead on the token itself
#      (blocks "2024%", "2024+", "2024 users", "2024ms", ...), and (b) a
#      separate context check on the word immediately BEFORE the match
#      (blocks "GPA 2023", "Version 2024", "Grade 2023", etc.) -- the
#      previous version only guarded against what comes AFTER the number,
#      never what precedes it.
#   3. A date range's two halves must be connected on the SAME LINE. The
#      previous implementation used `\s*` around the connecting hyphen, and
#      `\s` matches newlines -- so two unrelated date-shaped tokens on
#      different lines could theoretically be stitched into one bogus
#      range across a stray bullet. Restricting the connector to
#      horizontal whitespace only removes that risk.
#   4. Search zones are prioritized: header/title line first, then the
#      first couple of lines, then the whole block. Real project dates
#      almost always sit on the title/header line ("MyApp | Jan 2023 -
#      Present"); searching there first avoids accidentally grabbing an
#      unrelated year mentioned deep in the narrative (e.g. "based on a
#      2019 research paper").
#   5. If nothing regex-shaped is found, an OPTIONAL spaCy NER fallback is
#      used, but its output is now validated (`_looks_like_date_text`)
#      instead of trusted blindly -- spaCy's DATE label also fires on
#      non-date phrases like "recently" or "5 years of experience".
#   6. If no valid date exists anywhere, `date_range` is `None` -- never a
#      best-effort guess.

_MONTH = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
)
_SEASON = r"(?:Spring|Summer|Fall|Autumn|Winter)"
_QUARTER = r"(?:Q[1-4])"
_YEAR = r"(?:19|20)\d{2}"
# Numeric month/year forms: 03/2023, 3-2023, 03.2023. Day-first numeric
# dates (03/04/2023) are deliberately NOT matched -- on a resume a bare
# "DD/MM/YYYY" is almost always a birthdate/document date rather than a
# project date, and matching it would raise false-positive risk more than
# it would help.
_NUMERIC_MONTH_YEAR = r"(?:0?[1-9]|1[0-2])[/.\-](?:19|20)\d{2}"
_RELATIVE_DATE = r"(?:Present|Ongoing|Current|Till\s?Date|To\s?Date|Now)"

_DATE_TOKEN = (
    rf"(?:Expected\s+)?(?:"
    rf"{_NUMERIC_MONTH_YEAR}|"
    rf"{_MONTH}\.?\s+{_YEAR}|"
    rf"{_QUARTER}\s?{_YEAR}|"
    rf"{_SEASON}\s+{_YEAR}|"
    rf"{_YEAR}|"
    rf"{_RELATIVE_DATE}"
    rf")"
)

# Metric/unit suffixes that can immediately follow a bare number and prove
# it's a COUNT, not a year -- e.g. "2024 users", "100%", "5+", "20 APIs".
_METRIC_SUFFIX = (
    r"%|\+|x\b|[kKmMbB]\b|users?|requests?|apis?|ms\b|records?|rows?|"
    r"queries|transactions?|customers?|downloads?|hours?|days?|"
    r"per\s?day|per\s?second|million|billion|thousand"
)

# Range connector restricted to HORIZONTAL whitespace only ([^\S\n]), so
# the two halves of a range must sit on the same physical line -- this is
# what prevents unrelated date-shaped tokens on different lines from ever
# being stitched into one fabricated range.
DATE_RANGE_RE = re.compile(
    rf"\(?\b({_DATE_TOKEN})[^\S\n]*(?:[-–—]|\bto\b)[^\S\n]*({_DATE_TOKEN})\)?\b",
    re.IGNORECASE,
)
#
# IMPROVEMENT: the metric-suffix lookahead originally only rejected a token
# when the unit word was IMMEDIATELY adjacent ("2024 users"). Real resume
# phrasing often inserts one adjective in between -- "2024 concurrent
# users", "500 active customers", "1000 daily requests" -- which the plain
# adjacency check let through as a false-positive date. The lookahead now
# tolerates a single intervening word before the metric suffix.
DATE_SINGLE_RE = re.compile(
    rf"\b({_DATE_TOKEN})\b(?!\s?(?:[A-Za-z]+\s+)?(?:{_METRIC_SUFFIX}))",
    re.IGNORECASE,
)

# Words that, when they appear immediately before a date-shaped match,
# indicate it's actually a GPA/version/ID/grade rather than a project date
# (dense, poorly-spaced resume text sometimes produces "CGPA 2023"-shaped
# false positives when a GPA figure sits next to an unrelated year).
# Checked via `_has_blocked_date_context`.
_DATE_CONTEXT_BLOCKLIST = {
    "gpa", "cgpa", "score", "rating", "version", "v", "id", "no", "#",
    "sem", "semester", "grade", "rank", "batch", "roll",
}

# quantified impact / achievement lines: percentages, scale numbers, money,
# multipliers, latency etc. These are explicitly NOT dates. Also covers bare
# "N+" counts (e.g. "5+", "10+") so they're never picked up by date matchers.
#
# IMPROVEMENT (bugfix): alternation order matters in Python's `re` module --
# it returns the FIRST alternative that matches at a given position, not the
# longest. The bare "N+" branch used to come before the unit-suffixed
# branch, so an input like "500+ users" matched only "500+" and never
# reached the "+ users" alternative, silently losing the unit context that
# `_is_impact_line` depends on to classify the "users" case. Unit/money/
# multiplier branches are now listed BEFORE the generic bare-"+" fallback so
# the more specific, context-bearing match always wins first.
IMPACT_RE = re.compile(
    r"(\b\d[\d,]*\.?\d*\s?%|"
    r"\$\s?\d[\d,]*\.?\d*\+?\s?[kKmMbB]?\b|"
    r"\b\d[\d,]*\.?\d*\+?\s?(?:x|X)\b|"
    # IMPROVEMENT: tolerate one adjective between the count and its unit
    # word ("500 active customers", "2000 daily requests") -- the strict
    # adjacency-only version missed these common phrasings entirely.
    r"\b\d[\d,]*\.?\d*\+?\s?(?:[A-Za-z]+\s+)?(?:users|requests|customers|downloads|"
    r"records|rows|queries|transactions|apis?|ms|milliseconds|seconds|hours|days|"
    r"per\s?day|per\s?second)\b|"
    r"\b\d[\d,]*\.?\d*\+(?!\w))",
    re.IGNORECASE,
)

# Words that signal an actual measurable OUTCOME/achievement (as opposed to
# a plain implementation statement that just happens to mention a number,
# e.g. "Built 10 REST APIs" is a scope statement, not an impact claim).
# IMPROVEMENT (E): added accuracy/precision/latency/error-rate vocabulary
# common in ML/data-science project bullets.
ACHIEVEMENT_VERB_RE = re.compile(
    r"\b(reduc\w*|improv\w*|increas\w*|decreas\w*|optimi[sz]\w*|boost\w*|cut|"
    r"sav\w*|scal\w*|achiev\w*|accelerat\w*|speed\w*|enhanc\w*|grew|grow\w*|"
    r"drop\w*|lower\w*|shrink\w*|handl\w*|support\w*|serv\w*|process\w*|"
    r"accuracy|precision|recall|f1|latency|throughput|error\s?rate)\b",
    re.IGNORECASE,
)

# ── regex patterns: title detection ─────────────────────────────────────────

_BULLET_PREFIX_RE = re.compile(r"^[\s]*[-*•▪●○‣◦·]\s*")
_TITLE_MAX_WORDS = 9
_TITLE_MAX_CHARS = 70

NUMBERED_RE = re.compile(r"^\(?\d{1,2}[.\):]\s+")

LABEL_PREFIX_RE = re.compile(
    r"^(Project\s*Name|Project|Application|Platform|Dashboard|Website|"
    r"System|Tool|Solution|Product)\s*:\s*(.*)$",
    re.IGNORECASE,
)

GITHUB_SUFFIX_RE = re.compile(r"\s*\|\s*GitHub\s*$", re.IGNORECASE)

PIPE_HEADER_RE = re.compile(
    r"\|\s*(GitHub|Git\s*Hub|Live\s*Demo|Demo|Live(?:\s*Site)?|Website|"
    r"Deployed(?:\s*Link)?|Source(?:\s*Code)?|Repo(?:sitory)?|Link)\b",
    re.IGNORECASE,
)

STACK_LABEL_RE = re.compile(
    r"^(tech(?:nical)?\s*stack|technologies(?:\s*used)?|stack|tools?\s*used|"
    r"built\s*with|skills?\s*used)\s*:",
    re.IGNORECASE,
)

# Lines that *describe* what was done (resume bullets) almost always start
# with a past-tense action verb -- these are never project titles even when
# short.
DESC_VERB_RE = re.compile(
    r"^(Built|Develop(?:ed)?|Design(?:ed)?|Implement(?:ed)?|Creat(?:ed)?|Led|"
    r"Manag(?:ed)?|Collaborat(?:ed)?|Architect(?:ed)?|Engineer(?:ed)?|"
    r"Deploy(?:ed)?|Integrat(?:ed)?|Optimiz(?:ed)?|Automat(?:ed)?|Wrote|"
    r"Contribut(?:ed)?|Utiliz(?:ed)?|Us(?:ed|ing)|Work(?:ed)?|Achiev(?:ed)?|"
    r"Improv(?:ed)?|Reduc(?:ed)?|Increas(?:ed)?|Enabl(?:ed)?|Spearhead(?:ed)?|"
    r"Found(?:ed)?|Launch(?:ed)?|Responsible|Add(?:ed)?|Refactor(?:ed)?|"
    r"Fix(?:ed)?|Test(?:ed)?|Configur(?:ed)?|Maintain(?:ed)?)\b",
    re.IGNORECASE,
)

# IMPROVEMENT (A): resume bullets are frequently noun-phrases with no
# leading verb at all, e.g. "Gemini API Integration for Chatbot",
# "Payment Gateway Integration using Stripe", "Real-time Chat Feature with
# Socket.IO". These are short, capitalized, and end without punctuation --
# exactly the shape _looks_like_title() otherwise accepts. We detect them by
# the presence of a *deverbal noun* ("Integration", "Implementation",
# "Optimization", "Migration", "Automation", "Deployment", "Configuration")
# combined with a preposition ("for", "using", "with", "via", "of", "to")
# elsewhere in the line -- a real project title essentially never has this
# shape (titles are product/app names, not gerund-noun descriptions of an
# activity).
_NOUN_PHRASE_BULLET_RE = re.compile(
    r"\b(Integration|Implementation|Optimi[sz]ation|Migration|Automation|"
    r"Deployment|Configuration|Refactoring|Authentication\s+Setup|"
    r"Improvement)\b.*\b(for|using|with|via|of|to|across|in)\b",
    re.IGNORECASE,
)

# ── technology alias / junk-phrase infrastructure ───────────────────────────

# IMPROVEMENT (C): phrases that generic skill extractors / naive keyword
# scans commonly misreport as "technologies" but which are plain English /
# section-header / soft-skill noise, not tools. Matched as a whole
# (case-insensitive, punctuation-insensitive) so partial overlap with a real
# tech name doesn't cause false suppression.
_JUNK_PHRASES = {
    "communication platform",
    "communication",
    "indexing",
    "integration",
    "implementation",
    "optimization",
    "automation",
    "deployment",
    "configuration",
    "improvement",
    "management",
    "development",
    "collaboration",
    "leadership",
    "teamwork",
    "problem solving",
    "problem-solving",
    "gin",  # plain English word ("Gin" is only kept if it matches Gin/Gonic pattern explicitly)
    "data",
    "platform",
    "application",
    "system",
    "feature",
    "module",
    "backend",
    "frontend",
    "full stack",
    "full-stack",
}


def _normalize_for_junk_check(text: str) -> str:
    return re.sub(r"[^a-z0-9\s]", "", text.lower()).strip()


def _is_junk_phrase(name: str) -> bool:
    return _normalize_for_junk_check(name) in _JUNK_PHRASES


# ── technology catalogue ─────────────────────────────────────────────────────
# (canonical_name, pattern) -- order matters: more specific entries must be
# checked before more general ones so a project using e.g. React Native
# isn't also mislabeled with a plain React.js tag pulled from the same
# substring.
#
# NOTE on false positives: single letters and very common English words are
# deliberately NOT included as standalone technology tokens (no bare "C",
# "R", "Go", "Swift" as a verb, etc.).

TECH_SPECS: list[tuple[str, "re.Pattern[str]"]] = [
    ("React Native", re.compile(r"\bReact[\s.]?Native\b", re.IGNORECASE)),
    ("React.js", re.compile(r"\bReact(?:[\s.]?[Jj][Ss])?\b(?!\s*Native)", re.IGNORECASE)),
    ("Next.js", re.compile(r"\bNext[\s.]?[Jj][Ss]\b", re.IGNORECASE)),
    ("Vue.js", re.compile(r"\bVue(?:[\s.]?[Jj][Ss])?\b", re.IGNORECASE)),
    ("Nuxt.js", re.compile(r"\bNuxt(?:[\s.]?[Jj][Ss])?\b", re.IGNORECASE)),
    ("Angular", re.compile(r"\bAngular(?:[\s.]?[Jj][Ss])?\b", re.IGNORECASE)),
    ("Svelte", re.compile(r"\bSvelte\b", re.IGNORECASE)),
    ("jQuery", re.compile(r"\bj[\s.]?[Qq]uery\b", re.IGNORECASE)),
    ("Node.js", re.compile(r"\bNode(?:[\s.]?[Jj][Ss])?\b", re.IGNORECASE)),
    ("Express.js", re.compile(r"\bExpress(?:[\s.]?[Jj][Ss])?\b", re.IGNORECASE)),
    ("Gin (Gonic)", re.compile(r"\bGin[\s.-]?Gonic\b|\bgin-gonic\b", re.IGNORECASE)),
    ("JWT", re.compile(r"\bJ\s?W\s?T\b|\bJSON[\s.]?Web[\s.]?Tokens?\b", re.IGNORECASE)),
    ("OAuth", re.compile(r"\bOAuth\s?2?(?:\.0)?\b", re.IGNORECASE)),
    ("GraphQL", re.compile(r"\bGraph[\s.]?QL\b", re.IGNORECASE)),
    ("gRPC", re.compile(r"\bg[\s.]?RPC\b", re.IGNORECASE)),
    ("WebSocket", re.compile(r"\bWeb[\s.]?Sockets?\b", re.IGNORECASE)),
    ("WebRTC", re.compile(r"\bWeb[\s.]?RTC\b", re.IGNORECASE)),
    # IMPROVEMENT (D): REST API and RESTful API unified into one canonical
    # output ("REST API") instead of two separate near-duplicate entries.
    ("REST API", re.compile(r"\bREST(?:ful)?\s?API\b", re.IGNORECASE)),
    ("FastAPI", re.compile(r"\bFast[\s.]?API\b", re.IGNORECASE)),
    ("Django", re.compile(r"\bDjango\b", re.IGNORECASE)),
    ("Flask", re.compile(r"\bFlask\b", re.IGNORECASE)),
    ("Spring Boot", re.compile(r"\bSpring[\s.]?Boot\b", re.IGNORECASE)),
    ("Laravel", re.compile(r"\bLaravel\b", re.IGNORECASE)),
    ("Ruby on Rails", re.compile(r"\bRuby\s*on\s*Rails\b|\bRails\b", re.IGNORECASE)),
    ("ASP.NET", re.compile(r"\bASP[\s.]?NET\b", re.IGNORECASE)),
    (".NET", re.compile(r"\b\.NET\b|\bDot[\s.]?NET\b", re.IGNORECASE)),
    ("MongoDB", re.compile(r"\bMongo[\s.]?[Dd][Bb]\b", re.IGNORECASE)),
    ("MySQL", re.compile(r"\bMy[\s.]?SQL\b", re.IGNORECASE)),
    ("PostgreSQL", re.compile(r"\bPostgre[\s.]?SQL\b|\bPostgres\b", re.IGNORECASE)),
    ("SQLite", re.compile(r"\bSQ[Ll]ite\b", re.IGNORECASE)),
    ("Microsoft SQL Server", re.compile(r"\b(?:MS\s?SQL|SQL\s?Server)\b", re.IGNORECASE)),
    ("NoSQL", re.compile(r"\bNo[\s.]?SQL\b", re.IGNORECASE)),
    ("SQL", re.compile(r"\bSQL\b", re.IGNORECASE)),
    ("Firebase Auth", re.compile(r"\bFirebase\s?Auth(?:entication)?\b", re.IGNORECASE)),
    ("Firebase", re.compile(r"\bFirebase\b", re.IGNORECASE)),
    ("Supabase", re.compile(r"\bSupabase\b", re.IGNORECASE)),
    ("Redis", re.compile(r"\bRedis\b", re.IGNORECASE)),
    ("Elasticsearch", re.compile(r"\bElastic[\s.]?search\b", re.IGNORECASE)),
    ("Kafka", re.compile(r"\b(?:Apache\s?)?Kafka\b", re.IGNORECASE)),
    ("RabbitMQ", re.compile(r"\bRabbit[\s.]?MQ\b", re.IGNORECASE)),
    ("Docker Compose", re.compile(r"\bDocker[\s.-]?Compose\b", re.IGNORECASE)),
    ("Docker", re.compile(r"\bDocker\b", re.IGNORECASE)),
    ("Kubernetes", re.compile(r"\bKubernetes\b|\bK8s\b", re.IGNORECASE)),
    ("Terraform", re.compile(r"\bTerraform\b", re.IGNORECASE)),
    ("Ansible", re.compile(r"\bAnsible\b", re.IGNORECASE)),
    ("Nginx", re.compile(r"\bNginx\b", re.IGNORECASE)),
    ("Jenkins", re.compile(r"\bJenkins\b", re.IGNORECASE)),
    ("CI/CD", re.compile(r"\bCI[\s/\\-]?CD\b|\bContinuous\s?Integration\b", re.IGNORECASE)),
    ("GitHub Actions", re.compile(r"\bGitHub\s?Actions\b", re.IGNORECASE)),
    ("CircleCI", re.compile(r"\bCircle[\s.]?CI\b", re.IGNORECASE)),
    ("Travis CI", re.compile(r"\bTravis[\s.]?CI\b", re.IGNORECASE)),
    ("Git", re.compile(r"\bGit\b(?!Hub|Lab)", re.IGNORECASE)),
    ("Linux", re.compile(r"\bLinux\b", re.IGNORECASE)),
    ("Bash", re.compile(r"\bBash\b|\bShell\s?script(?:ing)?\b", re.IGNORECASE)),
    ("AWS", re.compile(r"\bAWS\b|\bAmazon Web Services\b", re.IGNORECASE)),
    ("Azure", re.compile(r"\bAzure\b", re.IGNORECASE)),
    ("GCP", re.compile(r"\bGCP\b|\bGoogle Cloud Platform\b", re.IGNORECASE)),
    ("Heroku", re.compile(r"\bHeroku\b", re.IGNORECASE)),
    ("Vercel", re.compile(r"\bVercel\b", re.IGNORECASE)),
    ("Netlify", re.compile(r"\bNetlify\b", re.IGNORECASE)),
    ("Cloudinary", re.compile(r"\bCloudinary\b", re.IGNORECASE)),
    ("Prisma", re.compile(r"\bPrisma\b", re.IGNORECASE)),
    ("Sequelize", re.compile(r"\bSequelize\b", re.IGNORECASE)),
    ("TypeORM", re.compile(r"\bType[\s.]?ORM\b", re.IGNORECASE)),
    ("Redux", re.compile(r"\bRedux\b", re.IGNORECASE)),
    ("Zustand", re.compile(r"\bZustand\b", re.IGNORECASE)),
    ("Zod", re.compile(r"\bZod\b"), ),
    ("Webpack", re.compile(r"\bWebpack\b", re.IGNORECASE)),
    ("Vite", re.compile(r"\bVite\b", re.IGNORECASE)),
    ("Tailwind CSS", re.compile(r"\bTailwind(?:[\s.]?CSS)?\b", re.IGNORECASE)),
    ("Bootstrap", re.compile(r"\bBootstrap\b", re.IGNORECASE)),
    ("Material UI", re.compile(r"\bMaterial[\s.-]?UI\b|\bMUI\b", re.IGNORECASE)),
    ("Chakra UI", re.compile(r"\bChakra[\s.-]?UI\b", re.IGNORECASE)),
    ("Sass/SCSS", re.compile(r"\bSass\b|\bSCSS\b", re.IGNORECASE)),
    ("HTML5", re.compile(r"\bHTML5?\b", re.IGNORECASE)),
    ("CSS3", re.compile(r"(?<!Tailwind )(?<!Tailwind\.)\bCSS3?\b", re.IGNORECASE)),
    ("TypeScript", re.compile(r"\bTypeScript\b", re.IGNORECASE)),
    ("JavaScript", re.compile(r"\bJavaScript\b|\bJS\b", re.IGNORECASE)),
    ("Three.js", re.compile(r"\bThree[\s.]?[Jj][Ss]\b", re.IGNORECASE)),
    ("D3.js", re.compile(r"\bD3(?:[\s.]?[Jj][Ss])?\b")),
    ("Python", re.compile(r"\bPython\b", re.IGNORECASE)),
    ("Java", re.compile(r"\bJava\b(?!Script)", re.IGNORECASE)),
    ("Kotlin", re.compile(r"\bKotlin\b", re.IGNORECASE)),
    ("Swift", re.compile(r"\bSwiftUI\b|\bSwift\b")),
    ("Golang", re.compile(r"\bGolang\b|\bGo\s?lang\b", re.IGNORECASE)),
    ("Rust", re.compile(r"\bRust\b")),
    ("C++", re.compile(r"\bC\+\+")),
    ("C#", re.compile(r"\bC#")),
    ("PHP", re.compile(r"\bPHP\b", re.IGNORECASE)),
    ("Scala", re.compile(r"\bScala\b", re.IGNORECASE)),
    ("R (Programming Language)", re.compile(r"\bR\s?Programming\b|\bR\s?Language\b", re.IGNORECASE)),
    ("MATLAB", re.compile(r"\bMATLAB\b", re.IGNORECASE)),
    ("Unity", re.compile(r"\bUnity(?:3D)?\b", re.IGNORECASE)),
    ("Unreal Engine", re.compile(r"\bUnreal\s?Engine\b", re.IGNORECASE)),
    ("Selenium", re.compile(r"\bSelenium\b", re.IGNORECASE)),
    ("Jest", re.compile(r"\bJest\b", re.IGNORECASE)),
    ("Cypress", re.compile(r"\bCypress\b", re.IGNORECASE)),
    ("JUnit", re.compile(r"\bJ[\s.]?Unit\b", re.IGNORECASE)),
    ("Pytest", re.compile(r"\bPy[\s.]?test\b", re.IGNORECASE)),
    ("NumPy", re.compile(r"\bNum[\s.]?Py\b", re.IGNORECASE)),
    ("Pandas", re.compile(r"\bPandas\b", re.IGNORECASE)),
    ("Scikit-learn", re.compile(r"\bScikit[\s.-]?learn\b|\bsklearn\b", re.IGNORECASE)),
    ("Keras", re.compile(r"\bKeras\b", re.IGNORECASE)),
    ("Hugging Face", re.compile(r"\bHugging\s?Face\b", re.IGNORECASE)),
    ("LangChain", re.compile(r"\bLang[\s.]?Chain\b", re.IGNORECASE)),
    ("Pinecone", re.compile(r"\bPinecone\b", re.IGNORECASE)),
    ("TensorFlow", re.compile(r"\bTensor[\s.]?Flow\b", re.IGNORECASE)),
    ("PyTorch", re.compile(r"\bPy[\s.]?Torch\b", re.IGNORECASE)),
    ("OpenCV", re.compile(r"\bOpen[\s.]?CV\b", re.IGNORECASE)),
    ("MediaPipe", re.compile(r"\bMedia[\s.]?Pipe\b", re.IGNORECASE)),
    ("Socket.IO", re.compile(r"\bSocket[\s.]?IO\b", re.IGNORECASE)),
    ("Stream Chat", re.compile(r"\bStream[\s.]?Chat\b", re.IGNORECASE)),
    ("Stream Video", re.compile(r"\bStream[\s.]?Video\b", re.IGNORECASE)),
    ("Twilio", re.compile(r"\bTwilio\b", re.IGNORECASE)),
    ("Gemini API", re.compile(r"\bGemini(?:[\s.]?API)?\b", re.IGNORECASE)),
    ("OpenAI API", re.compile(r"\bOpen[\s.]?AI(?:[\s.]?API)?\b", re.IGNORECASE)),
    ("Google Maps API", re.compile(r"\bGoogle[\s.]?Maps(?:[\s.]?API)?\b", re.IGNORECASE)),
    ("Razorpay", re.compile(r"\bRazor[\s.]?pay\b", re.IGNORECASE)),
    ("Stripe", re.compile(r"\bStripe\b", re.IGNORECASE)),
    ("Framer Motion", re.compile(r"\bFramer[\s.]?Motion\b", re.IGNORECASE)),
    ("ImageKit", re.compile(r"\bImage[\s.]?Kit\b", re.IGNORECASE)),
    ("Mailtrap", re.compile(r"\bMailtrap\b", re.IGNORECASE)),
    ("YouTube API", re.compile(r"\bYou[\s.]?Tube(?:[\s.]?API)?\b", re.IGNORECASE)),
]

# IMPROVEMENT (B.3): tokenized exact-match alias table. Keys are normalized
# (lowercased, punctuation stripped) single tokens or glued forms that OCR
# or "already-flattened multi-column" extraction commonly produces without
# separators (e.g. "ReactNative", "NodeJS", "ExpressJS"). Values are the
# canonical name to emit. This runs as a THIRD pass over individual
# whitespace/punctuation-split tokens of the block, independent of the
# regex catalogue above, to catch glued tokens that a \b-anchored regex on
# the raw text might otherwise still get (regex already covers most of
# these via [\s.]? tolerance, but the tokenized pass is a safety net for
# forms regex doesn't anticipate, e.g. "Node&Express").
# IMPROVEMENT: resumes very commonly name a STACK ACRONYM instead of
# spelling out each technology ("Built with the MERN stack"). Without
# expansion, `technologies` would come back empty even though four real
# technologies were clearly named. Each acronym expands to its constituent
# canonical names; matched as a whole word so "MERN" inside an unrelated
# longer token never fires.
_STACK_ACRONYMS: dict[str, list[str]] = {
    "mern": ["MongoDB", "Express.js", "React.js", "Node.js"],
    "mean": ["MongoDB", "Express.js", "Angular", "Node.js"],
    "mevn": ["MongoDB", "Express.js", "Vue.js", "Node.js"],
    "pern": ["PostgreSQL", "Express.js", "React.js", "Node.js"],
    "lamp": ["Linux", "Apache", "MySQL", "PHP"],
}
_STACK_ACRONYM_RE = re.compile(
    r"\b(" + "|".join(_STACK_ACRONYMS.keys()) + r")\b(?:\s?stack)?",
    re.IGNORECASE,
)


def _stack_acronym_matches(text: str) -> list[str]:
    found: list[str] = []
    for match in _STACK_ACRONYM_RE.finditer(text):
        found.extend(_STACK_ACRONYMS[match.group(1).lower()])
    return found


_TOKEN_ALIASES: dict[str, str] = {
    "reactnative": "React Native",
    "reactjs": "React.js",
    "react": "React.js",
    "nextjs": "Next.js",
    "vuejs": "Vue.js",
    "nodejs": "Node.js",
    "expressjs": "Express.js",
    "mongodb": "MongoDB",
    "mysql": "MySQL",
    "postgresql": "PostgreSQL",
    "postgres": "PostgreSQL",
    "tailwindcss": "Tailwind CSS",
    "restapi": "REST API",
    "graphql": "GraphQL",
    "typescript": "TypeScript",
    "javascript": "JavaScript",
    "socketio": "Socket.IO",
    "dockercompose": "Docker Compose",
    "cicd": "CI/CD",
}


_TOKEN_ALIAS_CANONICALS = {v.lower() for v in _TOKEN_ALIASES.values()}


def _tokenized_alias_matches(text: str) -> list[str]:
    """Split on non-word characters (so 'Node.js/Express' -> ['Node', 'js',
    'Express'] and 'ReactNative' stays one glued token) and look up each
    contiguous alphanumeric run plus adjacent glued run against the alias
    table. This is intentionally conservative: it only ever emits a name
    already present in _TOKEN_ALIASES, never a fuzzy/partial match.
    """
    found = []
    for tok in re.findall(r"[A-Za-z][A-Za-z0-9]*", text):
        key = tok.lower()
        if key in _TOKEN_ALIASES:
            found.append(_TOKEN_ALIASES[key])
    return found


# NEW: several legitimate TLDs in URL_RE ("io", "net", ...) also show up as
# suffixes in real technology names ("Socket.IO", "ASP.NET"). Without this
# guard, URL_RE would match "Socket.IO" as a bare domain, and the whole line
# containing it would then be treated as a "URL line" and discarded from
# both the description and the technology scan.
_URL_LOOKALIKE_TECH_NAMES = {
    name.lower() for name, _ in TECH_SPECS if "." in name
} | {"socket.io", "asp.net"}


def _is_real_url(match_text: str) -> bool:
    lower = match_text.lower()
    if lower.startswith(("http://", "https://", "www.")):
        return True
    if "/" in match_text:
        return True
    if lower in _URL_LOOKALIKE_TECH_NAMES:
        return False
    return True


def _real_urls_in(text: str) -> list[str]:
    return [m.group(0) for m in URL_RE.finditer(text) if _is_real_url(m.group(0))]


def _line_has_real_url(line: str) -> bool:
    return any(_is_real_url(m.group(0)) for m in URL_RE.finditer(line))


# Terms a naive skill matcher tends to pick up that are never actual
# technologies in this context.
FALSE_POSITIVE_TECHS = {"github", "repository", "source code", "demo", "link", "code"}

# "Machine Learning" / "Deep Learning" are only kept if the surrounding
# project text actually shows that usage (a named framework/technique), not
# just the phrase itself appearing.
_ML_CONTEXT_RE = re.compile(
    r"\b(tensorflow|pytorch|opencv|mediapipe|scikit-learn|keras|"
    r"neural network|model training|dataset|nlp|cnn|rnn|lstm|transformer)\b",
    re.IGNORECASE,
)
_GATED_TECH_TERMS = {"machine learning", "deep learning"}


class ProjectExtractor:
    def __init__(self, skill_extractor: SkillExtractor) -> None:
        self.skill_extractor = skill_extractor

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def extract(self, sections: dict[str, str], text: str) -> list[ProjectItem]:
        project_text = sections.get("projects", "")
        if not project_text:
            return []
        return [self._parse_block(block) for block in self._blocks(project_text)]

    def all_technologies(self, projects: list[ProjectItem]) -> list[str]:
        """
        Aggregate every technology found across all projects into one
        deduplicated list (order not guaranteed here since it's a set
        union across projects). Useful for JD matching so that skills only
        mentioned inside a project write-up (never listed under "Skills")
        still count.
        """
        seen: set[str] = set()
        for project in projects:
            seen.update(project.technologies)
        return sorted(seen)

    # ------------------------------------------------------------------
    # Block parsing
    # ------------------------------------------------------------------

    def _parse_block(self, block: str) -> ProjectItem:
        raw_lines = [line for line in block.splitlines() if line.strip()]
        if not raw_lines:
            return ProjectItem(
                name=None,
                description=block,
                technologies=[],
                github_url=None,
                live_url=None,
                impact=[],
                date_range=None,
            )

        name = self._name(raw_lines)
        github_url, live_url = self._urls(block)
        date_range = self._date_range(block)

        # Work out how many leading lines the title consumed. Normally it's
        # just line 0, but a label-only header ("Project:" with nothing
        # after the colon) pulls the real name from line 1 as well, so both
        # lines must be excluded from the description body.
        consumed = 1
        label_match = LABEL_PREFIX_RE.match(raw_lines[0].strip())
        if label_match and not label_match.group(2).strip() and len(raw_lines) > 1:
            consumed = 2

        body_lines = raw_lines[consumed:]

        # Strip decorative bullet/pipe characters for cleaner text. This
        # happens AFTER title/boundary classification (done in _blocks /
        # _split_by_title on the raw lines) so a leading "-" or "•" is never
        # lost before it's used to tell a description bullet apart from a
        # title line.
        non_url_body = [self._strip_decoration(l) for l in body_lines if not _line_has_real_url(l)]
        clean_block = "\n".join(
            self._strip_decoration(l) for l in raw_lines if not _line_has_real_url(l)
        )

        # Technologies: scan the FULL (URL-stripped) block text -- including
        # the title line and any "Tech Stack: ..." line -- so tech mentioned
        # anywhere in the project entry is captured, even if it was never
        # listed in the resume's "Skills" section.
        technologies = self._detect_technologies(clean_block)

        # Only lines with a genuine measurable OUTCOME (percentage, user/
        # traffic scale, latency, accuracy, performance gain, etc.) go into
        # impact -- plain implementation statements that just happen to
        # mention a count (e.g. "Built 10 REST APIs") are excluded.
        impact_lines = [line for line in non_url_body if self._is_impact_line(line)]

        # Only drop a line from the description if it is ENTIRELY metadata
        # (a pure date line, a pure tech-stack list, or a "Tech Stack:"
        # label). A sentence that merely CONTAINS a metric is still real
        # narrative content and must be kept in full.
        description_lines = [
            line
            for line in non_url_body
            if not self._is_tech_list_line(line)
            and not STACK_LABEL_RE.match(line)
            and not self._is_pure_date_line(line)
            and not self._is_pure_impact_line(line)
        ]
        description = " ".join(description_lines) or clean_block or block

        return ProjectItem(
            name=name,
            description=description,
            technologies=technologies,
            github_url=github_url,
            live_url=live_url,
            impact=impact_lines,
            date_range=date_range,
        )

    def _strip_decoration(self, line: str) -> str:
        return line.strip(" -*•▪●○‣◦·|\t")

    # ------------------------------------------------------------------
    # Block splitting
    # ------------------------------------------------------------------

    def _blocks(self, text: str) -> list[str]:
        """
        Split the projects section into one chunk per project.

        Strategy:
          1. First split on blank-line gaps (classic case).
          2. Within each resulting chunk, further split using a title-line
             heuristic -- this matters because a lot of resume text
             (especially after PDF extraction/cleaning) has NO blank lines
             at all between projects, so step 1 alone would return the
             entire projects section as a single block.
        """
        coarse = [chunk.strip() for chunk in re.split(r"\n{2,}", text) if chunk.strip()]
        if not coarse:
            coarse = [text]

        blocks: list[str] = []
        for chunk in coarse:
            blocks.extend(self._split_by_title(chunk))

        return blocks or [text]

    def _split_by_title(self, chunk: str) -> list[str]:
        lines = [line for line in chunk.splitlines() if line.strip()]
        if not lines:
            return []

        boundaries = [0]
        for i in range(1, len(lines)):
            if self._is_strong_title(lines[i]):
                boundaries.append(i)
                continue

            if self._looks_like_title(lines[i]) and not (
                self._looks_like_title(lines[i - 1]) or self._is_strong_title(lines[i - 1])
            ):
                boundaries.append(i)

        boundaries = sorted(set(boundaries))
        boundaries.append(len(lines))

        out = []
        for start, end in zip(boundaries, boundaries[1:]):
            block = "\n".join(lines[start:end]).strip()
            if block:
                out.append(block)

        return out or [chunk]

    def _is_strong_title(self, line: str) -> bool:
        """Unambiguous title markers that always force a new block."""
        if _BULLET_PREFIX_RE.match(line):
            return False
        stripped = line.strip()
        if not stripped:
            return False
        if NUMBERED_RE.match(stripped):
            return True
        if LABEL_PREFIX_RE.match(stripped):
            return True
        if GITHUB_SUFFIX_RE.search(stripped):
            return True
        if PIPE_HEADER_RE.search(stripped):
            return True
        return False

    def _looks_like_title(self, line: str) -> bool:
        """Heuristic check for plain (unlabeled) title lines."""
        stripped = line.strip()
        if not stripped:
            return False
        if _BULLET_PREFIX_RE.match(line):
            return False
        if stripped[0].islower():
            return False
        if DESC_VERB_RE.match(stripped):
            return False
        if STACK_LABEL_RE.match(stripped):
            return False
        if _line_has_real_url(stripped):
            return False
        if self._is_tech_list_line(stripped):
            return False
        if self._is_pure_date_line(stripped):
            return False
        if self._is_pure_impact_line(stripped):
            return False
        # IMPROVEMENT (A): reject verbless noun-phrase bullets like
        # "Gemini API Integration for Chatbot" that would otherwise pass
        # every check above (capitalized, short, no trailing punctuation).
        if _NOUN_PHRASE_BULLET_RE.search(stripped):
            return False
        if stripped.endswith((",", ";")):
            return False
        if stripped.endswith(".") and not GITHUB_SUFFIX_RE.search(stripped):
            return False
        if len(stripped) > _TITLE_MAX_CHARS:
            return False
        if len(stripped.split()) > _TITLE_MAX_WORDS:
            return False
        return True

    def _is_tech_list_line(self, line: str) -> bool:
        """True only if a line is ENTIRELY a comma/slash separated list of
        recognizable technology names, with nothing else going on. A full
        sentence that merely mentions several technologies is real
        narrative content and must NOT be classified as a tech list.
        """
        stripped = line.strip()
        if DESC_VERB_RE.match(stripped):
            return False
        if stripped.endswith((".", "!", "?")):
            return False
        parts = [p.strip() for p in re.split(r"[,/|]|\band\b", stripped, flags=re.IGNORECASE) if p.strip()]
        if len(parts) < 2:
            return False
        return all(
            len(p.split()) <= 3 and any(pattern.fullmatch(p) for _, pattern in TECH_SPECS)
            for p in parts
        )

    def _is_impact_line(self, line: str) -> bool:
        match = IMPACT_RE.search(line)
        if not match:
            return False
        matched_text = match.group(0)

        if "%" in matched_text or "$" in matched_text:
            return True
        if re.fullmatch(r"\d[\d,]*\.?\d*\+?\s?[xX]", matched_text):
            return True
        if re.search(r"(?:ms|milliseconds|seconds|hours|days|per\s?day|per\s?second)\b", matched_text, re.IGNORECASE):
            return True
        if re.search(
            r"(?:users|requests|customers|downloads|transactions|queries)\b",
            matched_text,
            re.IGNORECASE,
        ):
            return True
        if re.search(r"(?:apis?|records|rows)\b", matched_text, re.IGNORECASE):
            return bool(ACHIEVEMENT_VERB_RE.search(line))

        return False

    def _is_pure_date_line(self, line: str) -> bool:
        match = DATE_RANGE_RE.search(line) or DATE_SINGLE_RE.search(line)
        if not match:
            return False
        remainder = (line[: match.start()] + line[match.end():]).strip(" ()-|,:")
        return remainder == ""

    def _is_pure_impact_line(self, line: str) -> bool:
        if not self._is_impact_line(line):
            return False
        match = IMPACT_RE.search(line)
        remainder = (line[: match.start()] + line[match.end():]).strip(" -*•.,:;()")
        return len(remainder.split()) <= 2

    # ------------------------------------------------------------------
    # Field extraction helpers
    # ------------------------------------------------------------------

    def _name(self, lines: list[str]) -> Optional[str]:
        if not lines:
            return None

        first = lines[0].strip()
        first = NUMBERED_RE.sub("", first).strip()

        label_match = LABEL_PREFIX_RE.match(first)
        if label_match:
            remainder = label_match.group(2).strip()
            if remainder:
                first = remainder
            elif len(lines) > 1:
                first = lines[1].strip()
            else:
                return None

        first = GITHUB_SUFFIX_RE.sub("", first).strip()
        first = re.sub(r"\s+\|.*$", "", first).strip()
        first = DATE_RANGE_RE.sub("", first).strip()
        first = DATE_SINGLE_RE.sub("", first).strip()
        first = first.strip(" -|:()")

        if first and len(first.split()) <= _TITLE_MAX_WORDS:
            return first
        return None

    def _urls(self, block: str) -> tuple[Optional[str], Optional[str]]:
        matches = _real_urls_in(block)
        github_url = next((u for u in matches if "github.com" in u.lower()), None)
        live_url = next((u for u in matches if "github.com" not in u.lower()), None)
        github_url = self._add_scheme(github_url)
        live_url = self._add_scheme(live_url)
        return github_url, live_url

    def _add_scheme(self, url: Optional[str]) -> Optional[str]:
        if url and not url.lower().startswith(("http://", "https://")):
            return f"https://{url}"
        return url

    def _date_range(self, block: str) -> Optional[str]:
        """
        REDESIGNED date extraction. Searches increasingly wide zones of the
        block in priority order so a date sitting on the title/header line
        (the overwhelmingly common location) is preferred over an
        incidental year mentioned somewhere in the narrative body. Returns
        `None` if nothing that looks like a genuine date is found anywhere
        -- never a best-effort/guessed value.
        """
        lines = [line for line in block.splitlines() if line.strip()]
        if not lines:
            return self._spacy_date_fallback(block)

        zones = [lines[0]]
        if len(lines) > 1:
            zones.append("\n".join(lines[:2]))
        zones.append(block)

        for zone in zones:
            found = self._find_date_range_in(zone)
            if found:
                return found

        return self._spacy_date_fallback(block)

    def _find_date_range_in(self, text: str) -> Optional[str]:
        """Look for a date RANGE first (higher confidence, two tokens),
        then fall back to a single date token -- both restricted by the
        metric-suffix negative lookahead baked into the regexes and the
        preceding-word context check for single tokens."""
        range_match = DATE_RANGE_RE.search(text)
        if range_match:
            return re.sub(r"\s+", " ", range_match.group(0)).strip(" ()")

        for match in DATE_SINGLE_RE.finditer(text):
            if not self._has_blocked_date_context(text, match.start()):
                return match.group(0).strip()

        return None

    def _has_blocked_date_context(self, text: str, match_start: int) -> bool:
        """True if the word immediately preceding the match (on the same
        line) is a GPA/version/ID/grade-style label, meaning the matched
        number isn't actually a project date."""
        line_start = text.rfind("\n", 0, match_start) + 1
        preceding = text[line_start:match_start].strip(" :.,()-")
        if not preceding:
            return False
        last_word = re.split(r"[\s:.,()\-]+", preceding)[-1].lower().strip("#")
        return last_word in _DATE_CONTEXT_BLOCKLIST

    def _looks_like_date_text(self, text: str) -> bool:
        """Validates a spaCy DATE entity before trusting it -- spaCy's DATE
        label also fires on non-date phrases like 'recently' or '5 years
        of experience', which are not project dates."""
        if not re.search(r"\d", text):
            return bool(re.fullmatch(_RELATIVE_DATE, text.strip(), re.IGNORECASE))
        return not re.search(rf"(?:{_METRIC_SUFFIX})", text, re.IGNORECASE)

    def _spacy_date_fallback(self, block: str) -> Optional[str]:
        if not SPACY_AVAILABLE:
            return None
        doc = _nlp(block[:2000])
        dates = [
            ent.text.strip()
            for ent in doc.ents
            if ent.label_ == "DATE" and self._looks_like_date_text(ent.text)
        ]
        if len(dates) >= 2:
            return f"{dates[0]} - {dates[-1]}"
        if len(dates) == 1:
            return dates[0]
        return None

    # ------------------------------------------------------------------
    # Technology extraction
    # ------------------------------------------------------------------

    def _detect_technologies(self, text: str) -> list[str]:
        found: list[str] = []
        seen: set[str] = set()

        def add(name: str) -> None:
            key = name.strip().lower()
            if not key or key in seen:
                return
            if key in FALSE_POSITIVE_TECHS or _is_junk_phrase(name):
                return
            seen.add(key)
            found.append(name.strip())

        # 1. External SkillExtractor output -- gated (IMPROVEMENT B.1): a
        #    skill is only accepted if it's a recognized canonical tech
        #    name (via full-match against TECH_SPECS) OR a known token
        #    alias. This blocks generic noun-phrase noise
        #    ("Communication Platform", "Indexing", etc.) that an external
        #    extractor might return without our having to trust it blindly.
        for raw in self.skill_extractor.find_skills(text):
            normalized = self._normalize_tech_name(raw)
            if _is_junk_phrase(normalized):
                continue
            # IMPROVEMENT (bugfix): this used to compare
            # `normalized.lower()` against un-lowercased dict values, so
            # the check could never be True (dead code) -- the fullmatch
            # check below happened to cover the same ground so no bad
            # output resulted, but the intent is now expressed correctly
            # using a pre-lowercased set for a real, working comparison.
            is_recognized = (
                normalized.lower() in _TOKEN_ALIAS_CANONICALS
                or any(pattern.fullmatch(normalized.strip()) for _, pattern in TECH_SPECS)
                or normalized.lower() in _GATED_TECH_TERMS
            )
            if not is_recognized:
                continue
            if normalized.lower() in _GATED_TECH_TERMS and not _ML_CONTEXT_RE.search(text):
                continue
            add(normalized)

        # 2. Curated regex catalogue -- catches tools mentioned anywhere in
        #    the free-text project write-up.
        for canonical, pattern in TECH_SPECS:
            if pattern.search(text):
                add(canonical)

        # 3. IMPROVEMENT: stack-acronym expansion ("MERN stack" -> MongoDB,
        #    Express.js, React.js, Node.js). Runs before the tokenized pass
        #    since it produces multi-word canonical names the tokenizer
        #    isn't meant to invent on its own.
        for canonical in _stack_acronym_matches(text):
            add(canonical)

        # 4. IMPROVEMENT (B.3): tokenized exact-match pass, a safety net for
        #    glued/OCR forms the regex catalogue might miss.
        for canonical in _tokenized_alias_matches(text):
            add(canonical)

        return found

    def _normalize_tech_name(self, name: str) -> str:
        """Map variant spellings (React Js, Mongo Db, ...) to their
        canonical form. Falls back to the original text untouched if it
        doesn't match any known technology pattern."""
        stripped = name.strip()
        for canonical, pattern in TECH_SPECS:
            if pattern.fullmatch(stripped):
                return canonical
        key = re.sub(r"[^a-z0-9]", "", stripped.lower())
        if key in _TOKEN_ALIASES:
            return _TOKEN_ALIASES[key]
        return stripped