"""Real-MySQL fixtures.

These tests create and DROP their own databases, so they only run when a
disposable MySQL server is named explicitly:

    MYSQL_TEST_HOST=127.0.0.1 MYSQL_TEST_PORT=3306 \
    MYSQL_TEST_USER=root MYSQL_TEST_PASSWORD=... pytest tests/db -m mysql

Every database is named `sprintlab_test_<random>` and only those are ever
dropped. As a second guard the suite refuses to run against the deploy
host (DB_HOST) or the known staging/production hosts.
"""
from __future__ import annotations

import os
import socket
import uuid

import pymysql
import pytest

from services.storage.scripts.db_config import DBConfig

PROTECTED_HOSTS = {'api.noxed.tech', 'noxed.ddns.net',
                   'learning-intelligence-staging-api.noxed.tech'}
DB_PREFIX = 'sprintlab_test_'


def _resolve(host: str) -> set[str]:
    try:
        return {info[4][0] for info in socket.getaddrinfo(host, None)}
    except OSError:
        return set()


def _server_config() -> dict | None:
    host = os.getenv('MYSQL_TEST_HOST')
    if not host:
        return None
    return {
        'host': host,
        'port': int(os.getenv('MYSQL_TEST_PORT', '3306')),
        'user': os.getenv('MYSQL_TEST_USER', 'root'),
        'password': os.getenv('MYSQL_TEST_PASSWORD', ''),
    }


def _assert_disposable(host: str) -> None:
    protected = set(PROTECTED_HOSTS)
    deploy_host = os.getenv('DB_HOST_DEPLOY') or os.getenv('DB_HOST')
    if deploy_host and deploy_host != host:
        protected.add(deploy_host)
    protected_ips = set().union(*(_resolve(h) for h in protected))
    if host in protected or _resolve(host) & protected_ips:
        pytest.exit(f'refusing to run destructive DB tests against {host}', returncode=2)


def pytest_collection_modifyitems(config, items):
    if _server_config() is not None:
        return
    skip = pytest.mark.skip(reason='set MYSQL_TEST_HOST to run real-MySQL tests')
    for item in items:
        if 'mysql' in item.keywords:
            item.add_marker(skip)


@pytest.fixture(scope='session')
def mysql_server():
    cfg = _server_config()
    if cfg is None:
        pytest.skip('set MYSQL_TEST_HOST to run real-MySQL tests')
    _assert_disposable(cfg['host'])
    return cfg


def _admin(cfg):
    return pymysql.connect(host=cfg['host'], port=cfg['port'], user=cfg['user'],
                           password=cfg['password'], autocommit=True,
                           cursorclass=pymysql.cursors.DictCursor)


@pytest.fixture
def test_db(mysql_server, monkeypatch):
    """A fresh, empty database name; the storage scripts and the repository
    read DB_* from the environment, so point those at it."""
    name = DB_PREFIX + uuid.uuid4().hex[:12]
    assert name.startswith(DB_PREFIX)
    for key, value in {
        'DB_HOST': mysql_server['host'], 'DB_PORT': str(mysql_server['port']),
        'DB_USER': mysql_server['user'], 'DB_PASSWORD': mysql_server['password'],
        'DB_NAME': name,
    }.items():
        monkeypatch.setenv(key, value)
    cfg = DBConfig.from_values()
    yield cfg
    conn = _admin(mysql_server)
    try:
        with conn.cursor() as cursor:
            if name.startswith(DB_PREFIX):
                cursor.execute(f'DROP DATABASE IF EXISTS `{name}`')
    finally:
        conn.close()


@pytest.fixture
def create_database(mysql_server):
    def _create(name: str) -> None:
        assert name.startswith(DB_PREFIX)
        conn = _admin(mysql_server)
        try:
            with conn.cursor() as cursor:
                cursor.execute(
                    f'CREATE DATABASE `{name}` CHARACTER SET utf8mb4 '
                    'COLLATE utf8mb4_0900_ai_ci')
        finally:
            conn.close()
    return _create
