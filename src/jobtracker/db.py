import json
import sqlite3
from pathlib import Path

DB_PATH = Path("data/jobs.db")
JSONL_DIR = Path("data/jobs")

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id          TEXT PRIMARY KEY,
    title       TEXT,
    url         TEXT,
    employer    TEXT,
    salary_text TEXT,
    salary_min  INTEGER,
    salary_max  INTEGER,
    first_seen  TEXT NOT NULL,  -- 'YYYY-MM-DD'
    last_seen   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sightings (
    job_id TEXT NOT NULL REFERENCES jobs(id),
    date   TEXT NOT NULL,
    PRIMARY KEY (job_id, date)
);
CREATE TABLE IF NOT EXISTS scrape_days (
    date      TEXT PRIMARY KEY,
    jobs_seen INTEGER NOT NULL
);
CREATE VIEW IF NOT EXISTS job_durations AS
SELECT
    jobs.*,
    julianday(last_seen) - julianday(first_seen) + 1 AS days_listed,
    -- gone = not seen on the last 2 scrape days
    last_seen < (SELECT date FROM scrape_days ORDER BY date DESC LIMIT 1 OFFSET 1) AS gone
FROM jobs;
"""

UPSERT_JOB = """
INSERT INTO jobs (id, title, url, employer, salary_text, salary_min, salary_max, first_seen, last_seen)
VALUES (:id, :title, :url, :employer, :salary_text, :salary_min, :salary_max, :day, :day)
ON CONFLICT(id) DO UPDATE SET
    title       = excluded.title,
    url         = excluded.url,
    employer    = excluded.employer,
    salary_text = excluded.salary_text,
    salary_min  = excluded.salary_min,
    salary_max  = excluded.salary_max,
    first_seen  = min(first_seen, excluded.first_seen),
    last_seen   = max(last_seen, excluded.last_seen)
"""


def load_day(conn: sqlite3.Connection, path: Path) -> int:
    """Load one day's JSONL file. The file name is the date: 2026-12-07.jsonl"""
    day = path.stem
    count = 0   
    with path.open(encoding="utf-8") as f:
        for line in f:
            job = json.loads(line)
            conn.execute(UPSERT_JOB, {**job, "day": day})
            conn.execute("INSERT OR IGNORE INTO sightings (job_id, date) VALUES (?, ?)", (job["id"], day))
            count += 1
    conn.execute("INSERT OR REPLACE INTO scrape_days (date, jobs_seen) VALUES (?, ?)", (day, count))
    return count


def main() -> None:
    conn = sqlite3.connect(DB_PATH)
    conn.executescript(SCHEMA)
    loaded = {row[0] for row in conn.execute("SELECT date FROM scrape_days")}

    for path in sorted(JSONL_DIR.glob("*.jsonl")):  # oldest first
        if path.stem in loaded:
            continue
        with conn:  # one transaction per day: all of it is saved, or none
            count = load_day(conn, path)
        print(f"Loaded {path.name}: {count} jobs")

    conn.close()


if __name__ == "__main__":
    main()