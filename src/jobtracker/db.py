import json
import sqlite3
from pathlib import Path

# script uploades the json object into a relational database

DB_PATH = Path("data/jobs.db")
JSONL_DIR = Path("data/jobs")

# this creates the database objects on the first run (skipped if already exists)
SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    job_id          TEXT PRIMARY KEY,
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
    job_id TEXT NOT NULL REFERENCES jobs(job_id),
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

# updates the tables after each new scrape (the excluded part may not be hundred percent safe like this, it just overwrites)
UPSERT_JOB = """
INSERT INTO jobs (job_id, title, url, employer, salary_text, salary_min, salary_max, first_seen, last_seen)
VALUES (:id, :title, :url, :employer, :salary_text, :salary_min, :salary_max, :day, :day)
ON CONFLICT(job_id) DO UPDATE SET
    title       = excluded.title,
    url         = excluded.url,
    employer    = excluded.employer,
    salary_text = excluded.salary_text,
    salary_min  = excluded.salary_min,
    salary_max  = excluded.salary_max,
    first_seen  = min(first_seen, excluded.first_seen),
    last_seen   = max(last_seen, excluded.last_seen)
"""

# inserts the json object into database objects (logic)
def load_day(conn: sqlite3.Connection, path: Path) -> int:
    """Load one day's JSONL file. The file name is the date, e.g. 2026-12-07.jsonl"""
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

# executes the above logic
def main() -> None:
    conn = sqlite3.connect(DB_PATH)
    conn.executescript(SCHEMA)
    loaded = {row[0] for row in conn.execute("SELECT date FROM scrape_days")} # checks what dates are already in the database and loads thos which are not there (safer this way if we want to start with multiple already saved but not loaded files, if it runs each day it just loads the new one)

    for path in sorted(JSONL_DIR.glob("*.jsonl")):  # oldest first if there are multiple
        if path.stem in loaded:
            continue
        with conn:
            count = load_day(conn, path)
        print(f"Loaded {path.name}: {count} jobs")

    conn.close()


if __name__ == "__main__":
    main()