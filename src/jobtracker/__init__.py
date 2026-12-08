from datetime import datetime

def main() -> None:
    """Daily job: scrape jobs.cz, then load the results into the database."""
    from jobtracker import classify, db, notify, scraper

    print(f"=== Run started {datetime.now():%Y-%m-%d %H:%M} ===")
    scraper.main()
    db.main()
    classify.main()
    notify.main()
    print(f"=== Run finished {datetime.now():%Y-%m-%d %H:%M} ===")