# 科学馆现场讲解服务

带班讲解员把展项讲词和必要静默校进当天的讲解窗口。控台发出正式指令，终端按实际执行顺序记录讲词与静默，再把实播回报交给控台。接班员领取固定交班单，凭原件身份了解还要等哪笔指令或回报。服务记录现场办理事实，讲解音频由现场另行处理。

## 本地运行

需要 Python 3.11 和标准库。完整正常回归由交付环境提供的标准入口运行。

```sh
python3 -B check_project.py
```

也可直接发现同一套 unittest，或运行会自动创建和清理临时库的正常样例。

```sh
python3 -B -m unittest discover -s tests -t . -v
python3 -B demo.py
```

启动持续运行的本机服务。

```sh
python3 -B -m sessions.http --data-dir ./museum-data --port 8080 --terminal hall-a
```

`--terminal` 可重复指定。不指定时登记 `hall-a`。停止后用相同目录启动可继续办理。初始化仅补建缺失的表、索引和指定终端配置，保留原有数据。应用在一个本地服务进程内协调同一场次的发令、接令、实播和结场。每条业务历史由各自的 SQLite 库提交，交班读取不持有场次写入锁。

## HTTP 接口

POST 请求体是 JSON 对象。下表给出各接口消费的字段。标识为非空字符串，路径中的标识按 URL 路径段编码。所有成功请求返回 HTTP 200 和 JSON。错误响应为 `{"error":"错误代码"}`，400 表示输入无效，404 表示查询的记录不存在，409 表示业务冲突，503 表示存储操作失败。

| 方法和路径 | 请求 | 成功结果 |
| --- | --- | --- |
| POST `/revisions` | `script_id`, `revision_id`, `segments`。段含 `segment_id`, `kind`, `beats`, `text`。`speech` 需要非空讲词，`silence` 的 `text` 可省略或为空串 | 固定修订和原段序 |
| GET `/revisions/{id}` | 修订号 | 原修订 |
| POST `/proofs` | `revision_id`, `window` | `proof_id`、逐段 `start` 和 `end`、`total` 及 `window` |
| POST `/sessions` | `session_id`, `proof_id`, `terminal_id` | 固定 `program`、绑定终端、场次 `status` 和 `summary` |
| GET `/sessions/{id}` | 场次号 | 固定节目及当前场次状态 |
| POST `/commands` | `session_id`, `segment_id`, `request_id` | 原指令。`command_id` 是该请求号，`seq` 是控台提交序 |
| POST `/plays` | `session_id`, `terminal_id`, `command_id` | 原 `performance_id`、`actual_order`、拍段和冻结段内容 |
| POST `/reports` | `performance_id` | 含 `report_id`, `session_id`, `terminal_id`, `command_id`, `performance_id` 的终端原件 |
| POST `/report-receipts` | `session_id`, `report`。`report` 是上一步的完整原件 | 已正式实收的原件身份和出处 |
| POST `/confirmations` | `session_id`, `report_id` | 值班确认及其引用的实收位置 `receipt_seq` |
| POST `/handovers` | `session_id`, `handover_id` | 状态为 `issued` 的固定单，包括 `control`、`playback` 和 `in_flight` |
| GET `/handovers/{id}` | 取单号 | 原固定单 |
| POST `/sessions/{id}/close` | 空对象 `{}` | 状态为 `closed` 的原场次及固定实播摘要 |

修订号、场次号、请求号和取单号在服务内各自唯一。同号同参复领对应结果，同号异参返回 409。不存在的校样或终端不能开场。冻结稿外的段不能发令。错场、错终端、改动过的原回报和未实收确认均拒绝。已关闭场次仍可复领原指令及原实播，首次发令和首次实播要求场次在办。

## 一班讲解的核对口径

1. 登记一段 2 拍讲词、一段 1 拍静默和一段 2 拍讲词。段号唯一，段长及申请窗口必须是正整数。
2. 校样使用登记顺序，从第 0 拍计算半开区间 `[0,2)`、`[2,3)`、`[3,5)`。窗口 5 拍恰好容纳，窗口 4 拍返回 `window_exceeded`。
3. 凭成功校样开场。后续稿件修订有自己的身份，原场继续使用已固定的段及拍长。
4. 发出原指令，把指令号送到指定终端。实际拍轴按实播顺序累加，已接未播尚未占拍，重投已播指令复用原区间。校样约束开场窗口，实际拍轴记录现场累计。
5. 用实播号发出原回报，转交控台受理后确认。暂扣原件即可模拟延迟送达，同文新指令和原号重投可在同一场对照。
6. 取单时，两端按各自提交序返回本场的完整前缀。单内每项接收都能找到原发送，确认能追到实际实收和终端实播。`in_flight` 在 `control_to_play`、`play_to_control` 两个数组保全原消息、发送序和方向。每笔单内已发未收按原身份列一次。
7. 检查每笔实播均有对应原回报的正式确认再结场。已发但尚未实播的命令不占实际摘要。已结场后可查原摘要及旧交班单。
8. 用相同库重开并按原号领取。整单在签存提交后可见，签存失败的取单号返回未找到。
