import json
import re
import time
from datetime import date
from pathlib import Path
from urllib.parse import urljoin

import httpx
from selectolax.lexbor import LexborHTMLParser, LexborNode

# we want Prague only
BASE_URL = "https://www.jobs.cz/prace/praha/"
SITE_URL = "https://www.jobs.cz" # turns /rpd/2001537839/ into full link
HEADERS = {"User-Agent": "jobtracker"}
MAX_PAGES = 1000  # safety limit so we do not loop forever

RPD_ID_RE = re.compile(r"/rpd/(\d+)")  # id jobu
INVISIBLE_RE = re.compile(r"[\u200b\u200c\u200d\u2060]")  # zero-width characters jobs.cz puts around "–"
SALARY_RE = re.compile(r"(\d[\d ]*\d)\s*(?:[–-]\s*(\d[\d ]*\d)\s*)?Kč")  # "40 000 – 70 000 Kč"

# this sometimes caused issues
def clean(text: str) -> str:
    """Remove invisible characters and squash all spaces (incl. &nbsp;) into single spaces."""
    return " ".join(INVISIBLE_RE.sub("", text).split())

# salary has space convert to int
def to_int(text: str | None) -> int | None:
    """'40 000' -> 40000"""
    return int(re.sub(r"\D", "", text)) if text else None

# get cards
def parse_card(card: LexborNode) -> dict | None:
    """Turn one job card into a dict. Returns None for cards that aren't job ads."""
    link = card.css_first("h2 a")
    if link is None:
        return None
    href = link.attributes.get("href") or ""
    id_match = RPD_ID_RE.search(href)
    job_id = id_match.group(1) if id_match else link.attributes.get("data-jobad-id")
    if not job_id:
        return None

    footer_item = card.css_first(".SearchResultCard__footerItem")
    employer = clean(footer_item.text()) if footer_item else None

    salary_text = salary_min = salary_max = None
    for span in card.css("span"):
        match = SALARY_RE.search(clean(span.text()))
        if match:
            salary_text = match.group(0)
            salary_min = to_int(match.group(1))
            salary_max = to_int(match.group(2))
            break

    return {
        "id": job_id,
        "title": clean(link.text()),
        "url": urljoin(SITE_URL, href.split("?")[0]),
        "employer": employer,
        "salary_text": salary_text,
        "salary_min": salary_min,
        "salary_max": salary_max,
    }


def main() -> None:
    out_path = Path("data/jobs") / f"{date.today().isoformat()}.jsonl"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    total = 0

    with httpx.Client(headers=HEADERS, timeout=30, follow_redirects=True) as client, \
            out_path.open("w", encoding="utf-8") as out:
        for page in range(1, MAX_PAGES + 1):
            try:
                response = client.get(BASE_URL, params={"page": page} if page > 1 else {})
                response.raise_for_status()
            except httpx.HTTPError as error:
                print(f"ERROR: page {page} failed ({error}), stopping.")
                break

            cards = LexborHTMLParser(response.text).css("article.SearchResultCard")
            jobs = [job for job in map(parse_card, cards) if job]
            if not jobs:
                print(f"Page {page} has no job cards, that was the last page.")
                break

            # if page == 1:  # visual check on parsing
            #     for job in jobs[:3]:
            #        print(json.dumps(job, ensure_ascii=False, indent=2))

            for job in jobs:
                out.write(json.dumps(job, ensure_ascii=False) + "\n")
            total += len(jobs)
            print(f"Page {page}: {len(jobs)} jobs (total {total})")
            time.sleep(1)

    print(f"Done: {total} jobs saved to {out_path}")


if __name__ == "__main__":
    main()