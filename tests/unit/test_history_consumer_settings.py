import pytest

from server.match_history_consumer import ConsumerSettings, connection_parameters, main


def test_consumer_is_disabled_without_credentials_and_does_not_connect(monkeypatch):
    monkeypatch.delenv('MATCH_HISTORY_CONSUMER_ENABLED', raising=False)
    assert ConsumerSettings.from_environment({}).enabled is False
    assert main([]) == 0


def test_enabled_consumer_requires_environment_and_private_database_configuration():
    with pytest.raises(ValueError):
        ConsumerSettings.from_environment({'MATCH_HISTORY_CONSUMER_ENABLED': 'true'})


def test_valid_settings_apply_bounded_connection_timeouts():
    settings = ConsumerSettings.from_environment({
        'MATCH_HISTORY_CONSUMER_ENABLED': 'true',
        'MATCH_HISTORY_AMQP_URI': 'amqp://local:local@127.0.0.1/match-history-test',
        'MATCH_HISTORY_ENVIRONMENT': 'staging',
        'MATCH_HISTORY_INBOX_DATABASE_URL': 'sqlite:///inbox.db',
    })
    parameters = connection_parameters(settings)
    assert parameters.heartbeat == 30
    assert parameters.blocked_connection_timeout == 30
    assert parameters.socket_timeout == 10
    assert parameters.stack_timeout == 20
    assert parameters.connection_attempts == 1


def test_invalid_uri_error_does_not_echo_credentials():
    with pytest.raises(ValueError) as error:
        ConsumerSettings.from_environment({
            'MATCH_HISTORY_CONSUMER_ENABLED': 'true',
            'MATCH_HISTORY_AMQP_URI': 'https://private-user:private-password@example.com',
            'MATCH_HISTORY_ENVIRONMENT': 'staging',
            'MATCH_HISTORY_INBOX_DATABASE_URL': 'sqlite:///inbox.db',
        })
    assert 'private-password' not in str(error.value)


@pytest.mark.parametrize('enabled', ['true', 'false'])
def test_shared_database_requirement_rejects_container_local_sqlite_even_for_schema_init(enabled):
    with pytest.raises(ValueError):
        ConsumerSettings.from_environment({
            'MATCH_HISTORY_CONSUMER_ENABLED': enabled,
            'MATCH_HISTORY_AMQP_URI': 'amqp://local:local@127.0.0.1/match-history-test',
            'MATCH_HISTORY_ENVIRONMENT': 'staging',
            'MATCH_HISTORY_INBOX_DATABASE_URL': 'sqlite:///inbox.db',
            'MATCH_HISTORY_REQUIRE_SHARED_DATABASE': 'true',
        }, require_database=True)


def test_shared_database_requirement_accepts_mysql_without_opening_a_connection():
    settings = ConsumerSettings.from_environment({
        'MATCH_HISTORY_CONSUMER_ENABLED': 'true',
        'MATCH_HISTORY_AMQP_URI': 'amqp://local:local@127.0.0.1/match-history-test',
        'MATCH_HISTORY_ENVIRONMENT': 'staging',
        'MATCH_HISTORY_INBOX_DATABASE_URL': 'mysql+pymysql://local:local@127.0.0.1/receipt',
        'MATCH_HISTORY_REQUIRE_SHARED_DATABASE': 'true',
    })
    assert settings.database_url.get_backend_name() == 'mysql'


def test_invalid_shared_database_flag_is_rejected():
    with pytest.raises(ValueError):
        ConsumerSettings.from_environment({'MATCH_HISTORY_REQUIRE_SHARED_DATABASE': 'sometimes'})
