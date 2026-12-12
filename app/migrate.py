"""python -m app.migrate  (also runs automatically at startup)"""
import pathlib
from app import db
from app.config import ROOT

def main():
    db.script("CREATE TABLE IF NOT EXISTS schema_migrations (name text PRIMARY KEY)")
    done = {r["name"] for r in db.q("SELECT name FROM schema_migrations")}
    for f in sorted(pathlib.Path(ROOT, "db", "migrations").glob("*.sql")):
        if f.name not in done:
            db.script(f.read_text())
            db.q("INSERT INTO schema_migrations (name) VALUES (%s)", (f.name,))
            print("applied", f.name)
    print("database ready", "(PostgreSQL)" if db.USE_PG else "(SQLite)")

if __name__ == "__main__":
    main()
