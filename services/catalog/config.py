"""Explicit catalog configuration; constructing a store never creates tables."""
import os

from services.catalog.validation import require


def configured_store(native):
    if os.getenv('CATALOG_ENABLED', 'false').lower() != 'true':
        return native
    from services.catalog.store import CatalogStore
    require(len(os.getenv('CATALOG_API_KEY', '')) >= 32, 'CATALOG_API_KEY must contain at least 32 characters.')
    require(bool(os.getenv('CATALOG_DATABASE_URL')), 'CATALOG_DATABASE_URL is required.')
    require(bool(os.getenv('CATALOG_ENVIRONMENT')), 'CATALOG_ENVIRONMENT is required.')
    return CatalogStore(os.environ['CATALOG_DATABASE_URL'], os.environ['CATALOG_ENVIRONMENT'], native)
