---
id: R01
title: 预留数量必须为正整数
scope: inventory.reserve
status: active
revision: 1
source: PRD-inventory-v1#quantity
---

申请预留的 `quantity` 必须是大于零的整数。
零、负数、小数、布尔值和字符串均返回 `INVALID_QUANTITY`，`reservation_id` 为 `null`，且不改变库存、不创建预留记录。
