"""OpenAlex — the primary source for both papers and people.

Live probing settled the source hierarchy. OpenAlex returns, in one call per
work: ROR-linked institutions with ISO country codes, an affiliation *year
series* per author, scored keywords, topics, and the full reference list. IEEE's
search endpoint returns none of that, and Semantic Scholar's author endpoints
refuse unauthenticated traffic outright.

OpenAlex is CC0, so unlike IEEE its records may be cached locally without
restriction — another reason the accumulating store is built around it.

Abstracts arrive as an inverted index and are reconstructed on the way in.
"""

from __future__ import annotations

from typing import Any

from academia.core import environment
from academia.core.http import build_url, get_json
from academia.core.models import Author, Paper, Person, position_label
from academia.core.paths import contact_email
from academia.core.text import as_text, invert_abstract, normalize_orcid, optional_int
from academia.sources.base import AuthorSource, PaperSource, SearchPage, id_tail

WORKS_URL = "https://api.openalex.org/works"
AUTHORS_URL = "https://api.openalex.org/authors"
SOURCES_URL = "https://api.openalex.org/sources"
SOURCE = "openalex"

#: Keywords come with a relevance score; below this they are noise.
KEYWORD_SCORE_FLOOR = 0.3


def recent_works_for_author(
    openalex_id: str,
    *,
    year_from: int,
    limit: int = 10,
    timeout: int = 30,
) -> list[Paper]:
    """Fetch one resolved author's recent works for contact verification."""
    data = get_json(
        build_url(
            WORKS_URL,
            _identified(
                {
                    "filter": f"author.id:{id_tail(openalex_id, '/')},from_publication_date:{year_from}-01-01",
                    "sort": "publication_date:desc",
                    "per-page": limit,
                }
            ),
        ),
        SOURCE,
        timeout=timeout,
    )
    return [to_paper(record) for record in data.get("results") or [] if isinstance(record, dict)]


def recent_corresponding_works(
    openalex_ids: list[str],
    *,
    year_from: int | None = None,
    limit_per_author: int = 10,
    max_pages: int = 10,
    timeout: int = 30,
) -> list[Paper]:
    """Fetch corresponding-author works for many resolved people in batches."""
    ids = list(dict.fromkeys(id_tail(value, "/") for value in openalex_ids if id_tail(value, "/")))
    if not ids:
        return []
    wanted = set(ids)
    counts = dict.fromkeys(ids, 0)
    papers: list[Paper] = []
    cursor = "*"
    filters = [f"corresponding_author_ids:{'|'.join(ids)}"]
    if year_from is not None:
        filters.append(f"from_publication_date:{year_from}-01-01")
    for _ in range(max_pages):
        data = get_json(
            build_url(
                WORKS_URL,
                _identified(
                    {
                        "filter": ",".join(filters),
                        "sort": "publication_date:desc",
                        "per-page": 200,
                        "cursor": cursor,
                    }
                ),
            ),
            SOURCE,
            timeout=timeout,
        )
        for record in data.get("results") or []:
            if not isinstance(record, dict):
                continue
            authors = wanted & {
                id_tail(value, "/") for value in record.get("corresponding_author_ids") or []
            }
            eligible = [author for author in authors if counts[author] < limit_per_author]
            if not eligible:
                continue
            papers.append(to_paper(record))
            for author in eligible:
                counts[author] += 1
        cursor = as_text((data.get("meta") or {}).get("next_cursor"))
        if not cursor or all(count >= limit_per_author for count in counts.values()):
            break
    return papers


def journal_name(issn: str, *, timeout: int = 30) -> str:
    """The journal an ISSN names, or empty when OpenAlex does not know it.

    ORCID's review records name a venue only by ISSN; this is what turns
    ``issn:0885-8969`` into a title an editor recognises.
    """
    from academia.core.errors import SourceError

    clean = as_text(issn).strip()
    if not clean:
        return ""
    url = build_url(f"{SOURCES_URL}/issn:{clean}", _identified({"select": "display_name"}))
    try:
        return as_text(get_json(url, SOURCE, timeout=timeout).get("display_name"))
    except SourceError as error:
        if error.details.get("status") == 404:
            return ""
        raise


KEY_ENV = "OPENALEX_API_KEY"


def api_key() -> str:
    return environment.text(KEY_ENV)


def _identified(params: dict[str, Any]) -> dict[str, Any]:
    """Attach the credentials OpenAlex keys its rate limit on.

    Two independent mechanisms, and both are worth sending: ``mailto`` puts the
    request in the polite pool, while ``api_key`` raises the daily budget from
    1000 credits (about 100 requests, at 10 credits each) to 10000. The
    anonymous budget does not survive one multi-query review, and a spent budget
    answers 429 — which, if it reaches the caller unlabelled, is
    indistinguishable from "no such work exists".

    Read at call time rather than import time so a test can set the variable
    after the module is loaded.
    """
    contact = contact_email()
    if contact:
        params["mailto"] = contact
    key = api_key()
    if key:
        params["api_key"] = key
    return params


def _authors_from(record: dict[str, Any]) -> list[Author]:
    """Author slots in list order.

    OpenAlex only labels ``first``/``middle``/``last`` and its
    ``corresponding_author_ids`` field was empty across every sampled work, so the
    list index is the authoritative signal and the label is a hint.
    """
    authorships = record.get("authorships") or []
    total = len(authorships)
    corresponding = {id_tail(i, "/") for i in record.get("corresponding_author_ids") or []}

    authors: list[Author] = []
    for idx, entry in enumerate(authorships):
        if not isinstance(entry, dict):
            continue
        person = entry.get("author") or {}
        openalex_id = id_tail(person.get("id"), "/")
        institutions = entry.get("institutions") or []
        first_institution = institutions[0] if institutions else {}
        authors.append(
            Author(
                name=as_text(person.get("display_name")),
                idx=idx,
                position=position_label(idx, total),
                is_corresponding=bool(entry.get("is_corresponding"))
                or openalex_id in corresponding,
                orcid=normalize_orcid(person.get("orcid")),
                openalex_id=openalex_id,
                raw_affiliation=as_text(first_institution.get("display_name")),
                country_code=as_text(first_institution.get("country_code")).upper(),
            )
        )
    return authors


def _terms_from(record: dict[str, Any]) -> list[tuple[str, str, float | None]]:
    terms: list[tuple[str, str, float | None]] = []
    for keyword in record.get("keywords") or []:
        score = keyword.get("score")
        if score is not None and score < KEYWORD_SCORE_FLOOR:
            continue
        name = as_text(keyword.get("display_name"))
        if name:
            terms.append((name, "keyword", score))
    for topic in record.get("topics") or []:
        name = as_text(topic.get("display_name"))
        if name:
            terms.append((name, "topic", topic.get("score")))
    return terms


def to_paper(record: dict[str, Any]) -> Paper:
    """Normalise one OpenAlex work."""
    primary = record.get("primary_location") or {}
    venue_source = primary.get("source") or {}
    best_oa = record.get("best_oa_location") or {}

    paper = Paper.build(
        title=as_text(record.get("display_name") or record.get("title")),
        source=SOURCE,
        doi=as_text(record.get("doi")),
        source_id=id_tail(record.get("id"), "/"),
        abstract=invert_abstract(record.get("abstract_inverted_index")),
        year=optional_int(record.get("publication_year")),
        venue=as_text(venue_source.get("display_name")),
        venue_type=as_text(record.get("type")),
        citation_count=optional_int(record.get("cited_by_count")),
        url=as_text(record.get("id")),
        pdf_url=as_text(best_oa.get("pdf_url")),
        # Publishers answer a direct PDF request with 403 far more often than
        # they block the landing page, and the landing page is where the
        # corresponding-author address is rendered as HTML.
        landing_page_url=as_text(best_oa.get("landing_page_url")),
    )
    paper.authors = _authors_from(record)
    paper.terms = _terms_from(record)
    paper.referenced_ids = [id_tail(r, "/") for r in record.get("referenced_works") or []]
    return paper


def to_person(record: dict[str, Any]) -> Person:
    """Normalise one OpenAlex author profile, career history included."""
    from academia.core.models import Affiliation, Institution, stable_id

    openalex_id = id_tail(record.get("id"), "/")
    person = Person(
        person_id=stable_id("person", normalize_orcid(record.get("orcid")) or openalex_id),
        display_name=as_text(record.get("display_name")),
        orcid=normalize_orcid(record.get("orcid")),
        openalex_id=openalex_id,
        confidence=0.99 if record.get("orcid") else 0.9,
        resolution_method="orcid" if record.get("orcid") else "openalex_id",
    )
    person.works_by_year = {
        int(entry["year"]): int(entry.get("works_count") or 0)
        for entry in record.get("counts_by_year") or []
        if isinstance(entry, dict) and isinstance(entry.get("year"), int)
    }
    person.names = [as_text(n) for n in record.get("display_name_alternatives") or []]
    person.topics = [as_text(t.get("display_name")) for t in record.get("topics") or []][:8]

    last_known = {
        id_tail(i.get("id"), "/")
        for i in record.get("last_known_institutions") or []
        if isinstance(i, dict)
    }
    for entry in record.get("affiliations") or []:
        institution = entry.get("institution") or {}
        name = as_text(institution.get("display_name"))
        if not name:
            continue
        years = sorted(y for y in (entry.get("years") or []) if isinstance(y, int))
        built = Institution.build(
            name=name,
            ror_id=as_text(institution.get("ror")),
            country_code=as_text(institution.get("country_code")).upper(),
            type=as_text(institution.get("type")),
        )
        person.affiliations.append(
            Affiliation(
                inst_id=built.inst_id,
                institution=name,
                country_code=built.country_code,
                year_from=years[0] if years else None,
                year_to=years[-1] if years else None,
                is_current=id_tail(institution.get("id"), "/") in last_known,
                kind=as_text(institution.get("type")),
                source=SOURCE,
                source_url=as_text(record.get("id")),
            )
        )
    return person


class OpenAlex(PaperSource, AuthorSource):
    """Works search plus author enrichment."""

    request_delay = 0.15
    key_env = KEY_ENV

    WORK_SELECT = (
        "id,doi,display_name,publication_year,type,cited_by_count,primary_location,"
        "best_oa_location,authorships,corresponding_author_ids,keywords,topics,"
        "referenced_works,abstract_inverted_index"
    )
    AUTHOR_SELECT = (
        "id,orcid,display_name,display_name_alternatives,affiliations,"
        "last_known_institutions,topics,works_count,cited_by_count,counts_by_year"
    )

    @property
    def name(self) -> str:
        return SOURCE

    def resolve_open_access_pdfs(self, dois: list[str], *, timeout: int = 60) -> dict[str, str]:
        """Return repository/publisher PDF locations for many DOIs per request."""
        unique = list(dict.fromkeys(doi.strip().lower() for doi in dois if doi.strip()))
        resolved: dict[str, str] = {}
        # Keep URLs comfortably below common proxy limits while still replacing
        # dozens of per-paper calls with one indexed query.
        for start in range(0, len(unique), 50):
            batch = unique[start : start + 50]
            data = get_json(
                build_url(
                    WORKS_URL,
                    _identified(
                        {
                            "filter": "doi:" + "|".join(batch),
                            "per-page": 50,
                            "select": "doi,locations",
                        }
                    ),
                ),
                SOURCE,
                timeout=timeout,
            )
            for record in data.get("results") or []:
                if not isinstance(record, dict):
                    continue
                doi = as_text(record.get("doi")).lower()
                doi = doi.removeprefix("https://doi.org/")
                locations = [
                    item for item in record.get("locations") or [] if isinstance(item, dict)
                ]
                locations.sort(
                    key=lambda item: (item.get("source") or {}).get("type") != "repository"
                )
                pdf = next(
                    (as_text(item.get("pdf_url")) for item in locations if item.get("pdf_url")), ""
                )
                if doi and pdf:
                    resolved[doi] = pdf
        return resolved

    def adapt_expression(self, expression: str) -> str:
        """OpenAlex full-text search has no boolean grammar — strip the operators.

        Passing ``AND``/``OR``/quotes through would have them matched as literal
        words, quietly wrecking relevance.
        """
        cleaned = expression.replace('"', " ")
        for operator in (" AND ", " OR ", " NOT ", "(", ")"):
            cleaned = cleaned.replace(operator, " ")
        return " ".join(cleaned.split())

    def search(
        self,
        expression: str,
        query_id: str,
        *,
        page: int = 1,
        per_page: int = 25,
        year_from: int | None = None,
        year_to: int | None = None,
        timeout: int = 30,
    ) -> SearchPage:
        filters = []
        if year_from:
            filters.append(f"from_publication_date:{year_from}-01-01")
        if year_to:
            filters.append(f"to_publication_date:{year_to}-12-31")

        url = build_url(
            WORKS_URL,
            _identified(
                {
                    "search": self.adapt_expression(expression),
                    "per-page": min(per_page, 200),
                    "page": page,
                    "select": self.WORK_SELECT,
                    "filter": ",".join(filters) if filters else None,
                }
            ),
        )
        data = get_json(url, SOURCE, timeout=timeout)
        results = [r for r in data.get("results") or [] if isinstance(r, dict)]
        return SearchPage(
            source=SOURCE,
            query_id=query_id,
            page=page,
            total_count=int((data.get("meta") or {}).get("count") or len(results)),
            papers=[to_paper(r) for r in results],
            raw=data,
        )

    def get_author(self, author_id: str, *, timeout: int = 30) -> Person | None:
        url = build_url(
            f"{AUTHORS_URL}/{id_tail(author_id, '/')}", _identified({"select": self.AUTHOR_SELECT})
        )
        from academia.core.errors import SourceError

        try:
            return to_person(get_json(url, SOURCE, timeout=timeout))
        except SourceError as error:
            if error.details.get("status") == 404:
                return None
            raise

    def find_author_by_orcid(self, orcid: str, *, timeout: int = 30) -> Person | None:
        clean = normalize_orcid(orcid)
        if not clean:
            return None
        return self.get_author(f"https://orcid.org/{clean}", timeout=timeout)

    def search_authors(self, name: str, *, limit: int = 10, timeout: int = 30) -> list[Person]:
        """Author profiles OpenAlex finds for a name — proposals, never identities."""
        url = build_url(
            AUTHORS_URL,
            _identified({"search": name, "per-page": min(limit, 50), "select": self.AUTHOR_SELECT}),
        )
        data = get_json(url, SOURCE, timeout=timeout)
        return [to_person(r) for r in data.get("results") or [] if isinstance(r, dict)]

    def get_author_papers(
        self, author_id: str, *, limit: int = 50, timeout: int = 30
    ) -> list[Paper]:
        url = build_url(
            WORKS_URL,
            _identified(
                {
                    "filter": f"author.id:{id_tail(author_id, '/')}",
                    "per-page": min(limit, 200),
                    "sort": "publication_date:desc",
                    "select": self.WORK_SELECT,
                }
            ),
        )
        data = get_json(url, SOURCE, timeout=timeout)
        return [to_paper(r) for r in data.get("results") or [] if isinstance(r, dict)]
