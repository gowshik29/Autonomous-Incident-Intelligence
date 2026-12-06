# Runbook: RabbitMQ Message Queue Backlog and Notification Consumer Lag

## Service Scope
`rabbitmq-broker`, `notification-service`, `payment-service`

## Symptoms and Detection
- RabbitMQ queue depth `rabbitmq_queue_messages_ready{queue="payment.notifications"}` exceeds 5,000 messages and grows monotonically.
- Dead-letter queue `payment.notifications.dlq` accumulating poisoned messages (`ERR_NOTIFICATION_WEBHOOK_429` or `ERR_SCHEMA_DESERIALIZATION`).
- `notification-service` logs show consumer prefetch stalled or `AMQPChannelClosedException`.
- Upstream `payment-service` experiences publish backpressure if RabbitMQ hits memory high watermark (`vm_memory_high_watermark`).

## Diagnostic Steps
1. Check `rabbitmq_queue_consumers` count: if `0`, `notification-service` workers have crashed or lost AMQP heartbeat.
2. Inspect DLQ payload headers for poison-pill messages causing infinite requeue loops.
3. Verify `notification-service` memory and outbound webhook latency.

## Safe Remediation Procedure (Risk: MEDIUM)
1. **Prerequisite:** Verify `rabbitmq-broker` disk free space > 15% and isolate poison-pill messages into DLQ.
2. Execute approved `drain_sim_dlq` to quarantine malformed events and prevent retry loops.
3. Execute approved `restart_sim_service` on `notification-service` (or scale consumer concurrency) to resume queue consumption.

## Rollback Plan
Pause DLQ replay if downstream webhook error rate exceeds 5%, keeping messages safely parked in durable DLQ storage.

## Verification Criteria
- Queue depth decreases steadily (`drain_rate > publish_rate`) and returns below 500 messages.
- RabbitMQ memory alarm clears and `payment-service` publish latency returns below 15 ms.
