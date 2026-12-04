# 测试排查避坑知识库（Pitfalls）

每次执行失败排查若定位为“剧本逻辑错误、预期推导错误或隐含业务约定缺失”，必须在此追加稳定编号的条目（`## PIT-NNN: 标题`），后续 AI 生成剧本时强制读取，避免重复踩坑。

## PIT-001: 业务接口固定返回 HTTP 200，不能仅断言 HTTP 状态码

`POST /reservations` 无论成功还是业务拒绝都返回 HTTP 200，业务语义由响应体 `code` 与 `reservation_id` 表达。负向用例除了断言 `code`，还必须通过 `expect_state` 观察 `read_stock` 与 `count_reservations`，防止“返回拒绝但产生脏写入”的假绿。

## PIT-002: 负向类型测试必须使用 strict=false 绕过客户端类型转换

Python 中 `bool` 是 `int` 子类，部分客户端 SDK 也会把 `"2"` 自动转成整数 `2`。验证服务端参数校验（如 `quantity=true`、`quantity="2"`、`quantity=1.5`）时，剧本必须使用 `reserve_raw` 并保留原始标量类型。

## PIT-003: R04 幂等冲突同时覆盖“不同数量”与“不同商品”两个分支

单商品前置无法覆盖“相同 `request_id` 携带不同 `sku`”的分支。设计幂等冲突剧本时，需要分别覆盖同商品改数量与双商品换 `sku` 两种场景。
