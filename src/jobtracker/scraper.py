import json
import re
import time
from collections import Counter
from datetime import date
from urllib.parse import urljoin

import httpx
from selectolax.lexbor import LexborHTMLParser

from jobtracker.config import PROJECT_ROOT

BASE_URL = "https://www.jobs.cz/prace/praha/"  # Prague only
HEADERS = {"User-Agent": "jobtracker (personal project; contact: your@email.cz)"}
MAX_PAGES = 1000  # safety limit so we do not loop forever
DELAY_SECONDS = 1

# try catch for the two layouts
class LayoutNotFound(Exception):
    """The page has no job cards in the expected layout."""

# this caused issues
INVISIBLE_RE = re.compile(r"[\u200b\u200c\u200d\u2060]")  # zero-width characters jobs.cz puts around "–"
def clean(text: str) -> str:
    """Remove invisible characters and squash all spaces (incl. &nbsp;) into single spaces."""
    return " ".join(INVISIBLE_RE.sub("", text).split())

# salary has space convert to int
SALARY_RE = re.compile(r"(\d[\d ]*\d)\s*(?:[–-]\s*(\d[\d ]*\d)\s*)?Kč")
def to_int(text: str | None) -> int | None:
    """'40 000' -> 40000"""
    return int(re.sub(r"\D", "", text)) if text else None

def find_salary(card) -> dict:
    """works ok for both layouts - the first line in the card that contains kč"""
    for node in card.css("li, span"):
        match = SALARY_RE.search(clean(node.text()))
        if match:
            return {
                "salary_text": match.group(0),
                "salary_min": to_int(match.group(1)),
                "salary_max": to_int(match.group(2)),
            }
    return {"salary_text": None, "salary_min": None, "salary_max": None}

def parse_new_layout(parser: LexborHTMLParser, page_url: str) -> list[dict]:
    """New layout: <article id="advert-<uuid>">"""
    cards = parser.css('article[id^="advert-"]') # card idefiend as <article> whose id starts with advert-
    if not cards:
        raise LayoutNotFound("no <article id='advert-...'> cards")

    jobs = []
    for card in cards:
        link = card.css_first('a[data-testid="advert-link"]')
        if link is None:
            continue

        employer = None
        for item in card.css("li"):
            label = item.css_first(".accessibility-hidden")
            if label is not None and clean(label.text()) == "Název firmy:":
                value = item.css_first(".text-wrap-pretty")
                employer = clean(value.text()) if value else None
                break

        jobs.append({
            "id": card.attributes["id"].removeprefix("advert-"),
            "title": clean(link.text()),
            "url": urljoin(page_url, (link.attributes.get("href") or "").split("?")[0]),
            "employer": employer,
            **find_salary(card),
            "layout": "new",
        })
    return jobs

RPD_ID_RE = re.compile(r"/rpd/(\d+)") # old layout job id e.g. /rpd/2001537839/

def parse_old_layout(parser: LexborHTMLParser, page_url: str) -> list[dict]:
    """Old layout: <article class="SearchResultCard"> with /rpd/<number>/ links"""
    cards = parser.css("article.SearchResultCard")
    if not cards:
        raise LayoutNotFound("no <article class='SearchResultCard'> cards")

    jobs = []
    for card in cards:
        link = card.css_first("h2 a")
        if link is None:
            continue
        href = link.attributes.get("href") or ""
        id_match = RPD_ID_RE.search(href)
        job_id = id_match.group(1) if id_match else link.attributes.get("data-jobad-id")
        if not job_id:
            continue

        footer_item = card.css_first(".SearchResultCard__footerItem")
        jobs.append({
            "id": job_id,
            "title": clean(link.text()),
            "url": urljoin(page_url, href.split("?")[0]),
            "employer": clean(footer_item.text()) if footer_item else None,
            **find_salary(card),
            "layout": "old",
        })
    return jobs

def parse_page(html: str, page_url: str, page: int) -> list[dict]:
    """Try the new layout first, fall back to the old one."""
    parser = LexborHTMLParser(html)
    try:
        return parse_new_layout(parser, page_url)
    except Exception as new_error:
        try:
            jobs = parse_old_layout(parser, page_url)
            print(f"Page {page}: new layout failed ({new_error}), used the old layout instead")
            return jobs
        except Exception as old_error:
            print(f"Page {page}: no job cards in either layout (new: {new_error}; old: {old_error})")
            return []

def main() -> None:
    out_path = PROJECT_ROOT / "data" / "jobs" / f"{date.today().isoformat()}.jsonl"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    seen_ids: set[str] = set()
    layouts: Counter[str] = Counter()

    with httpx.Client(headers=HEADERS, timeout=30, follow_redirects=True) as client, \
            out_path.open("w", encoding="utf-8") as out:
        for page in range(1, MAX_PAGES + 1):
            try:
                response = client.get(BASE_URL, params={"page": page} if page > 1 else {})
                response.raise_for_status()
            except httpx.HTTPError as error:
                print(f"ERROR: page {page} failed ({error}), stopping.")
                break

            jobs = parse_page(response.text, str(response.url), page)
            new_jobs = [job for job in jobs if job["id"] not in seen_ids]
            if not new_jobs:
                print(f"Page {page} has no new jobs, stopping.")
                break

            for job in new_jobs:
                out.write(json.dumps(job, ensure_ascii=False) + "\n")
                seen_ids.add(job["id"])
                layouts[job["layout"]] += 1
            print(f"Page {page}: {len(new_jobs)} new jobs (total {len(seen_ids)})")
            time.sleep(DELAY_SECONDS)

    print(f"Done: {len(seen_ids)} jobs saved to {out_path} (layouts: {dict(layouts)})")


if __name__ == "__main__":
    main()