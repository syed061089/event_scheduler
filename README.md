# Event Scheduling Backend (Django + DRF)

This repository contains a backend service for an Event Scheduling application (calendar-like).

Quick start (development, Windows PowerShell):

```powershell
python -m venv .venv;
.\.venv\Scripts\activate;
pip install -r requirements.txt;
# NOTE: This project is configured to use MySQL locally. Ensure MySQL is running
# and the `event_management` database exists (see "Local MySQL setup" below).
python event_management_project/manage.py migrate;
python event_management_project/manage.py runserver
```

Notes:
- The project requires MySQL for both development and production. Follow the
	"Local MySQL setup (optional)" section below to run MySQL locally (native
	install or Docker) and create the `event_management` database before running
	migrations.
- See `docs/` for architecture, implementation phases, and design notes.

Local MySQL setup (optional)
----------------------------
If you want to run the project against MySQL locally (recommended to mirror production), follow these steps. Commands below are for Windows PowerShell.

1) Install or run MySQL

- Install MySQL Server natively (download from dev.mysql.com) or use Docker:

```powershell
# run MySQL in Docker (example)
docker run --name mysql -e MYSQL_ROOT_PASSWORD=root -p 3306:3306 -d mysql:8.0
```

2) Create the database

Use the MySQL client to create the database and set proper charset/collation:

```powershell
# if mysql client is available locally
mysql -u root -p -e "CREATE DATABASE IF NOT EXISTS event_management CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"

# or via Docker container
docker exec -i mysql mysql -u root -proot -e "CREATE DATABASE IF NOT EXISTS event_management CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"
```

3) Configure environment (optional)

You can export environment variables in PowerShell instead of editing `settings.py` directly:

```powershell
$env:DB_NAME='event_management'
$env:DB_USER='root'
$env:DB_PASSWORD='root'
$env:DB_HOST='127.0.0.1'
$env:DB_PORT='3306'
```

If your `settings.py` doesn't read env vars, open `event_management_project/event_management_project/settings.py` and update the `DATABASES` section with the above values.

4) Install Python MySQL driver

On Windows, `mysqlclient` may require build tools. If it fails to install, use `PyMySQL` as a fallback:

```powershell
pip install mysqlclient
# if mysqlclient fails to build:
pip install PyMySQL
```

If you use `PyMySQL`, add this near the top of `event_management_project/manage.py` or `settings.py` (before Django imports):

```python
import pymysql
pymysql.install_as_MySQLdb()
```

5) Run migrations, create admin, start server

```powershell
# install Python deps
pip install -r requirements.txt

# run migrations
python event_management_project/manage.py migrate

# create a superuser for the admin site
python event_management_project/manage.py createsuperuser

# start the development server
python event_management_project/manage.py runserver
```

If you also want to use Celery + Redis for background precompute tasks, set the `CELERY_BROKER_URL` and start a worker (see below).

Running with Redis and Celery (optional)
--------------------------------------
To enable full background precompute and cache invalidation you'll need Redis and Celery.

Start Redis locally with Docker (example):

```powershell
# start Redis container
docker run -p 6379:6379 -d --name redis redis:7
```

Set broker URL and start a worker:

```powershell
$env:CELERY_BROKER_URL = 'redis://localhost:6379/0'
# in project root
celery -A event_management_project worker -l info
```

Enable Redis cache (optional):

```powershell
$env:USE_REDIS_CACHE = '1'
$env:REDIS_URL = 'redis://localhost:6379/1'
```

Metrics
-------
Prometheus metrics are exposed at `/metrics/` by default when running the Django server. Configure Prometheus to scrape that endpoint.

API documentation (OpenAPI / Swagger)
-----------------------------------
The project exposes OpenAPI schema and interactive documentation when running the development server.

- Swagger UI (interactive): http://127.0.0.1:8000/api/docs/
- Redoc (alternative UI):    http://127.0.0.1:8000/api/redoc

Tip: The project also redirects the site root (`/`) to the Swagger UI so visiting http://127.0.0.1:8000/ opens the API docs in your browser.

Batch precompute management command
----------------------------------
A management command `precompute_batch` is provided to enqueue batch precompute tasks for events updated in the last N days. Usage:

```powershell
python event_management_project/manage.py precompute_batch --days 7 --chunk-size 50
```

This will find events updated in the last 7 days and enqueue batched Celery tasks to precompute occurrences.
