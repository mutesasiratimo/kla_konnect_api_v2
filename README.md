# Kla Konnect Incident Reporting Platform API (v2)

This is a revised/modernized FastAPI implementation of the **Kla Konnect Incident Reporting Platform**, inspired by the original `kcca_dmmp_api`. It is meant to manage:

- Registration of automobiles operating in the city
- Riders and owners
- Trip and wallet management
- Transport types, stages and tariffs

The legacy API surface (users, riders, owners, automobiles, locations, trips, wallet, etc.) will be reintroduced gradually in a cleaner, modular structure.

## Quick start

1. **Create and activate a virtualenv**

```bash
cd dmmp_api_v2
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate
```

2. **Install dependencies**

```bash
pip install --upgrade pip
pip install -r requirements.txt
```

3. **Run the API**

```bash
uvicorn app.main:app --reload
```

The API will be available at `http://127.0.0.1:8000`. All application routes are under the `/api/v2` prefix. Interactive documentation is under `/docs` (Swagger UI) and `/redoc`.

## Configuration

Configuration is handled via environment variables (see `app/core/config.py`):

- `PROJECT_NAME` – API title (defaults to "Kla Konnect Incident Reporting Platform API v2")
- `API_PREFIX` – Main API prefix (defaults to `/api/v2`)
- `DATABASE_URL` – Database connection string
- Mail and auth-related settings (e.g. `MAIL_USERNAME`, `JWT_SECRET_KEY`) will be added as the corresponding features are ported.

Create a `.env` file at the project root if you prefer file-based configuration.

## Next steps

- Recreate key domains from the legacy API (users, riders, owners, automobiles, etc.) as separate routers under `app/api/v1/endpoints/`.
- Reimplement business logic and persistence behind each endpoint, guided by the legacy OpenAPI specification you provided.
- Add tests and CI once the first set of endpoints is stable.

