# import re

# from models.schemas import ContactInfo


# class ContactExtractor:
#     def extract(self, text: str, links: list[str]) -> ContactInfo:
#         email = self._first(re.findall(r"[\w.+-]+@[\w-]+\.[\w.-]+", text))
#         phone = self._first(
#             re.findall(r"(?:\+?\d{1,3}[-.\s]?)?(?:\(?\d{3,5}\)?[-.\s]?)?\d{3,5}[-.\s]?\d{4}", text)
#         )
#         name = self._extract_name(text)
#         linkedin = self._find_link(links, "linkedin.com")
#         github = self._find_link(links, "github.com")
#         portfolio = self._portfolio(links, linkedin, github)

#         return ContactInfo(
#             name=name,
#             email=email,
#             phone=phone,
#             linkedin=linkedin,
#             github=github,
#             portfolio=portfolio,
#         )

#     def _extract_name(self, text: str) -> str | None:
#         for line in text.splitlines()[:8]:
#             clean = line.strip()
#             if not clean or "@" in clean or re.search(r"\d|http|linkedin|github", clean, re.I):
#                 continue
#             words = clean.split()
#             if 1 < len(words) <= 4 and all(word[:1].isupper() for word in words if word):
#                 return clean
#         return None

#     def _first(self, values: list[str]) -> str | None:
#         return values[0].strip() if values else None

#     def _find_link(self, links: list[str], domain: str) -> str | None:
#         for link in links:
#             if domain in link.lower():
#                 return link
#         return None

#     def _portfolio(self, links: list[str], linkedin: str | None, github: str | None) -> str | None:
#         excluded = {linkedin, github, None}
#         for link in links:
#             if link not in excluded:
#                 return link
#         return None 
import re

from models.schemas import ContactInfo


class ContactExtractor:
    _PHONE_RE = re.compile(
        r"""
        (?<!\d)
        (?:\+\d{1,3}[\s\-.])?
        (?:\(?\d{2,5}\)?[\s\-.])?
        \d{3,5}[\s\-.]?\d{4,5}
        (?!\d)
        """,
        re.VERBOSE,
    )

    _SOCIAL_DOMAINS = {"linkedin.com", "github.com", "twitter.com", "x.com", "facebook.com"}

    def extract(self, text: str, links: list[str]) -> ContactInfo:
        email = self._first(re.findall(r"[\w.+-]+@[\w-]+\.[\w.-]+", text))
        phone_candidates = [
            m for m in self._PHONE_RE.findall(text)
            if not self._looks_like_year_range(m)
        ]
        phone = self._first(phone_candidates)
        name = self._extract_name(text)
        linkedin = self._find_link(links, "linkedin.com")
        github = self._find_link(links, "github.com")
        portfolio = self._portfolio(links, linkedin, github)

        return ContactInfo(
            name=name,
            email=email,
            phone=phone,
            linkedin=linkedin,
            github=github,
            portfolio=portfolio,
        )

    def _looks_like_year_range(self, candidate: str) -> bool:
        """
        Reject phone-regex matches that are actually education/experience
        date ranges, e.g. "2016-2020" or "2016 - 2020". Without this, a
        resume with no real phone number can get a fake one extracted from
        a degree or job date range.
        """
        parts = [p for p in re.split(r"[\s\-.]", candidate.strip()) if p]
        if len(parts) != 2 or not all(re.fullmatch(r"\d{4}", p) for p in parts):
            return False
        year1, year2 = int(parts[0]), int(parts[1])
        return 1950 <= year1 <= 2099 and 1950 <= year2 <= 2099 and year2 >= year1

    def _extract_name(self, text: str) -> str | None:
        heuristic = self._heuristic_name(text)
        if heuristic:
            return heuristic
        return self._spacy_name(text)

    def _heuristic_name(self, text: str) -> str | None:
        _SKIP_TOKENS = re.compile(
            r"\d|http|linkedin|github|twitter|@|resume|curriculum|vitae|cv\b|profile",
            re.I,
        )
        for line in text.splitlines()[:8]:
            clean = line.strip()
            if not clean or _SKIP_TOKENS.search(clean):
                continue
            words = clean.split()
            if 2 <= len(words) <= 4 and all(w[:1].isupper() for w in words if w):
                return clean
        return None

    def _spacy_name(self, text: str) -> str | None:
        try:
            import spacy

            nlp = spacy.load("en_core_web_sm")
        except (ImportError, OSError):
            return None

        snippet = "\n".join(text.splitlines()[:15])
        doc = nlp(snippet)
        for ent in doc.ents:
            if ent.label_ == "PERSON":
                return ent.text.strip()
        return None

    def _first(self, values: list[str]) -> str | None:
        return values[0].strip() if values else None

    def _find_link(self, links: list[str], domain: str) -> str | None:
        for link in links:
            if domain in link.lower():
                return link
        return None

    def _portfolio(self, links: list[str], linkedin: str | None, github: str | None) -> str | None:
        excluded = {linkedin, github, None}
        for link in links:
            if link in excluded:
                continue
            link_lower = link.lower()
            if any(domain in link_lower for domain in self._SOCIAL_DOMAINS):
                continue
            return link
        return None