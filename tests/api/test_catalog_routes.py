"""Normal application catalog publication and native serving across restart."""
import json
from pathlib import Path

from fastapi.testclient import TestClient


def test_shared_wire_contract_through_normal_app(tmp_path, monkeypatch):
    from server.main import app
    from services.Interfaces import SigletonMeta
    from services.catalog.store import CatalogStore
    from services.storage.memory import InMemoryRepository

    fixture = json.loads((Path(__file__).parents[1] / 'fixtures/catalog-contract.json').read_text(encoding='utf-8'))
    manifest = json.loads(fixture['manifest']['manifestJson'])
    database_url = 'sqlite:///' + str(tmp_path / 'normal-app.sqlite')
    store = CatalogStore(database_url, manifest['environment'], InMemoryRepository())
    store.init_db()
    monkeypatch.setenv('CATALOG_ENABLED', 'true')
    monkeypatch.setenv('CATALOG_ENVIRONMENT', manifest['environment'])
    monkeypatch.setenv('CATALOG_DATABASE_URL', database_url)
    monkeypatch.setenv('CATALOG_API_KEY', 'normal-api-local-key-' + 'x' * 32)
    headers = {'X-Catalog-Key': 'normal-api-local-key-' + 'x' * 32}
    release_url = '/internal/catalog/releases/' + manifest['publicationId']
    with TestClient(app) as client:
        assert client.post('/internal/catalog/releases', headers=headers, json=fixture['manifest']).status_code == 200
        assert client.post(release_url + '/finalize', headers=headers).status_code == 409
        for index, envelope in enumerate(fixture['chunks']):
            assert client.put(release_url + '/chunks/' + str(index), headers=headers, json=envelope).status_code == 200
        receipt = client.post(release_url + '/finalize', headers=headers).json()
        assert receipt['status'] == 'ready'
        assert receipt['receivedAssets'] == 1
        assert receipt['receivedQuestions'] == 6
        assert client.get(release_url).status_code == 401
        assert client.get(release_url, headers=headers).json() == receipt
    SigletonMeta._instances.clear()
    with TestClient(app) as restarted:
        assert restarted.get(release_url, headers=headers).json() == receipt
        questions = restarted.post('/questions/query', json={'conditions': []}).json()['Questions']
        assert {q['id'] for q in questions} == {q['questionId'] for q in manifest['questions']}
        boolean = next(q for q in questions if q['atlasDefinition']['questionType'] == 'TrueOrFalse')
        assert boolean['atlasDefinition']['correctAnswer'] is False
        assert boolean['explanation'] is None
        assert all(q['analyticsReady'] is False for q in questions)
