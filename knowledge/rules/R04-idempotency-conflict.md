---
id: R04
title: 同请求编号携带不同商品或数量返回幂等冲突
scope: inventory.reserve
status: active
revision: 1
source: PRD-inventory-v1#idempotency-conflict
---

相同 `request_id` 携带不同 `sku` 或不同 `quantity` 再次提交时，返回 `IDEMPOTENCY_CONFLICT` 且 `reservation_id` 为 `null`，保留原预留记录与原库存结果。
