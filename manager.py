"""Saves your reading list to JSON and exports it to CSV."""

import csv
import json
import re
from pathlib import Path

STATUSES = ["Want to Read", "Reading", "Finished"]
FIELDS = ["key", "title", "authors", "first_publish_year", "subjects",
          "page_count", "isbn", "cover_url", "status", "reading_guide"]


class StorageError(Exception):
    """A friendly error message that the app can show to the user."""


class ReadingListManager:
    def __init__(self, path="data/reading_list.json"):
        self.path = Path(path)
        self.load_warning = None    # set if the saved file was damaged
        self.books = self.load()    # {key: book}

    # ----- Saving and loading -----

    def load(self):
        """Read the saved list, or start an empty one."""
        try:
            books = json.loads(self.path.read_text(encoding="utf-8"))
            # Make sure the file holds what we expect.
            if not all(b["title"] and b["status"] in STATUSES
                       for b in books.values()):
                raise ValueError
            return books
        except FileNotFoundError:
            return {}               # first time using the app
        except (ValueError, KeyError, TypeError, AttributeError):
            # Damaged file: rename it so nothing is lost, then start fresh.
            backup = self.path.with_suffix(".backup")
            self.path.replace(backup)
            self.load_warning = f"Your list was damaged. It is in {backup}."
            return {}
        except OSError as error:
            raise StorageError(f"Could not open your list: {error}")

    def save(self):
        """Write to a temporary file first, so a failed save loses nothing."""
        temp = self.path.with_suffix(".tmp")
        try:
            text = json.dumps(self.books, indent=2)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp.write_text(text, encoding="utf-8")
            temp.replace(self.path)
        except (OSError, TypeError) as error:
            raise StorageError(f"Could not save your list: {error}")

    # ----- Managing books -----

    def get_book(self, key):
        if key not in self.books:
            raise StorageError("That book is not in your list.")
        return self.books[key]

    def list_books(self, status=None):
        """All books, or only those with one status."""
        return [b for b in self.books.values()
                if status is None or b["status"] == status]

    def add_book(self, book, status="Want to Read"):
        """Add a dictionary or a Book object, and return its key."""
        data = book if isinstance(book, dict) else getattr(book, "__dict__", {})

        # \s+ matches extra spaces. Missing titles become an empty string.
        title = re.sub(r"\s+", " ", str(data.get("title") or "")).strip()
        if not title:
            raise StorageError("A book needs a title.")

        # Use the Open Library key, else the ISBN, else the title and authors.
        key = (data.get("key") or data.get("isbn")
               or f"{title} {data.get('authors') or ''}".lower())
        if key in self.books:
            raise StorageError("That book is already in your list.")
        self.check_status(status)

        # Anything missing (year, cover and so on) is stored as None.
        saved = {field: data.get(field) for field in FIELDS}
        saved.update(key=key, title=title, reading_guide=None)
        self.books[key] = saved
        self.set_status(key, status)   # adds the status, then saves
        return key

    def update_book(self, key, **changes):
        """Example: update_book(key, page_count=300)"""
        book = self.get_book(key)
        allowed = FIELDS[1:8]          # title through cover_url
        if not changes or any(name not in allowed for name in changes):
            raise StorageError(f"You can only change: {', '.join(allowed)}")
        if "title" in changes and not str(changes["title"] or "").strip():
            raise StorageError("A book needs a title.")
        book.update(changes)
        self.save()

    def check_status(self, status):
        if status not in STATUSES:
            raise StorageError(f"Choose one of: {', '.join(STATUSES)}")

    def set_status(self, key, status):
        self.check_status(status)
        self.get_book(key)["status"] = status
        self.save()

    def attach_guide(self, key, guide):
        if not guide:
            raise StorageError("The reading guide is empty.")
        self.get_book(key)["reading_guide"] = guide
        self.save()

    def remove_book(self, key):
        self.get_book(key)             # checks that the book exists
        del self.books[key]
        self.save()

    # ----- Export -----

    def export_csv(self, path="data/reading_list.csv"):
        try:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            # utf-8-sig helps Excel show accented letters correctly.
            with open(path, "w", newline="", encoding="utf-8-sig") as file:
                writer = csv.DictWriter(file, FIELDS, extrasaction="ignore")
                writer.writeheader()
                for book in self.books.values():
                    # A CSV cell holds text, so convert lists and dictionaries.
                    row = {}
                    for name, value in book.items():
                        if isinstance(value, list):
                            value = "; ".join(map(str, value))
                        elif isinstance(value, dict):
                            value = json.dumps(value, ensure_ascii=False)
                        # Stop Excel running text like "=1+1" as a formula.
                        if str(value).startswith(("=", "+", "-", "@")):
                            value = f"'{value}"
                        row[name] = value
                    writer.writerow(row)
        except OSError as error:
            raise StorageError(f"Could not export the CSV: {error}")