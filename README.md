# HRIS

## First run
1. Copy `.env.example` to `.env` and change the two `change-me` values.
2. Start the database and build:

       docker compose up --build --watch      (leave this window open; use a second one below)

3. Create the tables and the platform site:

       docker compose exec web python manage.py migrate_schemas --shared
       docker compose exec web python manage.py create_tenant --schema_name=public --name=Platform --domain-domain=localhost --domain-is_primary=True
       docker compose exec web python manage.py create_tenant_superuser --schema=public

4. Create a test client:

       docker compose exec web python manage.py create_tenant --schema_name=acme --name=Acme --domain-domain=acme.localhost --domain-is_primary=True
       docker compose exec web python manage.py create_tenant_superuser --schema=acme

Platform admin: http://localhost:8000/admin/
Client admin: http://acme.localhost:8000/admin/
(If `acme.localhost` does not open, add it to your hosts file as 127.0.0.1.)

## The app (employee self-service)
Each client has one address for the app: http://acme.localhost:5173/

To try it with two demo people (development only):

    docker compose exec web python manage.py seed_demo --schema acme

Sign in as `demo.staff` in one window and `demo.boss` in a private window. They must be
separate, because one browser holds one session per address. That includes the admin on port 8000.

## Checks
    docker compose exec web pytest
    docker compose exec web lint-imports
    docker compose exec frontend npm run typecheck

## Know before you build on it
- A Django **superuser bypasses every permission**. Use it for development and platform staff only.
- No screen yet for HR to decide appeals or to allow a negative balance.
- No notifications or reminders, and approval deadlines are not processed on a schedule.
- No document upload.
- The Docker setup is for development, not production.
