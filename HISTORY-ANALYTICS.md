# Backend match analytics worker

The receipt worker still owns acknowledgement and durable deduplication. A separate worker on this branch runs the learning engine for received histories. The earlier handoff describes the receipt-only implementation.

1. Use separate MySQL databases, catalog storage, broker virtual hosts and credentials for each environment. Run the existing native migrations, procedures, indexes, diagnostic thresholds, pre-hint seeds and catalog initialization.
2. Initialize the inbox with `python -m server.match_history_consumer --init-db` and the reply table with `python -m server.history_analytics_worker --init-db`. The analytics worker uses the native MySQL database. The history inbox must be in the same database.
3. Start the receiver with `python -m server.match_history_consumer` and its existing settings. Run one analytics writer per environment with `python -m server.history_analytics_worker`. Supply the same environment identity through `MATCH_HISTORY_ENVIRONMENT` and `CATALOG_ENVIRONMENT`. Use the catalog configuration, native DB settings, `STORAGE_MODE=mysql`, `ANALYTICS_MODE=bkt_language` and a dedicated `ANALYTICS_AMQP_URI`. The catalog repository reads reference rows using locking reads. Its database role must support those reads.
4. Bind durable queue `sprintlabs.backend-results` to topic exchange `sprintlabs.results` with key `student.match-analytics.completed.v1`. Route rejected results to `sprintlabs.dead-letter`. Enable the corresponding backend receiver. Provision topic and queue permissions separately for each role. Keep all connection values outside Git.
5. Inspect the inbox by status, the reply table by PublishedAt, and the corresponding backend receipt. The worker preserves raw events and links replies by the original eventId. It does not need emails or account passwords.

A typed question missing from Atlas waits in `awaiting_catalog` for a one-minute retry. An event with no eligible selections stays `incomplete`. Processing failures roll back and retry after five minutes. A partial event skips unavailable selections and reports skippedAnswers. The same player gets a deterministic, database-local student ID. BKT updates on a processed match. Only language diagnosis is enabled in the release configuration. Unknown stress, timeout and hints stay null in the native Response table.

Run `python -m pytest tests/unit/test_history_analytics.py -q` to check response conversion, rollback and duplicate delivery. The December 18 isolated MySQL and RabbitMQ test verified two players, a duplicate send, duplicate replies, a repeated question and a third player whose missing question became available later. It ended with 103 responses and three replies. Avoid inserting synthetic student records into production.

