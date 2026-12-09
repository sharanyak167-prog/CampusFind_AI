# CampusFind AI — Intelligent Campus Lost and Found Management System

A centralized web-based platform for reporting, matching, verifying, and recovering misplaced belongings within a college campus.

## Tech Stack
- **Backend:** Python, FastAPI, SQLAlchemy
- **Database:** MySQL 8.0 (`schema.sql` included; SQLite fallback supported for quick local development)
- **AI & Matching:**
  - **NLP:** Sentence Transformers (`all-MiniLM-L6-v2`) + Cosine Similarity
  - **Computer Vision:** Pretrained CLIP (`openai/clip-vit-base-patch32`) + Cosine Similarity
  - **Context Matching:** Campus Location-Based Matching + Date/Time Proximity
- **Frontend:** HTML5, CSS3, Vanilla JavaScript

## Project Structure
- `app/main.py` — FastAPI application, REST APIs, and static frontend serving
- `app/ai_engine.py` — Hybrid NLP, CLIP Vision, Location, and Date similarity engine
- `app/matching_service.py` — Automated match discovery, ranking, and notifications
- `app/models.py` & `app/schemas.py` — ORM models and Pydantic schemas
- `app/static/` — Web UI (`index.html`, `styles.css`, `app.js`)
- `schema.sql` — MySQL database schema
- `tests/test_app.py` — End-to-end API and workflow tests

## Quick Start
1. Activate the virtual environment:
   ```powershell
   .\.venv\Scripts\Activate.ps1
   ```
2. (Optional) Configure MySQL in `.env` (copy from `.env.example`):
   ```env
   DATABASE_URL=mysql+pymysql://root:your_password@localhost:3306/campusfind_ai
   ```
   And run `schema.sql` in MySQL to create the database. If `.env` is omitted, SQLite (`campusfind_ai.db`) is used automatically.
3. Start the server:
   ```powershell
   uvicorn app.main:app --reload --port 8000
   ```
4. Open `http://127.0.0.1:8000` in your browser.
5. Run tests:
   ```powershell
   pytest -v
   ```

## Default Demo Accounts
The following accounts are automatically seeded on first startup when the database is empty:

| Role | Name | Email | USN / ID | Password |
| :--- | :--- | :--- | :--- | :--- |
| Student (Owner) | Sharanya K | `sharanya@campus.edu` | `4SO24CB050` | `campus123` |
| Student (Finder) | Sheik Emad Hussain | `emad@campus.edu` | `4SO24CB051` | `campus123` |
| Admin | Campus Security Desk | `admin@campus.edu` | `ADMIN001` | `admin123` |

