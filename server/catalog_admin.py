"""Explicit catalog-only schema initialization: python -m server.catalog_admin init-db."""
import argparse


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['init-db'])
    parser.parse_args()
    from services.catalog.config import configured_store
    from services.catalog.store import CatalogStore
    from services.storage.memory import InMemoryRepository
    store = configured_store(InMemoryRepository())
    if not isinstance(store, CatalogStore):
        parser.error('CATALOG_ENABLED=true is required for explicit initialization.')
    try:
        store.init_db()
    except Exception:
        parser.exit(1, 'Catalog schema initialization failed. Check configuration and database access.\n')
    print('Catalog schema initialized.')


if __name__ == '__main__':
    main()
