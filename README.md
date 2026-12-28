# ShadeTools Creator OS

A Windows desktop app that helps an influencer agency find creators, check where they are based, avoid duplicates and prepare outreach.

![Dashboard with sample data](UI_DASHBOARD_PREVIEW.png)

*The screenshot shows sample data.*

## Features

- Chat-style search brief that asks one question at a time
- Search across YouTube, Instagram, TikTok and Twitch
- Country checks that keep a creator's base separate from the search market
- Duplicate prevention and search history in SQLite
- "Needs review" and "Outreach ready" queues, so a person makes the final call
- Excel export

The app doesn't guess a creator's country, follower count or contact route. When the evidence is missing or conflicting, the record goes to review.

## Tech

Python, pywebview, SQLite, pandas, YouTube Data API, HTML/CSS/JavaScript, pytest

## Run it

1. Install Python 3.12 on Windows.
2. Run `pip install -r requirements.txt`.
3. Copy `env.example.txt` to `.env` and add your own YouTube API key.
4. Run `python start_app.py`.

## Tests

```bash
python -m pytest
```

The 71 tests cover country matching, duplicate blocking, search cancellation, API key redaction and Excel export.

## Privacy

This repository has no API keys, creator records or databases. Follow each platform's terms and local privacy rules when you use it.

Built by Omar Masharqa with AI assistance.
