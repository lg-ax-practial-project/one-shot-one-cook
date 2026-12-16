"""Development DB settings from the individual DB_* variables (v3 TASK 0).

The Backend runtime reads DATABASE_URL only. On a development PC that reaches AWS RDS through a local
tunnel, backend/.env may hold only DB_HOST/DB_PORT/DB_NAME/DB_USER/DB_PASSWORD and DB_SSLMODE. The
Playground and the evaluation scripts then build one libpq connection string from those, so every path
(recommendation, text recognition, appliances, planning) reaches the same database with the same TLS
mode. Nothing here prints, logs or stores the result. Dependency-free (no psycopg import).
"""
import os

PARTS = ('DB_HOST', 'DB_NAME', 'DB_USER', 'DB_PASSWORD')
SSL_MODES = {'disable', 'allow', 'prefer', 'require', 'verify-ca', 'verify-full'}


def _quote(value):
    return "'" + str(value).replace('\\', '\\\\').replace("'", "\\'") + "'"


def sslmode(env=None):
    """DB_SSLMODE when it is a libpq mode, else None (libpq default). An unknown value is refused."""
    value = ((os.environ if env is None else env).get('DB_SSLMODE') or '').strip()
    if value and value not in SSL_MODES:
        raise ValueError('DB_SSLMODE_INVALID')
    return value or None


def conninfo_from_parts(env=None):
    """libpq keyword connection string from DB_*; None when a required part is missing."""
    env = os.environ if env is None else env
    if not all((env.get(key) or '').strip() for key in PARTS):
        return None
    fields = {'host': env['DB_HOST'].strip(), 'port': (env.get('DB_PORT') or '5432').strip(),
              'dbname': env['DB_NAME'].strip(), 'user': env['DB_USER'].strip(), 'password': env['DB_PASSWORD'],
              'sslmode': sslmode(env)}
    return ' '.join(f'{key}={_quote(value)}' for key, value in fields.items() if value is not None)


def fill_database_url(env=None):
    """Set DATABASE_URL from DB_* only when it is empty. Returns 'DATABASE_URL', 'DB_PARTS' or None."""
    env = os.environ if env is None else env
    if (env.get('DATABASE_URL') or '').strip():
        return 'DATABASE_URL'
    value = conninfo_from_parts(env)
    if value is None:
        return None
    env['DATABASE_URL'] = value
    return 'DB_PARTS'
