-- Only executed by the PostgreSQL image on an empty development volume.
\getenv app_password ZHIXU_DB_PASSWORD
CREATE ROLE zhixu LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'app_password';
GRANT CONNECT ON DATABASE zhixu_local TO zhixu;
GRANT USAGE, CREATE ON SCHEMA public TO zhixu;
