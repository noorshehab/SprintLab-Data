import base64
import hashlib
import json
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient


def uid():
    return str(uuid4())


def raw(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def sha(value):
    return hashlib.sha256(value.encode()).hexdigest()


@pytest.fixture
def catalog(tmp_path):
    import os
    from services.catalog.store import CatalogStore
    from services.storage.memory import InMemoryRepository
    url = os.getenv('CATALOG_TEST_DATABASE_URL') or 'sqlite:///' + str(tmp_path / 'catalog.sqlite')
    store = CatalogStore(url, 'staging', InMemoryRepository())
    if os.getenv('CATALOG_TEST_DATABASE_URL'):
        # This opt-in destroys ONLY our named disposable loopback database tables.
        assert store.engine.url.host in ('127.0.0.1', 'localhost')
        assert store.engine.url.database == 'sprintlab_catalog_data_agent_test'
        from services.catalog.store import metadata
        metadata.drop_all(store.engine)
    store.init_db()
    return store


@pytest.fixture
def release():
    context = dict(contextId=uid(), curriculumId=uid(), gradeId=uid(), languageId=uid(), subjectId=uid(), termId=uid(), curriculum='Egypt', grade=7, language='ar', subject='Math', term=0)
    unit = dict(unitId=uid(), number=1, title='Unit')
    lesson = dict(lessonId=uid(), unitId=unit['unitId'], number=1, title='Lesson')
    skill = dict(skillClusterId=uid(), lessonId=lesson['lessonId'], name='Skill', position=0)
    kinds = [dict(questionType='MCQ', choices=[dict(choiceId=uid(), choiceText='أ', isCorrect=True), dict(choiceId=uid(), choiceText='ب', isCorrect=False)]), dict(questionType='TrueOrFalse', correctAnswer=False), dict(questionType='FillBlank', acceptedAnswers=['أ,ب', 'other']), dict(questionType='Ordering', items=[dict(itemId=uid(), itemText='A', correctPosition=1), dict(itemId=uid(), itemText='B', correctPosition=0)]), dict(questionType='MatchingPairs', pairs=[dict(pairId=uid(), leftText='A', rightText='B')]), dict(questionType='DragAndDrop', options=[dict(optionId=uid(), optionText='A'), dict(optionId=uid(), optionText='A')], blankAnswers=[dict(blankNumber=0, correctText='A'), dict(blankNumber=1, correctText='A')])]
    questions = []
    for kind in kinds:
        source = {k: v for k, v in context.items() if k != 'contextId'}
        source.update(questionId=uid(), questionText='سؤال؟', timerSeconds=10.125, unit=1, lesson=1, unitId=unit['unitId'], lessonId=lesson['lessonId'], Skill_Cluster_ID=skill['skillClusterId'], **kind)
        questions.append(dict(questionId=source['questionId'], sourceJson=raw(source)))
    manifest = dict(schemaVersion=1, publicationId=uid(), environment='staging', contextId=context['contextId'], expectedGeneration=0, questions=[dict(questionId=q['questionId'], sourceSha256=sha(q['sourceJson']), replacesQuestionId=None) for q in questions], taxonomy=dict(context=context, units=[unit], lessons=[lesson], skills=[skill]), assets=[])
    return manifest, dict(questions=questions, assets=[])


def stage(store, release):
    manifest, chunk = release
    store.create(raw(manifest), sha(raw(manifest)))
    store.chunk(manifest['publicationId'], 0, raw(chunk), sha(raw(chunk)))


def test_native_unit_alias_and_json_number_survive_catalog_projection(catalog, release):
    from server.dto import question_dto
    stage(catalog, release); catalog.finalize(release[0]['publicationId'])
    source = json.loads(release[1]['questions'][0]['sourceJson'])
    found = catalog.query({'Attribute': 'unit_id', 'Operator': '==', 'Threshold': source['unitId']})
    assert len(found) == 6
    dto = question_dto(found[source['questionId']])
    assert dto['atlasDefinition'] == source
    assert type(dto['atlasDefinition']['timerSeconds']) in (int, float)


def test_native_insert_cannot_steal_catalog_answer_identity(catalog, release):
    from services.catalog.validation import CatalogError
    stage(catalog, release); catalog.finalize(release[0]['publicationId'])
    source = json.loads(release[1]['questions'][0]['sourceJson'])
    with pytest.raises(CatalogError):
        catalog.add_question(q_id=uid(), question_type='mcq', question_text='Different',
            skill_cluster_id=source['Skill_Cluster_ID'], options=[dict(option_id=source['choices'][0]['choiceId'], content='different')])


def test_native_similarity_links_remain_visible_on_catalog_skill(catalog, release):
    stage(catalog, release); catalog.finalize(release[0]['publicationId'])
    skill = release[0]['taxonomy']['skills'][0]['skillClusterId']
    catalog.native.add_skill(skill, ['derived-neighbour'])
    assert catalog.get_skill(skill).get_similar() == ['derived-neighbour']


def test_legacy_corpus_reprocessing_skips_unenriched_catalog_records(catalog, release):
    import pandas as pd
    from server.reprocessing import _corpus_frame, _write_back
    stage(catalog, release); catalog.finalize(release[0]['publicationId'])
    assert _corpus_frame(catalog) == []
    qid = release[1]['questions'][0]['questionId']
    assert _write_back(catalog, pd.DataFrame([dict(question_id=qid)])) == 0


def test_incomplete_cannot_be_ready(catalog, release):
    from services.catalog.validation import CatalogError
    manifest, _ = release
    catalog.create(raw(manifest), sha(raw(manifest)))
    with pytest.raises(CatalogError) as exc:
        catalog.finalize(manifest['publicationId'])
    assert exc.value.status == 409
    assert catalog.status(manifest['publicationId'])['status'] == 'staging'
    assert catalog.list_questions() == []


def test_durable_six_types_native_lookup_and_exact_grading(catalog, release):
    from services.catalog.store import CatalogStore
    from services.catalog.source import grade_source
    stage(catalog, release)
    manifest, chunk = release
    receipt = catalog.finalize(manifest['publicationId'])
    assert receipt['status'] == 'ready'
    assert catalog.finalize(manifest['publicationId']) == receipt
    restarted = CatalogStore(catalog.engine.url.render_as_string(hide_password=False), 'staging', catalog.native)
    assert restarted.status(manifest['publicationId']) == receipt
    assert len(restarted.list_questions()) == 6
    sources = [json.loads(q['sourceJson']) for q in chunk['questions']]
    responses = [sources[0]['choices'][0]['choiceId'], False, 'أ,ب', [sources[3]['items'][1]['itemId'], sources[3]['items'][0]['itemId']], {sources[4]['pairs'][0]['pairId']: sources[4]['pairs'][0]['pairId']}, [o['optionId'] for o in sources[5]['options']]]
    for source, response in zip(sources, responses):
        q = restarted.get_question(source['questionId'])[0]
        assert q.id == source['questionId']
        assert q.explanation is None
        assert q.atlas_source == source
        assert str(q.timer_seconds) == '10.125'
        assert grade_source(q.atlas_source, response)
        assert not grade_source(q.atlas_source, None)
    assert not grade_source(sources[1], 0)
    assert not grade_source(sources[2], 'أ')
    assert not grade_source(sources[5], [responses[5][0], responses[5][0]])
    assert restarted.get_unit(sources[0]['unitId']).unit_name == 'Unit'
    assert restarted.get_skill(sources[0]['Skill_Cluster_ID']).lesson_id == sources[0]['lessonId']


def test_conflicts_never_overwrite_and_inventory_read_only(catalog, release):
    from services.catalog.validation import CatalogError
    manifest, chunk = release
    source = chunk['questions'][0]
    inv = dict(environment='staging', questions=[dict(**source, sourceSha256=sha(source['sourceJson']))])
    assert catalog.inventory(inv)['items'][0]['status'] == 'missing'
    assert catalog.list_questions() == []
    stage(catalog, release)
    catalog.finalize(manifest['publicationId'])
    assert catalog.inventory(inv)['items'][0]['status'] == 'identical'
    changed = json.loads(source['sourceJson']); changed['questionText'] = 'Changed'
    source['sourceJson'] = raw(changed)
    inv['questions'][0].update(sourceJson=source['sourceJson'], sourceSha256=sha(source['sourceJson']))
    assert catalog.inventory(inv)['items'][0]['status'] == 'conflict'
    manifest['publicationId'] = uid()
    manifest['questions'][0]['sourceSha256'] = sha(source['sourceJson'])
    stage(catalog, release)
    with pytest.raises(CatalogError) as exc:
        catalog.finalize(manifest['publicationId'])
    assert exc.value.status == 409
    assert catalog.get_question(source['questionId'])[0].question_text == 'سؤال؟'


def test_api_disabled_auth_environment_hashes(catalog, release):
    from server.catalog import create_catalog_app
    client = TestClient(create_catalog_app(catalog, enabled=True, api_key='x' * 32))
    manifest, chunk = release
    body = dict(manifestJson=raw(manifest), manifestSha256=sha(raw(manifest)))
    assert client.post('/internal/catalog/releases', json=body).status_code == 401
    headers = {'X-Catalog-Key': 'x' * 32}
    assert client.post('/internal/catalog/releases', json=body, headers=headers).status_code == 200
    bad = dict(body, manifestSha256='0' * 64)
    assert client.post('/internal/catalog/releases', json=bad, headers=headers).status_code == 400
    manifest['environment'] = 'production'
    assert client.post('/internal/catalog/releases', json=dict(manifestJson=raw(manifest), manifestSha256=sha(raw(manifest))), headers=headers).status_code == 400
    disabled = TestClient(create_catalog_app(catalog, enabled=False, api_key='x' * 32))
    assert disabled.get('/internal/catalog/contexts/' + uid(), headers=headers).status_code == 404


def test_chunk_retry_and_invalid_source_rejected(catalog, release):
    from services.catalog.validation import CatalogError
    stage(catalog, release)
    manifest, chunk = release
    stage(catalog, release)
    assert catalog.status(manifest['publicationId'])['receivedQuestions'] == 6
    with pytest.raises(CatalogError):
        catalog.chunk(manifest['publicationId'], 0, '{}', sha('{}'))
    source = json.loads(chunk['questions'][1]['sourceJson'])
    source['correctAnswer'] = 0
    chunk['questions'][1]['sourceJson'] = raw(source)
    manifest['questions'][1]['sourceSha256'] = sha(raw(source))
    manifest['publicationId'] = uid()
    catalog.create(raw(manifest), sha(raw(manifest)))
    with pytest.raises(CatalogError):
        catalog.chunk(manifest['publicationId'], 0, raw(chunk), sha(raw(chunk)))



def test_shared_contract_fixture_media_and_restart(catalog):
    from pathlib import Path
    fixture = json.loads((Path(__file__).parents[1] / 'fixtures/catalog-contract.json').read_text(encoding='utf-8'))
    envelope = fixture['manifest']
    manifest = json.loads(envelope['manifestJson'])
    catalog.environment = manifest['environment']
    catalog.create(envelope['manifestJson'], envelope['manifestSha256'])
    for index, chunk in enumerate(fixture['chunks']):
        catalog.chunk(manifest['publicationId'], index, chunk['chunkJson'], chunk['chunkSha256'])
    assert catalog.finalize(manifest['publicationId'])['status'] == 'ready'
    image = manifest['assets'][0]
    data = catalog.get_asset(image['imageId'])
    assert len(data) == image['length']
    assert hashlib.sha256(data).hexdigest() == image['sha256']
    assert len(catalog.query([])) == 6


def test_normal_data_service_and_analytics_use_imported_source(catalog, release, monkeypatch):
    from services.Data_service import Data_Service
    from services.LearningAnalytics import LearningAnalytics
    from server.dto import question_dto
    stage(catalog, release)
    catalog.finalize(release[0]['publicationId'])
    monkeypatch.setenv('CATALOG_ENABLED', 'true')
    monkeypatch.setenv('CATALOG_DATABASE_URL', catalog.engine.url.render_as_string(hide_password=False))
    monkeypatch.setenv('CATALOG_ENVIRONMENT', 'staging')
    monkeypatch.setenv('CATALOG_API_KEY', 'x' * 32)
    service = Data_Service(repository=catalog.native)
    q = service.get_question(release[1]['questions'][1]['questionId'])[0]
    assert len(service.list_questions()) == 6
    assert question_dto(q)['atlasDefinition']['correctAnswer'] is False
    analytics = LearningAnalytics(service)
    assert analytics._calculate_error(q, False) is False
    assert analytics._calculate_error(q, 'false') is True
    assert analytics._calculate_error(q, 0) is True
    selected = service.query({'Attribute': 'question_type', 'Operator': '==', 'Threshold': 'true_false'})
    assert list(selected) == [q.id]
    # Atlas sends no difficulty: an unknown value neither matches nor
    # excludes, so a treatment on it keeps the catalog questions available
    unknown = service.query({'Attribute': 'difficulty_level', 'Operator': '==', 'Threshold': 0})
    assert set(unknown) == {q.id for q in service.list_questions()}


@pytest.mark.parametrize('bad', [None, 4, [], {}, True])
def test_api_malformed_envelope_is_safe_400(catalog, bad):
    from server.catalog import create_catalog_app
    client = TestClient(create_catalog_app(catalog, True, 'x' * 32))
    response = client.post('/internal/catalog/releases', json={'manifestJson': bad, 'manifestSha256': '0' * 64}, headers={'X-Catalog-Key': 'x' * 32})
    assert response.status_code == 400


@pytest.mark.parametrize('url', ['sqlite://', 'sqlite:///:memory:', 'sqlite:///file::memory:?cache=shared&uri=true', 'sqlite:///file:temp?mode=memory&uri=true', 'postgresql://localhost/test'])
def test_non_durable_or_unsupported_database_rejected(url):
    from services.catalog.store import CatalogStore
    from services.catalog.validation import CatalogError
    with pytest.raises(CatalogError):
        CatalogStore(url, 'staging', None)


def test_late_taxonomy_conflict_rolls_back_entire_finalize(catalog, release):
    import copy
    from services.catalog.validation import CatalogError
    stage(catalog, release)
    catalog.finalize(release[0]['publicationId'])
    manifest, chunk = copy.deepcopy(release)
    manifest['publicationId'] = uid()
    manifest['taxonomy']['context']['curriculum'] = 'Different curriculum'
    source = json.loads(chunk['questions'][0]['sourceJson'])
    source['questionId'] = uid()
    source['curriculum'] = 'Different curriculum'
    for choice in source['choices']:
        choice['choiceId'] = uid()
    manifest['questions'] = [dict(questionId=source['questionId'], sourceSha256=sha(raw(source)), replacesQuestionId=None)]
    chunk['questions'] = [dict(questionId=source['questionId'], sourceJson=raw(source))]
    stage(catalog, (manifest, chunk))
    with pytest.raises(CatalogError) as exc:
        catalog.finalize(manifest['publicationId'])
    assert exc.value.status == 409
    assert catalog.get_question(source['questionId']) == [None]
    assert len(catalog.list_questions()) == 6
    assert catalog.status(manifest['publicationId'])['status'] == 'staging'


def test_cross_question_child_id_reuse_blocks_atomically(catalog, release):
    from services.catalog.validation import CatalogError
    manifest, chunk = release
    first = json.loads(chunk['questions'][0]['sourceJson'])
    other = dict(first, questionId=chunk['questions'][3]['questionId'])
    chunk['questions'][3]['sourceJson'] = raw(other)
    manifest['questions'][3]['sourceSha256'] = sha(raw(other))
    stage(catalog, release)
    with pytest.raises(CatalogError):
        catalog.finalize(manifest['publicationId'])
    assert catalog.list_questions() == []


def test_native_conflict_is_not_duplicate_skip(catalog, release):
    from services.catalog.validation import CatalogError
    qid = release[0]['questions'][0]['questionId']
    catalog.native.add_question(q_id=qid, question_text='Unmanaged conflicting question')
    stage(catalog, release)
    with pytest.raises(CatalogError):
        catalog.finalize(release[0]['publicationId'])
    assert catalog.native.get_question(qid)[0].question_text == 'Unmanaged conflicting question'
    assert len(catalog.list_questions()) == 1


def test_source_snapshot_native_can_be_adopted(catalog, release):
    from services.catalog.source import project
    manifest, chunk = release
    first = chunk['questions'][0]
    catalog.native.questions[first['questionId']] = project(first['sourceJson'])
    inventory = catalog.inventory(dict(environment='staging', questions=[dict(**first, sourceSha256=sha(first['sourceJson']))]))
    assert inventory['items'][0]['status'] == 'adoptable'
    stage(catalog, release)
    catalog.finalize(manifest['publicationId'])
    assert len(catalog.list_questions()) == 6


def test_validation_duplicate_json_keys_taxonomy_and_chunk_limits(catalog, release):
    from services.catalog.validation import CatalogError
    from services.catalog.validation import parse
    with pytest.raises(CatalogError):
        parse('{"a":1,"a":2}')
    manifest, chunk = release
    manifest['taxonomy']['lessons'][0]['unitId'] = uid()
    with pytest.raises(CatalogError):
        catalog.create(raw(manifest), sha(raw(manifest)))
    manifest['taxonomy']['lessons'][0]['unitId'] = manifest['taxonomy']['units'][0]['unitId']
    catalog.create(raw(manifest), sha(raw(manifest)))
    chunk['questions'] *= 5
    with pytest.raises(CatalogError):
        catalog.chunk(manifest['publicationId'], 0, raw(chunk), sha(raw(chunk)))


def test_png_validation_rejects_corrupt_or_unsafe_image():
    import struct
    import zlib
    from services.catalog.store import validate_png
    from services.catalog.validation import CatalogError
    header = struct.pack('>IIBBBBB', 100000, 100000, 8, 6, 0, 0, 0)
    data = b'\x89PNG\r\n\x1a\n' + struct.pack('>I', 13) + b'IHDR' + header + struct.pack('>I', zlib.crc32(b'IHDR' + header))
    with pytest.raises(CatalogError):
        validate_png(data)
    with pytest.raises(CatalogError):
        validate_png(b'not a PNG')


def test_same_source_in_multiple_chunks_deduplicates(catalog, release):
    stage(catalog, release)
    manifest, chunk = release
    catalog.chunk(manifest['publicationId'], 1, raw(chunk), sha(raw(chunk)))
    assert catalog.status(manifest['publicationId'])['receivedQuestions'] == 6
    assert catalog.finalize(manifest['publicationId'])['status'] == 'ready'
    assert len(catalog.list_questions()) == 6


def test_revision_retains_old_ids_and_concurrent_finalization(catalog, release):
    from concurrent.futures import ThreadPoolExecutor
    import copy
    stage(catalog, release)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(catalog.finalize, [release[0]['publicationId']] * 2))
    assert results[0] == results[1]
    manifest, chunk = copy.deepcopy(release)
    old_id = chunk['questions'][1]['questionId']
    source = json.loads(chunk['questions'][1]['sourceJson'])
    source['questionId'] = uid()
    source['correctAnswer'] = True
    manifest['publicationId'] = uid()
    manifest['questions'] = [dict(questionId=source['questionId'], sourceSha256=sha(raw(source)), replacesQuestionId=old_id)]
    chunk['questions'] = [dict(questionId=source['questionId'], sourceJson=raw(source))]
    stage(catalog, (manifest, chunk))
    catalog.finalize(manifest['publicationId'])
    assert catalog.get_question(old_id)[0].atlas_source['correctAnswer'] is False
    assert catalog.get_question(source['questionId'])[0].atlas_source['correctAnswer'] is True
    assert len(catalog.list_questions()) == 7


def test_managed_source_cannot_be_changed_by_legacy_ingestion(catalog, release):
    from services.Data_service import Data_Service
    from services.catalog.validation import CatalogError
    stage(catalog, release)
    catalog.finalize(release[0]['publicationId'])
    service = Data_Service(repository=catalog)
    qid = release[0]['questions'][0]['questionId']
    with pytest.raises(CatalogError):
        service.add_question(q_id=qid, question_text='Changed')
    assert catalog.get_question(qid)[0].question_text == 'سؤال؟'


def test_normal_api_catalog_and_native_question_endpoints(catalog, release, monkeypatch):
    from server.main import app
    monkeypatch.setenv('CATALOG_ENABLED', 'true')
    monkeypatch.setenv('CATALOG_DATABASE_URL', catalog.engine.url.render_as_string(hide_password=False))
    monkeypatch.setenv('CATALOG_ENVIRONMENT', 'staging')
    monkeypatch.setenv('CATALOG_API_KEY', 'x' * 32)
    manifest, chunk = release
    prefix = '/internal/catalog/releases'
    headers = {'X-Catalog-Key': 'x' * 32}
    with TestClient(app) as client:
        assert client.post(prefix, json=dict(manifestJson=raw(manifest), manifestSha256=sha(raw(manifest))), headers=headers).status_code == 200
        assert client.put(prefix + '/' + manifest['publicationId'] + '/chunks/0', json=dict(chunkJson=raw(chunk), chunkSha256=sha(raw(chunk))), headers=headers).status_code == 200
        assert client.post('/questions/query', json={'conditions': []}).json()['Questions'] == []
        assert client.post(prefix + '/' + manifest['publicationId'] + '/finalize', headers=headers).json()['status'] == 'ready'
        normal = client.post('/questions/query', json={'conditions': []})
        assert normal.status_code == 200
        assert len(normal.json()['Questions']) == 6
        assert {q['atlasDefinition']['questionId'] for q in normal.json()['Questions']} == {q['questionId'] for q in manifest['questions']}
        assert client.get('/internal/catalog/contexts/' + manifest['contextId'], headers=headers).json()['generation'] == 0
        assert client.get(prefix + '/' + uid(), headers=headers).status_code == 404


def test_api_enforces_streamed_body_and_raw_chunk_limits(catalog, release):
    from server.catalog import create_catalog_app
    client = TestClient(create_catalog_app(catalog, True, 'x' * 32))
    headers = {'X-Catalog-Key': 'x' * 32}
    assert client.post('/internal/catalog/inventory', content=b' ' * (16 * 1024 * 1024 + 1), headers=headers).status_code == 413
    manifest, _ = release
    stage(catalog, release)
    raw_chunk = '{"questions":[],"assets":[],"padding":"' + 'x' * (8 * 1024 * 1024) + '"}'
    assert client.put('/internal/catalog/releases/' + manifest['publicationId'] + '/chunks/1', json=dict(chunkJson=raw_chunk, chunkSha256=sha(raw_chunk)), headers=headers).status_code == 400
    assert client.post('/internal/catalog/inventory', content=b'not-json', headers=headers).status_code == 400
    assert client.post('/internal/catalog/releases/' + manifest['publicationId'] + '/finalize', json={}, headers=headers).status_code == 400


def test_disabled_configuration_never_connects_and_short_key_fails_closed(catalog, monkeypatch):
    from services.catalog.config import configured_store
    from services.catalog.validation import CatalogError
    from server.catalog import create_catalog_app
    monkeypatch.setenv('CATALOG_ENABLED', 'false')
    monkeypatch.setenv('CATALOG_DATABASE_URL', 'mysql+pymysql://invalid:invalid@127.0.0.1:1/not-a-real-db')
    assert configured_store(catalog.native) is catalog.native
    assert TestClient(create_catalog_app(catalog, True, 'short')).get('/internal/catalog/contexts/' + uid(), headers={'X-Catalog-Key': 'short'}).status_code == 503
    monkeypatch.setenv('CATALOG_ENABLED', 'true')
    monkeypatch.setenv('CATALOG_API_KEY', 'short')
    with pytest.raises(CatalogError):
        configured_store(catalog.native)


def test_child_ownership_is_kind_scoped(catalog, release):
    manifest, chunk = release
    first = json.loads(chunk['questions'][0]['sourceJson'])
    other = json.loads(chunk['questions'][3]['sourceJson'])
    other['items'][0]['itemId'] = first['choices'][0]['choiceId']
    chunk['questions'][3]['sourceJson'] = raw(other)
    manifest['questions'][3]['sourceSha256'] = sha(raw(other))
    stage(catalog, release)
    assert catalog.finalize(manifest['publicationId'])['status'] == 'ready'


def test_taxonomy_display_updates_retain_original_release(catalog, release):
    import copy
    manifest, chunk = release
    stage(catalog, release)
    catalog.finalize(manifest['publicationId'])
    old_id = manifest['publicationId']
    old_manifest = raw(manifest)
    manifest = copy.deepcopy(manifest)
    manifest['publicationId'] = uid()
    manifest['taxonomy']['units'][0]['title'] = 'Updated display title'
    stage(catalog, (manifest, chunk))
    catalog.finalize(manifest['publicationId'])
    assert catalog.get_unit(manifest['taxonomy']['units'][0]['unitId']).unit_name == 'Updated display title'
    from services.catalog.store import releases
    from sqlalchemy import select
    with catalog.transaction() as conn:
        assert conn.execute(select(releases.c.manifest).where(releases.c.id == old_id)).scalar_one() == old_manifest


@pytest.mark.parametrize('bad', [None, 4, [], {}, True, '\ud800'])
def test_inventory_invalid_source_is_safe_400(catalog, bad):
    from server.catalog import create_catalog_app
    client = TestClient(create_catalog_app(catalog, True, 'x' * 32))
    response = client.post('/internal/catalog/inventory', content=json.dumps({'environment': 'staging', 'questions': [{'questionId': uid(), 'sourceJson': bad, 'sourceSha256': '0' * 64}]}), headers={'X-Catalog-Key': 'x' * 32})
    assert response.status_code == 400


def test_matching_grades_pair_identity_even_with_duplicate_text(catalog, release):
    from services.catalog.source import grade_source
    source = json.loads(release[1]['questions'][4]['sourceJson'])
    source['pairs'] = [dict(pairId='pair-A', leftText='same', rightText='duplicate'), dict(pairId='pair-B', leftText='same', rightText='duplicate')]
    assert grade_source(source, {'pair-A': 'pair-A', 'pair-B': 'pair-B'})
    assert not grade_source(source, {'pair-A': 'pair-B', 'pair-B': 'pair-A'})
    assert not grade_source(source, {'pair-A': 'duplicate', 'pair-B': 'duplicate'})


def test_malformed_type_and_parent_id_rejected_as_validation_errors(catalog, release):
    from services.catalog.source import validate_source
    from services.catalog.validation import CatalogError, manifest as validate_manifest
    source = json.loads(release[1]['questions'][0]['sourceJson'])
    source['questionType'] = []
    with pytest.raises(CatalogError):
        validate_source(raw(source), source['questionId'])
    release[0]['taxonomy']['lessons'][0]['unitId'] = []
    with pytest.raises(CatalogError):
        validate_manifest(raw(release[0]), sha(raw(release[0])), 'staging')


def test_import_cannot_steal_unmanaged_native_choice_id(catalog, release):
    from services.catalog.validation import CatalogError
    source = json.loads(release[1]['questions'][0]['sourceJson'])
    catalog.native.add_question(q_id=uid(), question_type='mcq', question_text='Native', options=[dict(option_id=source['choices'][0]['choiceId'], content='Native choice', is_correct=True)])
    stage(catalog, release)
    with pytest.raises(CatalogError):
        catalog.finalize(release[0]['publicationId'])
    assert len(catalog.list_questions()) == 1


def test_only_wire_question_count_is_bounded_not_answer_count(catalog, release):
    from services.catalog.source import validate_source
    source = json.loads(release[1]['questions'][0]['sourceJson'])
    source['choices'] = [dict(choiceId='choice-' + str(i), choiceText='x', isCorrect=i == 0) for i in range(5001)]
    assert len(validate_source(raw(source), source['questionId'])['choices']) == 5001


def test_absent_derived_analytics_are_unknown(catalog, release):
    stage(catalog, release)
    catalog.finalize(release[0]['publicationId'])
    q = catalog.get_question(release[0]['questions'][0]['questionId'])[0]
    for field in ('difficulty_level', 'cognitive_load', 'language_challenging', 'trick_question', 'visual_dependency', 'multi_concept_flag', 'real_world_context', 'time_pressure_flag'):
        assert getattr(q, field) is None
    assert q.get_atts()['language_challenging'] is None


def test_ambiguous_native_insert_retains_identity_reservation(catalog, release, monkeypatch):
    from services.catalog.validation import CatalogError
    question_id = release[0]['questions'][0]['questionId']
    def unavailable(**kwargs):
        raise RuntimeError('native storage timeout')
    monkeypatch.setattr(catalog.native, 'add_question', unavailable)
    with pytest.raises(RuntimeError):
        catalog.add_question(q_id=question_id, question_type='mcq', question_text='Native pending', options=[])
    stage(catalog, release)
    with pytest.raises(CatalogError, match='pending'):
        catalog.finalize(release[0]['publicationId'])
