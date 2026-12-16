"""Explicit catalog administration.

  python -m server.catalog_admin init-db   create missing catalog_* tables (idempotent)
  python -m server.catalog_admin enrich    (re)compute text analytics for every
                                           imported question (idempotent backfill)
"""
import argparse


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('command', choices=['init-db', 'enrich'])
    args = parser.parse_args()
    from services.catalog.config import configured_store
    from services.catalog.store import CatalogStore
    from services.storage.memory import InMemoryRepository
    store = configured_store(InMemoryRepository())
    if not isinstance(store, CatalogStore):
        parser.error(f'CATALOG_ENABLED=true is required for {args.command}.')
    if args.command == 'init-db':
        try:
            store.init_db()
        except Exception:
            parser.exit(1, 'Catalog schema initialization failed. Check configuration and database access.\n')
        print('Catalog schema initialized.')
        return
    try:
        summary = store.enrich()
    except Exception as error:
        parser.exit(1, f'Catalog enrichment failed ({type(error).__name__}). Run init-db first.\n')
    print(f"Catalog text analytics: {summary['questions']} questions, {summary['updated']} updated "
          f"({summary['version']}).")


if __name__ == '__main__':
    main()
