"""Private catalog routes, disabled by default and independent of human auth."""
import hmac
import os

import logging

from fastapi import APIRouter, BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from services.catalog.validation import CatalogError, MAX_BODY, parse, require


class CatalogBodyLimit:
    """Bound actual streamed bytes, including requests without Content-Length."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http' or not scope['path'].startswith('/internal/catalog'):
            return await self.app(scope, receive, send)
        buffered, size = [], 0
        while True:
            message = await receive()
            if message['type'] == 'http.disconnect':
                return
            size += len(message.get('body', b''))
            if size > MAX_BODY:
                return await JSONResponse({'detail': 'Catalog request exceeds limit.'}, status_code=413)(scope, receive, send)
            buffered.append(message)
            if not message.get('more_body', False):
                break

        async def replay():
            return buffered.pop(0) if buffered else await receive()

        return await self.app(scope, replay, send)


log = logging.getLogger('sprintlab.catalog')


def enrich_quietly(store):
    try:
        log.info('catalog text analytics | %s', store.enrich())
    except Exception as error:
        log.error('catalog text analytics failed (%s); run python -m server.catalog_admin enrich',
                  type(error).__name__)


def catalog_router(store_provider, enabled=None, api_key=None):
    router = APIRouter(prefix='/internal/catalog', include_in_schema=False)

    def authorize(request):
        active = enabled if enabled is not None else os.getenv('CATALOG_ENABLED', 'false').lower() == 'true'
        key = api_key if api_key is not None else os.getenv('CATALOG_API_KEY', '')
        if not active:
            raise HTTPException(404, 'Catalog publication is disabled.')
        if len(key) < 32:
            raise HTTPException(503, 'Catalog publication is not configured.')
        supplied = request.headers.get('X-Catalog-Key', '')
        if not hmac.compare_digest(supplied.encode('utf-8'), key.encode('utf-8')):
            raise HTTPException(401, 'Catalog authentication required.')
        store = store_provider()
        if store is None:
            raise HTTPException(503, 'Catalog storage is unavailable.')
        return store

    async def body(request):
        try:
            return parse((await request.body()).decode('utf-8'), MAX_BODY)
        except UnicodeDecodeError:
            raise CatalogError('Expected UTF-8 JSON.') from None

    def invoke(operation):
        try:
            return operation()
        except CatalogError as exc:
            raise HTTPException(exc.status, str(exc)) from None

    @router.post('/releases')
    async def create(request: Request):
        store = authorize(request)
        value = await body(request)
        return invoke(lambda: store.create(value.get('manifestJson'), value.get('manifestSha256')))

    @router.put('/releases/{publication_id}/chunks/{index}')
    async def chunk(publication_id: str, index: int, request: Request):
        store = authorize(request)
        value = await body(request)
        return invoke(lambda: store.chunk(publication_id, index, value.get('chunkJson'), value.get('chunkSha256')))

    @router.post('/releases/{publication_id}/finalize')
    async def finalize(publication_id: str, request: Request, background: BackgroundTasks):
        store = authorize(request)
        require(not await request.body(), 'Finalize requires an empty body.')
        receipt = invoke(lambda: store.finalize(publication_id))
        if receipt.get('status') == 'ready':
            # text analytics for the language diagnosis, after the commit and
            # after the response; a failure leaves the release ready and is
            # repaired by `python -m server.catalog_admin enrich`
            background.add_task(enrich_quietly, store)
        return receipt

    @router.get('/releases/{publication_id}')
    def status(publication_id: str, request: Request):
        store = authorize(request)
        return invoke(lambda: store.status(publication_id))

    @router.get('/contexts/{context_id}')
    def context(context_id: str, request: Request):
        store = authorize(request)
        return invoke(lambda: store.context(context_id))

    @router.post('/inventory')
    async def inventory(request: Request):
        store = authorize(request)
        value = await body(request)
        return invoke(lambda: store.inventory(value))

    return router


def create_catalog_app(store, enabled=False, api_key=''):
    """Administrative/local host using the same store as the normal repository."""
    app = FastAPI(title='SprintLab private catalog')
    app.add_middleware(CatalogBodyLimit)
    app.include_router(catalog_router(lambda: store, enabled, api_key))

    @app.exception_handler(CatalogError)
    async def catalog_error(request, exc):
        return JSONResponse({'detail': str(exc)}, status_code=exc.status)

    return app
