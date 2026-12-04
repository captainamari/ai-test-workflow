---
id: R03
title: 同请求编号同参数重复提交保持幂等
scope: inventory.reserve
status: active
revision: 1
source: PRD-inventory-v1#idempotency-replay
---

相同 `request_id` 且携带相同 `sku` 与 `quantity` 重复提交时，返回 `OK` 与原 `reservation_id`，不重复扣减库存，也不增加新的预留记录。
