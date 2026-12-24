# HRIS: Foundation

## First run
1. Copy `.env.example` to `.env` and change the two `change-me` values.
2. Start the database and build:

       docker compose up -d --build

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

## Checks
    docker compose exec web pytest
    docker compose exec web lint-imports

## Know before you build on it
- A Django **superuser bypasses every permission**. Use it for development and platform staff only.
  A client's Tenant Admin must not be one, or the approved permission matrix means nothing.
- `must_change_password` is stored but **not yet enforced**. That comes with the login screens.
- Not yet built: Core tables, roles, audit log, API, React.
- The Docker setup is for development, not production.
