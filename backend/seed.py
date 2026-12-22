"""Rebuild the database from data/, with: uv run -m backend.seed

It seeds the Postgres database in DATABASE_URL when that is set, as with
`npm run seed`, and the SQLite file otherwise.
"""

from backend.database import SCHEMA, database_path, engine, seed


def main() -> None:
    """Rebuild the database and say what it holds."""
    counts = seed()
    url = engine().url
    if url.get_backend_name() == "sqlite":
        name = database_path().name
    else:
        name = f"the {SCHEMA} schema at {url.host}"
    print(
        f"Seeded {counts['claims']} claims, {counts['policies']} policies, "
        f"{counts['customers']} customers and {counts['handlers']} handlers "
        f"into {name}"
    )


if __name__ == "__main__":
    main()
