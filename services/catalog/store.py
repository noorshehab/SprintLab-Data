"""SQLAlchemy catalog store and normal DataRepository read adapter.

Staging, immutable source, media, taxonomy and receipts share one transaction.
No schema creation or corpus analytics occurs on import or application startup.
"""
import base64
import binascii
from contextlib import contextmanager
import hashlib
import json
import struct
import zlib

from sqlalchemy import (Column, Integer, LargeBinary, MetaData, String, Table,
                        Text, create_engine, insert, select, update)
from sqlalchemy.dialects.mysql import LONGTEXT, LONGBLOB, VARCHAR
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from services.catalog import validation as v
from services.catalog.source import child_ids, native_matches, project, validate_source

metadata = MetaData()
long_text = Text().with_variant(LONGTEXT(), 'mysql')
blob = LargeBinary().with_variant(LONGBLOB(), 'mysql')
releases = Table('catalog_release', metadata,
                 Column('id', String(36), primary_key=True), Column('manifest', long_text, nullable=False),
                 Column('hash', String(64), nullable=False), Column('status', String(16), nullable=False))
chunks = Table('catalog_chunk', metadata,
               Column('release_id', String(36), primary_key=True), Column('index', Integer, primary_key=True),
               Column('raw', long_text, nullable=False), Column('hash', String(64), nullable=False))
staged_questions = Table('catalog_staged_question', metadata,
                        Column('release_id', String(36), primary_key=True), Column('id', String(36), primary_key=True),
                        Column('raw', long_text, nullable=False), Column('hash', String(64), nullable=False))
staged_assets = Table('catalog_staged_asset', metadata,
                     Column('release_id', String(36), primary_key=True), Column('id', String(36), primary_key=True),
                     Column('bytes', blob, nullable=False), Column('hash', String(64), nullable=False))
questions = Table('catalog_question', metadata,
                  Column('id', String(36), primary_key=True), Column('raw', long_text, nullable=False),
                  Column('hash', String(64), nullable=False))
assets = Table('catalog_asset', metadata,
               Column('id', String(36), primary_key=True), Column('bytes', blob, nullable=False), Column('hash', String(64), nullable=False))
references = Table('catalog_reference', metadata,
                   Column('id', String(36), primary_key=True), Column('kind', String(16), nullable=False),
                   Column('raw', long_text, nullable=False))
# Text-derived analytics (services/catalog/analytics.py), keyed by the Atlas
# question id and overlaid on read; the Atlas source rows are never changed.
question_analytics = Table('catalog_question_analytics', metadata,
                           Column('question_id', String(36), primary_key=True),
                           Column('raw', long_text, nullable=False),
                           Column('source_hash', String(64), nullable=False),
                           Column('version', String(16), nullable=False))
children = Table('catalog_answer_owner', metadata,
                 Column('kind', String(16), primary_key=True),
                 Column('id', String(80).with_variant(VARCHAR(80, collation='utf8mb4_bin'), 'mysql'), primary_key=True),
                 Column('question_id', String(64), nullable=False))


def json_text(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def validate_png(data):
    """Validate bounded PNG structure/CRC and dimensions without inflating pixels."""
    v.require(8 < len(data) <= v.MAX_IMAGE and data[:8] == b'\x89PNG\r\n\x1a\n', 'Invalid PNG image.')
    offset, first, has_data, ended = 8, True, False, False
    while offset < len(data):
        v.require(offset + 12 <= len(data), 'Truncated PNG image.')
        size = struct.unpack('>I', data[offset:offset + 4])[0]
        kind = data[offset + 4:offset + 8]
        end = offset + 12 + size
        v.require(end <= len(data), 'Truncated PNG image.')
        payload = data[offset + 8:end - 4]
        crc = struct.unpack('>I', data[end - 4:end])[0]
        v.require(zlib.crc32(kind + payload) & 0xffffffff == crc, 'Invalid PNG checksum.')
        if first:
            v.require(kind == b'IHDR' and size == 13, 'Missing PNG header.')
            width, height, depth, color, compression, filtering, interlace = struct.unpack('>IIBBBBB', payload)
            valid_depths = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16), 6: (8, 16)}
            v.require(0 < width <= 16384 and 0 < height <= 16384 and width * height <= 40_000_000
                      and depth in valid_depths.get(color, ()) and compression == filtering == 0 and interlace in (0, 1), 'Unsafe PNG dimensions or format.')
            first = False
        else:
            v.require(kind != b'IHDR', 'Duplicate PNG header.')
        has_data |= kind == b'IDAT'
        offset = end
        if kind == b'IEND':
            v.require(size == 0 and offset == len(data) and has_data, 'Invalid PNG end.')
            ended = True
            break
    v.require(ended, 'Incomplete PNG image.')


class CatalogStore:
    def __init__(self, database_url, environment, native):
        url = make_url(database_url)
        v.require((url.get_backend_name() == 'sqlite' and bool(url.database) and ':memory:' not in url.database and not url.query.get('mode') == 'memory')
                  or url.get_backend_name() == 'mysql', 'Catalog requires durable SQLite or MySQL.')
        v.text(environment, 64)
        self.environment, self.native = environment, native
        options = {'connect_args': {'check_same_thread': False, 'timeout': 30}} if url.get_backend_name() == 'sqlite' else {}
        self.engine = create_engine(url, pool_pre_ping=True, **options)

    def init_db(self):
        metadata.create_all(self.engine)

    @contextmanager
    def transaction(self):
        try:
            with self.engine.connect() as conn:
                if self.engine.dialect.name == 'sqlite':
                    conn.exec_driver_sql('BEGIN IMMEDIATE')
                else:
                    conn.begin()
                try:
                    yield conn
                    conn.commit()
                except BaseException:
                    conn.rollback()
                    raise
        except IntegrityError:
            raise v.CatalogError('Concurrent or conflicting catalog content; retry the unchanged release.', 409) from None
        except SQLAlchemyError:
            raise v.CatalogError('Catalog storage is unavailable.', 503) from None

    @staticmethod
    def _one(conn, table, **keys):
        query = select(table)
        for key, value in keys.items():
            query = query.where(table.c[key] == value)
        return conn.execute(query.with_for_update()).mappings().first()

    def _release(self, conn, publication_id):
        v.uuid(publication_id)
        row = self._one(conn, releases, id=publication_id)
        v.require(row is not None, 'Catalog release not found.', 404)
        value = v.parse(row['manifest'])
        v.require(value['environment'] == self.environment, 'Catalog environment mismatch.', 409)
        return row, value

    def _receipt(self, conn, row, manifest):
        return dict(publicationId=manifest['publicationId'], environment=manifest['environment'], contextId=manifest['contextId'],
                    manifestSha256=row['hash'], status=row['status'], generation=0,
                    questions=[dict(questionId=q['questionId'], sourceSha256=q['sourceSha256']) for q in manifest['questions']],
                    receivedQuestions=len(conn.execute(select(staged_questions.c.id).where(staged_questions.c.release_id == row['id'])).all()),
                    receivedAssets=len(conn.execute(select(staged_assets.c.id).where(staged_assets.c.release_id == row['id'])).all()))

    def create(self, raw, expected):
        value = v.manifest(raw, expected, self.environment)
        with self.transaction() as conn:
            existing = self._one(conn, releases, id=value['publicationId'])
            if existing:
                v.require(existing['hash'] == expected and existing['manifest'] == raw, 'Publication ID has different content.', 409)
                return self._receipt(conn, existing, value)
            conn.execute(insert(releases).values(id=value['publicationId'], manifest=raw, hash=expected, status='staging'))
            return self._receipt(conn, self._one(conn, releases, id=value['publicationId']), value)

    def chunk(self, publication_id, index, raw, expected):
        v.integer(index)
        value = v.verified(raw, expected)
        incoming = v.unique_rows(value.get('questions'), 'questionId', maximum=25)
        incoming_assets = v.unique_rows(value.get('assets'), 'imageId')
        with self.transaction() as conn:
            release, manifest = self._release(conn, publication_id)
            old = self._one(conn, chunks, release_id=publication_id, index=index)
            if old:
                v.require(old['hash'] == expected and old['raw'] == raw, 'Chunk index has different content.', 409)
                return self._receipt(conn, release, manifest)
            declared = {q['questionId']: q for q in manifest['questions']}
            declared_assets = {a['imageId']: a for a in manifest['assets']}
            for question_id, item in incoming.items():
                v.require(question_id in declared, 'Question is not in manifest.')
                source_raw = item.get('sourceJson')
                v.verified(source_raw, declared[question_id]['sourceSha256'])
                validate_source(source_raw, question_id, manifest)
                old = self._one(conn, staged_questions, release_id=publication_id, id=question_id)
                if old:
                    v.require(old['raw'] == source_raw, 'Question has conflicting staged content.', 409)
                else:
                    conn.execute(insert(staged_questions).values(release_id=publication_id, id=question_id, raw=source_raw, hash=declared[question_id]['sourceSha256']))
            for image_id, item in incoming_assets.items():
                v.require(image_id in declared_assets, 'Image is not in manifest.')
                encoded = item.get('pngBase64')
                v.require(isinstance(encoded, str) and len(encoded) <= ((v.MAX_IMAGE + 2) // 3) * 4, 'Image exceeds limit.')
                try:
                    data = base64.b64decode(encoded, validate=True)
                except (ValueError, binascii.Error):
                    raise v.CatalogError('Invalid PNG encoding.') from None
                validate_png(data)
                declaration = declared_assets[image_id]
                v.require(len(data) == declaration['length'] and hashlib.sha256(data).hexdigest() == declaration['sha256'], 'Image hash or length mismatch.')
                old = self._one(conn, staged_assets, release_id=publication_id, id=image_id)
                if old:
                    v.require(old['bytes'] == data, 'Image has conflicting staged content.', 409)
                else:
                    conn.execute(insert(staged_assets).values(release_id=publication_id, id=image_id, bytes=data, hash=declaration['sha256']))
            conn.execute(insert(chunks).values(release_id=publication_id, index=index, raw=raw, hash=expected))
            return self._receipt(conn, release, manifest)

    def status(self, publication_id):
        with self.transaction() as conn:
            row, value = self._release(conn, publication_id)
            return self._receipt(conn, row, value)

    def context(self, context_id):
        v.uuid(context_id)
        return dict(contextId=context_id, environment=self.environment, generation=0, activeQuestionIds=[])

    def _classify(self, conn, question_id, raw, expected):
        existing = self._one(conn, questions, id=question_id)
        if existing:
            return 'identical' if existing['hash'] == expected and existing['raw'] == raw else 'conflict'
        native = self.native.get_question(question_id)[0]
        if native is None:
            return 'missing'
        return 'adoptable' if native_matches(native, raw) else 'conflict'

    def inventory(self, value):
        v.require(value.get('environment') == self.environment, 'Catalog environment mismatch.')
        items = v.unique_rows(value.get('questions'), 'questionId', maximum=25)
        # Exact source string bytes, not serialized Decimal projections.
        v.require(sum(len(v.utf8(i.get('sourceJson'))) for i in items.values()) <= v.MAX_CHUNK, 'Inventory exceeds limit.')
        result = []
        with self.transaction() as conn:
            for question_id, item in items.items():
                v.verified(item.get('sourceJson'), item.get('sourceSha256'))
                validate_source(item['sourceJson'], question_id)
                status = self._classify(conn, question_id, item['sourceJson'], item['sourceSha256'])
                result.append(dict(questionId=question_id, status=status, reason='Existing question content differs or cannot be verified.' if status == 'conflict' else None))
        return dict(items=result)

    def finalize(self, publication_id):
        with self.transaction() as conn:
            row, manifest = self._release(conn, publication_id)
            if row['status'] == 'ready':
                return self._receipt(conn, row, manifest)
            received = {q['id']: q for q in conn.execute(select(staged_questions).where(staged_questions.c.release_id == publication_id)).mappings()}
            images = {a['id']: a for a in conn.execute(select(staged_assets).where(staged_assets.c.release_id == publication_id)).mappings()}
            v.require(set(received) == {q['questionId'] for q in manifest['questions']} and set(images) == {a['imageId'] for a in manifest['assets']}, 'Release dependencies are incomplete.', 409)
            # Check existing native answer identities once for the release, not
            # once per row. No enrichment or corpus reprocessing is performed.
            native_owners = {}
            native_kinds = {'mcq': 'choices', 'ordering': 'items', 'matching': 'pairs',
                            'matchingpairs': 'pairs', 'drag_drop': 'options', 'draganddrop': 'options'}
            for native in self.native.list_questions():
                source = getattr(native, 'atlas_source', None)
                if source is not None:
                    owned = child_ids(source)
                else:
                    kind = native_kinds.get(str(native.question_type).lower())
                    owned = [(kind, option.option_id) for option in native.options if kind and option.option_id]
                for key in owned:
                    native_owners.setdefault(key, set()).add(native.id)
            for item in manifest['questions']:
                question_id = item['questionId']
                stored = received[question_id]
                v.verified(stored['raw'], item['sourceSha256'])
                source = validate_source(stored['raw'], question_id, manifest)
                pending_native = self._one(conn, children, kind='native-question', id=question_id)
                v.require(pending_native is None or self.native.get_question(question_id)[0] is not None,
                          'Native question ingestion is pending reconciliation.', 409)
                v.require(self._classify(conn, question_id, stored['raw'], stored['hash']) != 'conflict', 'Existing immutable question conflicts.', 409)
                for kind, child_id in child_ids(source):
                    untyped = self._one(conn, children, kind='untyped', id=child_id)
                    v.require(untyped is None or untyped['question_id'] == question_id, 'Answer ID is reserved by another native question.', 409)
                    v.require(not (native_owners.get((kind, child_id), set()) - {question_id}), 'Answer ID belongs to another native question.', 409)
                    old = self._one(conn, children, kind=kind, id=child_id)
                    v.require(old is None or old['question_id'] == question_id, 'Answer ID belongs to another question.', 409)
                    if old is None:
                        conn.execute(insert(children).values(kind=kind, id=child_id, question_id=question_id))
                if self._one(conn, questions, id=question_id) is None:
                    conn.execute(insert(questions).values(id=question_id, raw=stored['raw'], hash=stored['hash']))
            for image in images.values():
                old = self._one(conn, assets, id=image['id'])
                v.require(old is None or old['hash'] == image['hash'] and old['bytes'] == image['bytes'], 'Existing immutable image conflicts.', 409)
                if old is None:
                    conn.execute(insert(assets).values(id=image['id'], hash=image['hash'], bytes=image['bytes']))
            taxonomy = manifest['taxonomy']
            refs = [('context', taxonomy['context']['contextId'], taxonomy['context'])]
            for kind, key, field in [('unit', 'unitId', 'units'), ('lesson', 'lessonId', 'lessons'), ('skill', 'skillClusterId', 'skills')]:
                for item in taxonomy[field]:
                    refs.append((kind, item[key], dict(item, contextId=manifest['contextId'])))
            for kind, item_id, item in refs:
                raw = json_text(item)
                old = self._one(conn, references, id=item_id)
                if old is not None:
                    old_identity = {k: val for k, val in json.loads(old['raw']).items() if k not in ('title', 'name')}
                    identity = {k: val for k, val in item.items() if k not in ('title', 'name')}
                    v.require(old['kind'] == kind and old_identity == identity, 'Taxonomy identity conflicts.', 409)
                if old is None:
                    conn.execute(insert(references).values(id=item_id, kind=kind, raw=raw))
                elif old['raw'] != raw:
                    # Each release retains its original taxonomy in the immutable
                    # manifest; this is only the current descriptive projection.
                    conn.execute(update(references).where(references.c.id == item_id).values(raw=raw))
            conn.execute(update(releases).where(releases.c.id == publication_id).values(status='ready'))
            return self._receipt(conn, self._one(conn, releases, id=publication_id), manifest)

    # Native repository integration. Unrelated student/history methods delegate.
    def __getattr__(self, name):
        return getattr(self.native, name)

    def _imported(self, conn, ids=None):
        """Projected catalog questions with their text analytics overlaid."""
        from services.catalog.analytics import overlay
        query, extra = select(questions), select(question_analytics)
        if ids is not None:
            query = query.where(questions.c.id.in_(ids))
            extra = extra.where(question_analytics.c.question_id.in_(ids))
        rows = {r['id']: r['raw'] for r in conn.execute(query).mappings()}
        if not rows:
            return {}
        derived = {r['question_id']: json.loads(r['raw']) for r in conn.execute(extra).mappings()}
        return {qid: overlay(project(raw), derived.get(qid)) for qid, raw in rows.items()}

    def get_question(self, q_ids):
        ids = [q_ids] if isinstance(q_ids, str) else q_ids
        with self.transaction() as conn:
            imported = self._imported(conn, ids)
        native = self.native.get_question(ids)
        return [imported[qid] if qid in imported else q for qid, q in zip(ids, native)]

    def list_questions(self):
        with self.transaction() as conn:
            imported = self._imported(conn)
        return [q for q in self.native.list_questions() if q.id not in imported] + list(imported.values())

    def enrich(self):
        """(Re)compute text analytics for every committed catalog question.

        Run after a release is finalised and by `catalog_admin enrich`
        (backfill). Idempotent: rows are upserted; language_level is a quartile
        over the catalog, so the whole catalog is recomputed each time."""
        from services.catalog.analytics import VERSION, derive_text_analytics
        with self.transaction() as conn:
            rows = {r['id']: (r['raw'], r['hash']) for r in conn.execute(select(questions)).mappings()}
        # NLP runs outside any transaction
        derived = derive_text_analytics([project(raw) for raw, _ in rows.values()])
        written = 0
        with self.transaction() as conn:
            for question_id, values in derived.items():
                values_raw = json_text(values)
                source_hash = rows[question_id][1]
                old = self._one(conn, question_analytics, question_id=question_id)
                if old is None:
                    conn.execute(insert(question_analytics).values(
                        question_id=question_id, raw=values_raw, source_hash=source_hash, version=VERSION))
                elif (old['raw'], old['source_hash'], old['version']) != (values_raw, source_hash, VERSION):
                    conn.execute(update(question_analytics).where(
                        question_analytics.c.question_id == question_id).values(
                        raw=values_raw, source_hash=source_hash, version=VERSION))
                else:
                    continue
                written += 1
        return dict(questions=len(rows), updated=written, version=VERSION)

    def update_responses(self, student_id, responses):
        """Answers to catalog questions are stored by the native repository,
        whose Response table references its own question table (a MySQL
        foreign key). Give each answered catalog question a hidden native row
        first: id, skill, type and text only, no options or analytics. Reads
        keep resolving the id to the catalog question."""
        ids = sorted({str(r[2]) for r in responses})
        with self.transaction() as conn:
            imported = self._imported(conn, ids)
        if imported:
            present = dict(zip(imported, self.native.get_question(list(imported))))
            for question_id, question in imported.items():
                if present.get(question_id) is None:
                    self.native.add_question(
                        q_id=question_id, skill_cluster_id=question.skill_cluster_id,
                        question_type=question.question_type, question_text=question.question_text,
                        explanation='Atlas catalog question; content and grading live in the catalog.',
                        unit_id=question.unit_id, lesson_id=question.lesson_id)
        return self.native.update_responses(student_id, responses)

    def query(self, parameters):
        from services.storage.memory import InMemoryRepository
        from services.question_schema import resolve_attribute
        view = InMemoryRepository()
        conditions = [parameters] if isinstance(parameters, dict) else parameters or []
        with self.transaction() as conn:
            imported = self._imported(conn)

        def unknown(q, condition):
            name = resolve_attribute(condition.get('Attribute')) or str(condition.get('Attribute'))
            return name in vars(q.attrs) and getattr(q.attrs, name, None) is None

        def in_topic(q, condition):
            topic = condition.get('Topic')
            if topic is None or str(topic).lower() in ('general', 'all', 'skill_cluster_id'):
                return True
            skills = {str(s) for s in (getattr(q, 'skill_ids', None) or [])}
            return str(topic) == str(q.skill_cluster_id) or str(topic) in skills

        def passes(key, q):
            # A value the catalog record does not have yet (no author input,
            # not enriched) is unknown: it neither matches nor excludes. Only
            # the skill scope (Topic) of such a condition still applies.
            # (Excluding them dropped every catalog question for any student
            # with a treatment; the legacy helper would instead read them as 0.)
            known = [c for c in conditions if not unknown(q, c)]
            if not all(in_topic(q, c) for c in conditions if unknown(q, c)):
                return False
            if not known:
                return True
            view.questions = {key: q}
            return key in view.query(known)

        result = {key: q for key, q in self.native.query(parameters).items() if key not in imported}
        result.update({key: q for key, q in imported.items() if passes(key, q)})
        return result

    def add_question(self, **kwargs):
        question_id = kwargs.get('q_id')
        if not question_id:
            return self.native.add_question(**kwargs)
        kind = {'mcq': 'choices', 'ordering': 'items', 'matching': 'pairs',
                'drag_drop': 'options'}.get(str(kwargs.get('question_type', '')).lower())
        option_ids = [o.get('option_id') if isinstance(o, dict) else o.option_id for o in (kwargs.get('options') or [])]
        # Reserve ownership before calling a potentially separate native DB. An
        # ambiguous native commit must fail closed, never free a reserved identity.
        with self.transaction() as conn:
            v.require(self._one(conn, questions, id=question_id) is None, 'Catalog questions are immutable; publish a revision.', 409)
            if self._one(conn, children, kind='native-question', id=question_id) is None:
                conn.execute(insert(children).values(kind='native-question', id=question_id, question_id=question_id))
            for answer_id in option_ids:
                if not answer_id:
                    continue
                owners = conn.execute(select(children).where(children.c.id == answer_id).with_for_update()).mappings().all()
                v.require(not any(o['question_id'] != question_id and (kind is None or o['kind'] in (kind, 'untyped')) for o in owners), 'Answer ID belongs to another question.', 409)
                owner = self._one(conn, children, kind=kind or 'untyped', id=answer_id)
                if owner is None:
                    conn.execute(insert(children).values(kind=kind or 'untyped', id=answer_id, question_id=question_id))
        return self.native.add_question(**kwargs)

    def update_question_attributes(self, q_id, attributes):
        with self.transaction() as conn:
            v.require(self._one(conn, questions, id=q_id) is None, 'Catalog analytics enrichment is not yet available.', 409)
        return self.native.update_question_attributes(q_id, attributes)

    def get_asset(self, image_id):
        with self.transaction() as conn:
            row = self._one(conn, assets, id=image_id)
            return row['bytes'] if row else None

    def _reference(self, item_id, kind):
        with self.transaction() as conn:
            row = self._one(conn, references, id=item_id, kind=kind)
            return json.loads(row['raw']) if row else None

    def get_unit(self, unit_id):
        from services.Entities import Unit
        item = self._reference(unit_id, 'unit')
        if item is None:
            return self.native.get_unit(unit_id)
        context = self._reference(item['contextId'], 'context')
        return Unit(unit_id=unit_id, unit_version_id=unit_id, unit_name=item['title'], language=context['language'], curriculum=context['curriculum'], grade=str(context['grade']))

    def get_lesson(self, lesson_id):
        from services.Entities import Lesson
        item = self._reference(lesson_id, 'lesson')
        return Lesson(lesson_id=lesson_id, lesson_version_id=lesson_id, unit_id=item['unitId'], lesson_name=item['title']) if item else self.native.get_lesson(lesson_id)

    def get_skill(self, skill_id):
        from services.Entities import SkillCluster
        item = self._reference(skill_id, 'skill')
        if item is None:
            return self.native.get_skill(skill_id)
        lesson = self._reference(item['lessonId'], 'lesson')
        native = self.native.get_skill(skill_id)
        return SkillCluster(skill_cluster_id=skill_id, skill_cluster_version_id=skill_id, lesson_id=item['lessonId'], unit_id=lesson['unitId'], skill_cluster_content=item['name'], similar_skills=native.get_similar() if native is not None else [])
