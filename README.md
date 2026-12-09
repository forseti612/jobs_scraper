
<div id="header" align="center">
  <h1>Scraper of jobs.cz</h1>
</div>

The following scripts scrape and save job offers from jobs.cz. AI decides on jobs relevant ot the use and sends an email update with new job offers. It is intended to be run daily, I have it running on a Linux server rented from AWS. <br>

init.py runs the following: <br>

1) scraper.py - scrapes all job offers at jobs.cz (currently set to Prague only) and saves them into a json object under the current date <br>
2) db.py - uploads the json data into a relational databse (see below) <br>
3) classify.py - an ai model (it sends a prompt via an api, uses Anthropic) decides which offer is relevant based on desription in profile.md, first a shortlist is created based on listing headings, then all the shortlisted jobs are opened (the page with more details) and the ai scores each job offer 0-100 based on relevancy <br>
4) notify.py - an email is sent with new offers ai deems relevant for the user, ordered based on the score <br> <br>

Following variables need to be defined (I use .env file, one setting per line, e.g. "NAME=value", same folder level as profile.md): <br> <br>
ANTHROPIC_API_KEY - api key for ai agent with prepaid tokens <br>
SMTP_USER - email address sending the email <br>
SMTP_PASSWORD - application password (differs from classical password) <br>
EMAIL_TO - email address receiving the email <br> <br>

Entity-relationship diagram of the database (lives in AWS, but the script automatically creates it on the first run): <br>

<p align="center">
  <img src="docs/images/jobtracker_erd.png" alt="Database schema (ERD)" width="700">
</p>

<div id="header" align="center">
  <h2>Tables in detail:</h2>
</div>
SCRAPE_DAYS - summary info from each day, and how many jobs were found <br>
SIGHTINGS - all the jobs available given date, layout represents whether they were scraped using the old/new layout <br>
JOBS - each unique jobs through whole history is recorded, with additional details like pay (if included), first sighting date and last sighting date (if its no longer listed nothing is updated for the job in question and the last sighting date remains for good) <br>
JOB_RATINGS - rating of the jobs by ai, first stage whether it should be checked further, second stage in detail - decides whether it is relevant and provides a score <br>
JOB_DURATIONS - for each job records how many days it was listed for and whether it is still listed or not (defined as last_seen < (SELECT date FROM scrape_days ORDER BY date DESC LIMIT 1 OFFSET 1) AS gone) -- just in case two days gone, it is still not hundred percent reliable I think, could be changed to one later <br> <br>

The tables are updated daily after each scrape. <br>

<div id="header" align="center">
  <h2>To do:</h2>
</div>

Location hard coded as Prague - this could be a variable <br>

Občas se načte nový design jobsu občas starý (v AWS to rn není z nějakého důvodu konzistentní), I když se scrapnou oba (implementovan fall back skrz try catch na stary design), identické pracovní nabídky nemají stejné idčko což děla problémy v databázi (duplicita ale pod jiným idčkem, bude potřeba nějak napárovat) <br>

Asi celkově double checknout ty idčka z jobsu, aby nebyly reusovany časem a možna dělat radši vlastní <br>

layout could be moved from SIGHTINGS table to SCRAPE_DAYS table (every day is old or new design - or is it, can each page have different design - now it works even if it does probably better?) <br>

shortlist jobu je až moc konzervativní, spotřebuje moc tokenu <br>
