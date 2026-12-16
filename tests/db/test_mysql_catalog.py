"""Atlas catalog questions answered with the real MySQL repository.

Response.QuestionID references the native QuestionContent table, which has
no row for an Atlas question: the first answer to a catalog question failed
with a foreign-key error on MySQL. CatalogStore.update_responses now gives
each answered catalog question a hidden native row first.
"""
from __future__ import annotations

import json
import random

import pytest

from tests.api.test_catalog_bkt_language import KINDS, build_release, raw, response_for, sha
from tests.db.test_mysql_pipeline import _deploy

pytestmark = pytest.mark.mysql


def test_catalog_answers_are_stored_on_mysql(test_db, tmp_path):
    _deploy(test_db)
    from services.Data_service import Data_Service
    from services.Interfaces import SigletonMeta
    from services.LearningAnalytics import LearningAnalytics
    from services.catalog.store import CatalogStore
    from services.storage.mysql_repo import SqlAlchemyRepository

    store = CatalogStore('sqlite:///' + str(tmp_path / 'catalog.sqlite'), 'staging', SqlAlchemyRepository())
    store.init_db()
    manifest, chunk, sources = build_release()
    store.create(raw(manifest), sha(raw(manifest)))
    store.chunk(manifest['publicationId'], 0, raw(chunk), sha(raw(chunk)))
    assert store.finalize(manifest['publicationId'])['status'] == 'ready'
    store.enrich()

    SigletonMeta._instances.clear()
    ds = Data_Service(repository=store)
    analytics = LearningAnalytics(ds)
    ds.add_student('S1')
    rng = random.Random(1)
    graded, types = [], set()
    for m in range(4):
        items, _, _ = analytics.match_service.set_match('S1')
        ds.create_match(f'm{m}', 'match', 1)
        answers = []
        for item in items:
            source = sources[item['q'].id]
            types.add(source['questionType'])
            right = rng.random() < 0.5
            graded.append(((f'm{m}', source['questionId']), right))
            answers.append({'questionId': source['questionId'], 'responseTimeSeconds': 10.0,
                            **response_for(source, right)})
        analytics._complete_player('S1', f'm{m}', answers)

    stored = ds.get_responses('S1')
    assert len(stored) == len(graded)
    # every typed answer graded from the catalog source (compared by key:
    # answer order on MySQL is fixed separately, fix/staging-attention-runthrough)
    assert {(r[0], r[2]): bool(r[4]) for r in stored} == {key: not right for key, right in graded}
    assert types == set(KINDS)
    assert ds.get_priors('S1')
    # the hidden native rows never replace the catalog question on reads
    question_id = stored[0][2]
    assert ds.get_question(question_id)[0].atlas_source == sources[question_id]
    assert sum(1 for q in ds.list_questions() if q.id == question_id) == 1
    SigletonMeta._instances.clear()
