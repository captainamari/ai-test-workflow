---
id: R02
title: 库存充足扣减并建单，不足则拒绝且无副作用
scope: inventory.reserve
status: active
revision: 1
source: PRD-inventory-v1#stock-check
---

当商品可用库存大于或等于申请数量时，返回 `OK` 及非空 `reservation_id`，扣减对应库存并创建 1 条预留记录。
当可用库存小于申请数量时，返回 `INSUFFICIENT_STOCK` 且 `reservation_id` 为 `null`，库存不变且不创建预留记录。
