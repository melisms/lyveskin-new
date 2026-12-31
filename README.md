# Lyveskin

**AI-powered skincare ingredient analysis platform.**

Lyveskin helps users understand what is in their skincare products. Search for a product, compare ingredients across products, save personalized routines, and get an AI-generated safety assessment for every ingredient.

<p align="center">
  <a href="https://lyveskin.onrender.com" style="text-decoration:none;">
    <picture>
      <source media="(prefers-color-scheme: dark)"
      srcset="https://img.shields.io/badge/Live_Demo-LyveSkin-2ECC71?style=flat&labelColor=131A25&logo=render&logoColor=white">
      <img src="https://img.shields.io/badge/Live_Demo-LyveSkin-2ECC71?style=flat&labelColor=FFFFFF&color=2ECC71&logo=render&logoColor=black" alt="Live Demo">
    </picture>
  </a>
  <a href="https://stats.uptimerobot.com/S4MqkRKdPB?utm_source=status_badge&utm_medium=referral" target="_blank" rel="noopener">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="https://badge.uptimerobot.com/psp/b0a85f3e928573702d66c5606cebe9b2.svg?style=logo&theme=dark">
      <img src="https://badge.uptimerobot.com/psp/b0a85f3e928573702d66c5606cebe9b2.svg?style=logo&theme=light" alt="LyveSkin">
    </picture>
  </a>
</p>

---

## Table of Contents

- [Features](#features)
- [How the AI Analysis Works](#how-the-ai-analysis-works)
- [Architecture](#architecture)
- [Tech Stack](#tech-stack)
- [Getting Started](#getting-started)
- [Environment Variables](#environment-variables)
- [Running with Docker](#running-with-docker)
- [Deployment](#deployment)
- [Future Improvements](#future-improvements)
- [Authors](#authors)

---

## Features

- **Product search:** find skincare products and view their ingredient lists
- **Ingredient comparison:** compare ingredients across products side by side
- **Personalized routines:** save and manage your own skincare routines
- **Community forum:** create, edit, and delete posts and comment on them (login required; only the author can edit or delete a post), with cached, paginated post listings
- **AI ingredient safety analysis:** every ingredient is classified as **Risky**, **Neutral**, or **Safe**, with a short explanatory note
- **Reliable AI responses:** automatic fallback between models if one fails
- **Configurable AI request controls:** limits for requests per minute and per day, retries, request timeout, and concurrent requests

---

## How the AI Analysis Works

Each ingredient is analyzed with a prompt-based LLM pipeline and returned as structured JSON:

```json
{
  "safety": "Neutral",
  "note": "Short explanation of why the ingredient received this rating."
}
```

*(Example format. The values shown are illustrative.)*

The response is parsed and validated before it is displayed, so malformed model output never reaches the user interface.

### Fallback chain

To keep analysis available when a model is slow or unavailable, requests pass through three tiers:

1. **Gemini API:** `gemini-3.8-flash` (primary model)
2. **GitHub Actions worker:** task-queue fallback. AI tasks that cannot be completed immediately are queued, and a scheduled GitHub Actions workflow processes them in the background (see [Background AI Worker](#background-ai-worker))
3. **Mistral via Ollama (Docker):** self-hosted last-resort model

---

## Architecture

```
                    +------------------+
                    |   Django Web UI  |
                    +--------+---------+
                             |
                    +--------v---------+
                    |  Django Backend  |
                    +--+------+------+-+
                       |      |      |
        +--------------+      |      +----------------+
        |                     |                       |
+-------v----------+  +-------v-------+   +-----------v-------------+
| PostgreSQL (Neon)|  |     Redis     |   |   Ingredient Analysis   |
| products,        |  |               |   |   1. Gemini             |
| routines,        |  +---------------+   |   2. GitHub Actions     |
| ingredients      |                      |   3. Ollama (Mistral)   |
+------------------+                      +-------------------------+
```

---

## Tech Stack

| Category | Technology |
|---|---|
| Language | Python 3.12 |
| Framework | Django |
| Database | PostgreSQL (Neon) |
| Cache / Queue | Redis |
| AI / LLM | Gemini API, Mistral served with Ollama |
| Fallback automation | GitHub Actions |
| Media storage | Cloudinary |
| Email | SendGrid, MailerSend |
| Containerization | Docker, Docker Compose |
| Web server | Nginx |
| Deployment | Render |

---

## Getting Started

### Prerequisites

- Python 3.12
- PostgreSQL database (or a Neon connection string)
- Redis instance
- Gemini API key
- Docker (for the local Ollama fallback)

### Installation

```bash
git clone https://github.com/melisms/lyveskin-new.git
cd lyveskin-new

python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate

pip install -r requirements.txt

python manage.py migrate
python manage.py runserver
```

The app runs at `http://localhost:8000`.

---

## Environment Variables

Create a `.env` file in the project root.

| Variable | Purpose |
|---|---|
| `DJANGO_SECRET_KEY` | Django secret key |
| `DEBUG` | Debug mode (`False` in production) |
| `DATABASE_URL` | PostgreSQL connection string (Neon) |
| `LOCAL_DB_NAME`, `LOCAL_DB_USER`, `LOCAL_DB_HOST`, `LOCAL_DB_PORT` | Local database settings for development |
| `REDIS_URL` | Redis connection string |
| `CSRF_TRUSTED_ORIGINS` | Trusted origins for CSRF protection |
| `CLOUDINARY_URL` | Cloudinary media storage |
| `AI_PROVIDER` | Which AI provider to use |
| `LLM_MODEL` | Primary model name (Gemini) |
| `LLM_API_KEY` | API key for the primary model |
| `OLLAMA_MODEL` | Fallback model name served by Ollama |
| `OLLAMA_API_URL` | URL of the Ollama service |
| `AI_RPM_LIMIT` | Maximum AI requests per minute |
| `AI_RPD_LIMIT` | Maximum AI requests per day |
| `AI_MAX_RETRIES` | Maximum retries for a failed AI request |
| `AI_REQUEST_TIMEOUT` | Timeout for each AI request |
| `AI_MAX_CONCURRENT_REQUESTS` | Maximum simultaneous AI requests |
| `SENDGRID_API_KEY` | SendGrid email delivery |
| `MAILERSEND_SMTP_KEY`, `MAILERSEND_API_TOKEN` | MailerSend email delivery |
| `OUTLOOK_APP_PASSWORD` | Outlook SMTP app password |

> Never commit real keys, passwords, or connection strings to the repository. Keep `.env` in `.gitignore`.

---

## Running with Docker

```bash
docker compose up --build
```

This starts four services:

| Service | Image | Role |
|---|---|---|
| `app` | Built from the project `Dockerfile` | Django application (port 8000 inside the Docker network, configured from `.env`) |
| `redis` | `redis:7` | Redis |
| `nginx` | `nginx:latest` | Reverse proxy on port 80, serves static and media files using `nginx/nginx.conf` |
| `ollama` | `ollama/ollama` | Local LLM server on port 11434, used as the last-resort fallback model |

Static files, media files, and downloaded Ollama models are stored in named Docker volumes (`static_volume`, `media_volume`, `ollama-data`), so they persist between restarts. The PostgreSQL database is not part of the compose file. It uses the external Neon database set in `DATABASE_URL`.

### First-time setup

1. Set `OLLAMA_API_URL=http://ollama:11434` in `.env` so the app can reach the Ollama container.
2. Start the stack with `docker compose up --build`.
3. Pull the fallback model into the Ollama container (use the model name from `OLLAMA_MODEL`, for example `mistral`):

```bash
docker compose exec ollama ollama pull mistral
```

The app is then available at `http://localhost`.

---

## Deployment

The application is deployed on **Render**, with its PostgreSQL database hosted on **Neon**.

Live demo: https://lyveskin.onrender.com

---

## Background AI Worker

Queued AI ingredient tasks are processed by a GitHub Actions workflow (`AI Ingredient Worker`).

- **Schedule:** runs every 5 minutes, and can also be started manually (`workflow_dispatch`)
- **Command:** `python manage.py run_ai_worker --drain --max-runtime 480` processes pending tasks for up to 8 minutes per run
- **Safety:** only one run is active at a time (`concurrency` group), and each run has a 10-minute timeout, so runs never overlap
- **Permissions:** read-only access to the repository contents

Add these as **GitHub Actions secrets** in the repository settings:

| Secret | Passed to the worker as |
|---|---|
| `DATABASE_URL` | `DATABASE_URL` |
| `AI_PROVIDER` | `AI_PROVIDER` |
| `GEMINI_MODEL` | `LLM_MODEL` |
| `GEMINI_API_KEY` | `LLM_API_KEY` |
| `SECRET_KEY` | `DJANGO_SECRET_KEY` |
| `SENDGRID_API_KEY` | `SENDGRID_API_KEY` |
| `REDIS_URL` | `REDIS_URL` |

---

## Future Improvements

- Design enhancements

---

## Authors

**Melisa Muslu**
[GitHub](https://github.com/melisms) | [LinkedIn](https://www.linkedin.com/in/melisa-muslu-051a59228)

**Tuğçe Muş**
[GitHub](https://github.com/tugcemus) | [LinkedIn](https://www.linkedin.com/in/tuğçe-muş-3aab59329)

**Aslı Ceren Doğan**
[GitHub](https://github.com/aslicdgn) | [LinkedIn](https://www.linkedin.com/in/aslı-ceren-d-01b7342a0/)