import json
import math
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

CARD_SELECTOR = 'article.SearchResultCard, article[id^="advert-"]'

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

def find_employer(card: LexborNode) -> str | None:
    # New layout: <li><span class="accessibility-hidden">Název firmy:</span><span class="text-wrap-pretty">...</span></li>
    for item in card.css("li"):
        label = item.css_first(".accessibility-hidden")
        if label is not None and clean(label.text()) == "Název firmy:":
            value = item.css_first(".text-wrap-pretty")
            return clean(value.text()) if value else None
    # Old layout
    footer_item = card.css_first(".SearchResultCard__footerItem")
    return clean(footer_item.text()) if footer_item else None

def find_salary(card: LexborNode) -> dict:
    for node in card.css("li, span"):
        match = SALARY_RE.search(clean(node.text()))
        if match:
            return {
                "salary_text": match.group(0),
                "salary_min": to_int(match.group(1)),
                "salary_max": to_int(match.group(2)),
            }
    return {"salary_text": None, "salary_min": None, "salary_max": None}

# get cards
def parse_card(card: LexborNode, page_url: str) -> dict | None:
    """Turn one job card into a dict. Works with both the old and the new jobs.cz layout."""
    link = card.css_first('a[data-testid="advert-link"]') or card.css_first("h2 a")
    if link is None:
        return None
    href = link.attributes.get("href") or ""

    card_id = card.attributes.get("id") or ""
    if card_id.startswith("advert-"):  # new layout: <article id="advert-<uuid>">
        job_id = card_id.removeprefix("advert-")
    else:  # old layout: number from the /rpd/ link
        id_match = RPD_ID_RE.search(href)
        job_id = id_match.group(1) if id_match else link.attributes.get("data-jobad-id")
    if not job_id:
        return None

    return {
        "id": job_id,
        "title": clean(link.text()),
        "url": urljoin(page_url, href.split("?")[0]),
        "employer": find_employer(card),
        **find_salary(card),
    }


# def parse_total(parser: LexborHTMLParser) -> int | None:
#    """Read the number from 'Našli jsme 5 541 nabídek'."""
#    if parser.body is None:
#        return None
#    match = TOTAL_RE.search(clean(parser.body.text(separator=" ")))
#    return to_int(match.group(1)) if match else None


def main() -> None:
    out_path = Path("data/jobs") / f"{date.today().isoformat()}.jsonl"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    seen_ids: set[str] = set()
    last_page = MAX_PAGES
    total_reported = None

    with httpx.Client(headers=HEADERS, timeout=30, follow_redirects=True) as client, \
            out_path.open("w", encoding="utf-8") as out:
        for page in range(1, MAX_PAGES + 1):
            try:
                response = client.get(BASE_URL, params={"page": page} if page > 1 else {})
                response.raise_for_status()
            except httpx.HTTPError as error:
                print(f"ERROR: page {page} failed ({error}), stopping.")
                break

            page_url = str(response.url)  # may be beta.jobs.cz after the redirect
            parser = LexborHTMLParser(response.text)
            jobs = [job for card in parser.css(CARD_SELECTOR) if (job := parse_card(card, page_url))]

            if page == 1:
                print(f"Page 1 came from {page_url}")
                for job in jobs[:3]:  # show a few results so you can check the parsing
                    print(json.dumps(job, ensure_ascii=False, indent=2))
                # total_reported = parse_total(parser)
                if total_reported and jobs:
                    last_page = math.ceil(total_reported / len(jobs))
                    print(f"jobs.cz reports {total_reported} jobs -> {last_page} pages")
                else:
                    print("WARNING: could not read the total, relying on the duplicate check")

            new_jobs = [job for job in jobs if job["id"] not in seen_ids]
            if not new_jobs:
                print(f"Page {page} has no new jobs, stopping.")
                break

            for job in new_jobs:
                out.write(json.dumps(job, ensure_ascii=False) + "\n")
                seen_ids.add(job["id"])
            print(f"Page {page}/{last_page}: {len(new_jobs)} new jobs (total {len(seen_ids)})")

            if page >= last_page:
                break
            time.sleep(1)

    print(f"Done: {len(seen_ids)} jobs saved to {out_path}")
    if total_reported and len(seen_ids) < 0.9 * total_reported:
        print(f"WARNING: got {len(seen_ids)} jobs but jobs.cz reported {total_reported}")


if __name__ == "__main__":
    main()