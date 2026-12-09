# VoyageMind - Karnataka Trip Planner (Flask + MySQL/Postgres + Gemini AI)

Explore all 31 Karnataka districts, save favourite places, plan trips with a stay budget,
and let **Google Gemini AI** write your itinerary or answer travel questions.

## Features
- Register / login (phone + password, hashed), profile update
- 31 districts x 10 attractions, photos (Wikipedia/Wikimedia), Google Maps links
- Sample homestays, food suggestions and budget calculator
- **AI itinerary** (Plan a Trip -> "Auto-Generate AI Itinerary") with traveller type, trip style and interests
- **Ask AI chat** (floating button) - Karnataka travel assistant powered by Gemini
- Favourites, saved itineraries (with delete)
- `/api/health` page to check database + AI setup on the live site

## Run on your PC
1. Install Python 3.10+ and MySQL.
2. Copy `.env.example` to `.env` and fill in your values.
3. `python -m venv .venv` then `.venv\Scripts\activate` (Windows)
4. `pip install -r requirements.txt`
5. `python app.py` and open http://127.0.0.1:5000  (tables are created automatically)

## Deploy on Vercel (works for everyone)
Vercel cannot reach `localhost`, so the live site needs an online database. The app uses
**MySQL on your PC** and **free Postgres online** (it switches automatically when `DATABASE_URL` exists).

1. Vercel dashboard -> your project -> **Storage** -> **Create / Connect Database** -> **Neon** (Postgres) -> Free plan -> Connect to project.
   Vercel adds `DATABASE_URL` for you.
2. Project -> Settings -> Environment Variables, add: `SECRET_KEY` (long random text), `GEMINI_API_KEY`, `FLASK_ENV` = `production`.
3. Deployments -> latest -> **Redeploy**.
4. Open `https://<your-site>.vercel.app/api/health` - it must show `"database": "connected"`.

## Notes
- Gemini model: `gemini-2.0-flash` was shut down by Google on 1 June 2026, so the app uses
  `gemini-3.8-flash` and falls back to `gemini-2.5-flash-lite`. Change it with `GEMINI_MODEL`.
- Wrong photo? Paste a direct image link into `PLACE_IMAGES` near the bottom of `templates/index.html`.
- Stay prices and food costs are sample values for budgeting, not live rates.
- `docs/` holds the project presentation (not uploaded to GitHub).
"# VoyageMind" 
