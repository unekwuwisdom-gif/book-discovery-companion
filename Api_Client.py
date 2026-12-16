"""Searches Open Library and turns the results into Book objects."""

import re
from dataclasses import dataclass, field

import requests

SEARCH_URL = "https://openlibrary.org/search.json"
COVER_URL = "https://covers.openlibrary.org/b/id/{}-M.jpg"
# The details we ask Open Library to send back for every book.
FIELDS = ("key,title,author_name,first_publish_year,subject,"
          "number_of_pages_median,isbn,cover_i")


class BookNotFoundError(Exception):
    """The search worked, but no book matched."""


class BookAPIError(Exception):
    """Open Library could not be reached, or sent a reply we can't use."""


@dataclass
class Book:
    """Use your team's own Book class if you already have one.
    These field names match what storage_manager.py saves."""
    key: str
    title: str
    authors: list = field(default_factory=list)
    first_publish_year: int = None   # None when the year is missing
    subjects: list = field(default_factory=list)
    page_count: int = None
    isbn: str = None
    cover_url: str = None            # None when there is no cover


def clean(text):
    """Remove extra spaces: '  Dune   ' becomes 'Dune'."""
    return re.sub(r"\s+", " ", str(text or "")).strip()


def find_year(value):
    """Find a year in messy text such as 'March 3, 1958' or 'c1999'."""
    match = re.search(r"(?<!\d)(1\d{3}|20\d{2})(?!\d)", str(value or ""))
    return int(match.group(1)) if match else None


def clean_isbn(text):
    """Return a valid ISBN-10/13 without hyphens or spaces, else None."""
    isbn = re.sub(r"[\s-]", "", str(text or "")).upper()
    if not re.fullmatch(r"\d{9}[\dX]|97[89]\d{10}", isbn):
        return None
    digits = [10 if c == "X" else int(c) for c in isbn]
    if len(isbn) == 10:   # check digit: weights 10, 9, ... 1
        ok = sum(d * (10 - i) for i, d in enumerate(digits)) % 11 == 0
    else:                 # check digit: weights 1, 3, 1, 3 ...
        ok = sum(d * (3 if i % 2 else 1) for i, d in enumerate(digits)) % 10 == 0
    return isbn if ok else None


class OpenLibraryClient:
    def __init__(self, timeout=10, session=None):
        self.timeout = timeout
        self.session = session or requests.Session()
        # Open Library asks apps to say who they are.
        self.session.headers["User-Agent"] = "BookDiscoveryCompanion (student project)"

    # ----- Searching -----

    def search_by_title(self, title, limit=10):
        return self._search({"title": self._text(title, "a title")}, limit)

    def search_by_author(self, author, limit=10):
        return self._search({"author": self._text(author, "an author")}, limit)

    def search_by_isbn(self, isbn):
        """Return the one matching Book."""
        if not clean(isbn):
            raise ValueError("Please type an ISBN.")
        good = clean_isbn(isbn)
        if not good:
            raise ValueError("That is not a valid ISBN-10 or ISBN-13.")
        return self._search({"isbn": good}, 1, isbn=good)[0]

    def search(self, text, by="title"):
        """For a search box: by is 'title', 'author' or 'isbn'."""
        if by == "isbn":
            return [self.search_by_isbn(text)]
        if by == "author":
            return self.search_by_author(text)
        return self.search_by_title(text)

    def similar_books(self, book, limit=5):
        """Books with a shared author or subjects, best matches first."""
        queries = [f'subject:"{s}"' for s in book.subjects[:3]]
        queries += [f'author:"{a}"' for a in book.authors[:2]]
        found = {}
        for query in queries:
            try:
                found.update({b.key: b for b in self._search({"q": query}, 20)})
            except BookNotFoundError:
                pass                       # nothing for this query, carry on
        found.pop(book.key, None)          # never suggest the same book

        def score(other):                  # a shared author counts double
            return (len(set(other.subjects) & set(book.subjects))
                    + 2 * len(set(other.authors) & set(book.authors)))

        return sorted(found.values(), key=score, reverse=True)[:limit]

    # ----- Behind the scenes -----

    def _text(self, text, what):
        if not clean(text):
            raise ValueError(f"Please type {what} to search for.")
        return clean(text)

    def _search(self, params, limit, isbn=None):
        params = {**params, "limit": limit, "fields": FIELDS}
        try:
            reply = self.session.get(SEARCH_URL, params=params,
                                     timeout=self.timeout)
            reply.raise_for_status()
            docs = reply.json().get("docs") or []
        except requests.exceptions.Timeout as error:
            raise BookAPIError("Open Library took too long. Try again.") from error
        except requests.exceptions.ConnectionError as error:
            raise BookAPIError("Could not reach Open Library. "
                               "Check your internet connection.") from error
        except (requests.exceptions.RequestException, ValueError,
                AttributeError) as error:
            # Server errors, unreadable replies and anything unexpected.
            raise BookAPIError(f"Open Library gave a bad reply: {error}") from error

        books = [self._make_book(doc, isbn) for doc in docs
                 if isinstance(doc, dict)]
        books = [b for b in books if b]    # drop results we can't use
        if not books:
            raise BookNotFoundError("No books matched your search.")
        return books

    def _make_book(self, doc, isbn=None):
        """Turn one result into a Book. Missing details become None or []."""
        title = clean(doc.get("title"))
        if not title or not doc.get("key"):
            return None
        # Use the ISBN searched for, else the first valid one in the result.
        isbn = isbn or next(filter(None, map(clean_isbn, (doc.get("isbn") or []))), None)
        pages = doc.get("number_of_pages_median")
        cover = doc.get("cover_i")
        return Book(
            key=doc["key"],
            title=title,
            authors=list(filter(None, map(clean, (doc.get("author_name") or [])))),
            first_publish_year=find_year(doc.get("first_publish_year")),
            subjects=list(filter(None, map(clean, (doc.get("subject") or [])[:10]))),
            page_count=pages if isinstance(pages, int) and pages > 0 else None,
            isbn=isbn,
            cover_url=COVER_URL.format(cover) if cover else None,
        )
