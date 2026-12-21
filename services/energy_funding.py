"""Read the project LV separately from the public, project-independent KfW table."""

from datetime import date, datetime
from html.parser import HTMLParser
import re
from threading import Lock
from time import monotonic

from flask import current_app
import requests


KFW = ("https://www.kfw-formularsammlung.de/KonditionenanzeigerINet/"
       "KonditionenAnzeiger?ProgrammNameNr=261+297+298")
_lock = Lock()
_cached = (0, [])


def costs(project, actor):
    base = current_app.config["VECTOPLAN_LV_INTERNAL_URL"].rstrip("/")
    response = requests.get(base + "/v1/construction-costs", headers={
        "X-Vectoplan-Project-Id": str(project),
        "X-Vectoplan-User-Id": str(actor),
    }, timeout=(1.5, 6), allow_redirects=False)
    if response.status_code != 200:
        raise RuntimeError("LV unavailable")
    body = response.json()
    if body.get("project") != project or not isinstance(body.get("documents"), list):
        raise RuntimeError("LV project mismatch")
    return [{key: row.get(key) for key in ("id", "name", "net", "unpriced", "overheadOpen")}
            for row in body["documents"] if isinstance(row, dict)]


class _Table(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows, self.row, self.cell = [], [], None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.row = []
        if tag == "td":
            self.cell = []

    def handle_data(self, text):
        if self.cell is not None:
            self.cell.extend(text.split())

    def handle_endtag(self, tag):
        if tag == "td" and self.cell is not None:
            self.row.append(" ".join(self.cell))
            self.cell = None
        if tag == "tr" and len(self.row) == 6:
            self.rows.append(self.row)


def parse_rates(html, today):
    table = _Table()
    table.feed(html)
    rows = {}
    for label, code, comment, interest, payout, since in table.rows:
        if code not in {"261", "297", "298"} or comment or payout != "100":
            continue
        if not label.startswith("BEG Wohngebäude" if code == "261" else "KFN Wohngebäude"):
            continue
        terms = re.search(r"(\d+)\s*/\s*(\d+)\s*/\s*(\d+)$", label)
        pair = re.fullmatch(r"(\d{1,2},\d{2})\s*\((\d{1,2},\d{2})\)", interest)
        if not terms or not pair:
            continue
        years, grace, fixed = map(int, terms.groups())
        nominal, effective = [float(v.replace(",", ".")) for v in pair.groups()]
        try:
            valid = datetime.strptime(since, "%d.%m.%Y").date()
        except ValueError:
            continue
        if valid > today or not (1 <= grace < fixed == 10 <= years <= 35 and nominal <= effective <= 25):
            continue
        key = (code, years, grace, fixed)
        # Ignore ambiguous rates, promotional footnotes and bullet loans.
        rows[key] = None if key in rows else dict(code=code, years=years, grace=grace, fixed=fixed,
                                                 nominal=nominal, effective=effective, since=since)
    return [row for row in rows.values() if row]


def rates():
    global _cached
    with _lock:
        if monotonic() >= _cached[0]:
            result = []
            try:
                response = requests.get(KFW, timeout=(2, 4), allow_redirects=False)
                if response.status_code == 200 and len(response.content) < 500000:
                    result = parse_rates(response.content.decode("utf-8"), date.today())
            except (requests.RequestException, UnicodeError, ValueError):
                pass
            _cached = (monotonic() + (1800 if result else 60), result)
        return _cached[1]
