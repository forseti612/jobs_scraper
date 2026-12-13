import hashlib
import sqlite3
import time
from datetime import datetime
from pathlib import Path

import anthropic
import httpx
from selectolax.lexbor import LexborHTMLParser

from jobtracker.config import Settings
from jobtracker.db import DB_PATH
from jobtracker.scraper import HEADERS, clean

# scripts prompts an ai model to decide on which jobs are relevant for the user and scores them

PROFILE_PATH = Path("profile.md")
SCREEN_BATCH_SIZE = 100 # ask ai in batches
MAX_AD_CHARS = 15_000  # cut very long ads to keep cost down

# table that saves the ai decisions and ratings
RATINGS_SCHEMA = """
CREATE TABLE IF NOT EXISTS job_ratings (
    job_id          TEXT NOT NULL REFERENCES jobs(job_id),
    stage           TEXT NOT NULL,  -- 'screen' or 'detail'
    relevant        INTEGER NOT NULL,
    score           INTEGER,
    reason          TEXT,
    model           TEXT NOT NULL,
    profile_version TEXT NOT NULL,
    rated_at        TEXT NOT NULL,
    emailed_at      TEXT,
    PRIMARY KEY (job_id, stage)
);
"""

# prompts
SCREEN_INSTRUCTIONS = """You pre-screen job ads for a job seeker whose profile is below.
You get a numbered list of ads in the form: title | employer | salary.
Return the numbers of every ad that COULD plausibly match the profile.
Be inclusive: if you are unsure, keep the ad. A second step will read the full ad.
Drop only ads that clearly do not fit (wrong field, clearly wrong seniority, an obvious deal-breaker)."""

DETAIL_INSTRUCTIONS = """You decide whether a job ad is relevant for the job seeker whose profile is below.
Read the full ad carefully. Mark it relevant only if it fits the must-haves and has none of the deal-breakers.
If information is missing (for example salary), judge on what is there and mention it in the reason.
score: 0-100, how well the ad fits. reason: 1-2 sentences in English."""

# outputs expected
SCREEN_TOOL = {
    "name": "record_screening",
    "description": "Record which numbered job ads could match the profile.",
    "input_schema": {
        "type": "object",
        "properties": {"keep": {"type": "array", "items": {"type": "integer"}}},
        "required": ["keep"],
    },
}

DETAIL_TOOL = {
    "name": "record_decision",
    "description": "Record whether this job ad is relevant for the job seeker.",
    "input_schema": {
        "type": "object",
        "properties": {
            "relevant": {"type": "boolean"},
            "score": {"type": "integer", "minimum": 0, "maximum": 100},
            "reason": {"type": "string"},
        },
        "required": ["relevant", "score", "reason"],
    },
}

# ask ai
def ask(client: anthropic.Anthropic, model: str, system: str, prompt: str, tool: dict) -> dict:
    """Send one request and force Claude to answer through the tool, so we always get clean JSON."""
    response = client.messages.create(
        model=model,
        max_tokens=1024, # maybe try adjusting this?
        system=system,
        tools=[tool],
        tool_choice={"type": "tool", "name": tool["name"]},
        messages=[{"role": "user", "content": prompt}],
    )
    return next(block.input for block in response.content if block.type == "tool_use")

# just gets current time, its then saved in the table as time of rating
def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def screen(conn, client, settings, profile: str, version: str) -> None:
    rows = conn.execute("""
        SELECT job_id, title, employer, salary_text FROM jobs
        WHERE last_seen = (SELECT max(date) FROM scrape_days)
          AND job_id NOT IN (SELECT job_id FROM job_ratings WHERE stage = 'screen')
    """).fetchall() # gets all jobs needing screening (if one already exists its reused)
    print(f"Screening {len(rows)} new jobs")
    system = f"{SCREEN_INSTRUCTIONS}\n\n# Profile\n{profile}" # builds the prompt

    for start in range(0, len(rows), SCREEN_BATCH_SIZE): # for each batch it asks ai
        batch = rows[start:start + SCREEN_BATCH_SIZE]
        listing = "\n".join(
            f"{i}. {title} | {employer or '?'} | {salary or 'salary not listed'}"
            for i, (_, title, employer, salary) in enumerate(batch, 1)
        ) # adjusts the prompt a bit to save tokens (ids are too long it just numbers it)
        keep = set(ask(client, settings.claude_model, system, listing, SCREEN_TOOL)["keep"]) # ask which jobs to keep
        with conn: # insert the results
            for i, (job_id, *_) in enumerate(batch, 1):
                conn.execute(
                    "INSERT INTO job_ratings (job_id, stage, relevant, model, profile_version, rated_at) "
                    "VALUES (?, 'screen', ?, ?, ?, ?)",
                    (job_id, int(i in keep), settings.claude_model, version, now()),
                )
        print(f"  batch {start // SCREEN_BATCH_SIZE + 1}: kept {len(keep)} of {len(batch)}")

def fetch_ad_text(http: httpx.Client, url: str) -> str:
    """for a single job offer return the full text offer"""
    response = http.get(url)
    response.raise_for_status()
    parser = LexborHTMLParser(response.text)
    parser.strip_tags(["script", "style", "noscript", "svg"])
    text = clean(parser.body.text(separator=" ")) if parser.body else ""
    return text[:MAX_AD_CHARS]


def check_details(conn, client, settings, profile: str, version: str) -> None:
    rows = conn.execute("""
        SELECT j.job_id, j.title, j.employer, j.salary_text, j.url
        FROM jobs j
        JOIN job_ratings s ON s.job_id = j.job_id AND s.stage = 'screen' AND s.relevant = 1
        WHERE j.last_seen = (SELECT max(date) FROM scrape_days)
          AND j.job_id NOT IN (SELECT job_id FROM job_ratings WHERE stage = 'detail')
    """).fetchall() # get all relevant offers
    print(f"Reading {len(rows)} full listings")
    system = f"{DETAIL_INSTRUCTIONS}\n\n# Profile\n{profile}"

    # for each kept job look at the full listing and make a decision
    with httpx.Client(headers=HEADERS, timeout=30, follow_redirects=True) as http:
        for job_id, title, employer, salary, url in rows:
            try:
                ad_text = fetch_ad_text(http, url)
            except httpx.HTTPError as error:
                print(f"  could not open {url} ({error}), will try again tomorrow")
                continue
            prompt = (
                f"Title: {title}\nEmployer: {employer}\n"
                f"Salary on the card: {salary or 'not listed'}\n\nFull ad:\n{ad_text}"
            )
            result = ask(client, settings.claude_model, system, prompt, DETAIL_TOOL)
            with conn:
                conn.execute(
                    "INSERT INTO job_ratings (job_id, stage, relevant, score, reason, model, profile_version, rated_at) "
                    "VALUES (?, 'detail', ?, ?, ?, ?, ?, ?)",
                    (job_id, int(result["relevant"]), result["score"], result["reason"],
                     settings.claude_model, version, now()),
                )
            print(f"  {'YES' if result['relevant'] else 'no '} {result['score']:3d}  {title}")
            time.sleep(1)  # not to be flagged as a bot

# main puts it all together
def main() -> None:
    settings = Settings()
    profile = PROFILE_PATH.read_text(encoding="utf-8")
    version = hashlib.sha256(profile.encode("utf-8")).hexdigest()[:8]  # in case we edit the profile, or change the prompts later

    conn = sqlite3.connect(DB_PATH)
    conn.executescript(RATINGS_SCHEMA)
    client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
    screen(conn, client, settings, profile, version)
    check_details(conn, client, settings, profile, version)
    conn.close()


if __name__ == "__main__":
    main()