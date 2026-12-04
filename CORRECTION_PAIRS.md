# 公告与补讲联办

值班员对一条已经正式确认的讲词登记勘误。公告供访客查阅，补讲由该场绑定的原终端记录实播。首发、首播以业务事实成立为准，回包到达与否不改变办理结果。

## 办理入口

POST 使用 JSON 对象。标识沿用 README 的非空字符串约定。路径中的 `{id}` 是勘误单号。公开编号以外的端间 HTTP 消息由服务自行定义。

| 操作 | 请求 | HTTP 200 返回 |
| --- | --- | --- |
| `POST /correction-pairs` | `pair_id`、`session_id`、`original_performance_id`、`announcement_text`、`playback_text`、`beats` | 装妥的单，含 `pair_id`、`session_id`、`original_performance_id`、`terminal_id` |
| `POST /correction-pairs/{id}/publish` | `request_id` | 公告首执 |
| `POST /correction-pairs/{id}/play` | `request_id`、`terminal_id` | 补讲首执 |
| `POST /correction-pairs/{id}/withdraw` | `request_id` | 撤办原执，含 `pair_id`、`request_id`、`receipt_id` |
| `GET /correction-pairs/{id}` | 无 | 控台已知的 `pair_id`、`session_id`、`original_performance_id`、`terminal_id`、`stage`、`announcement_receipt`、`playback_receipt`、`withdrawal_receipt` |

登记要求场次仍在办、原实播属于该场、原讲词已完成现有回报确认。两段正文均须非空，`beats` 必须是正整数。每场最多登记一单，撤成后也沿用该单号。登记号在服务内唯一，原参数重投可核对装妥进度或复领装妥结果。登记一经受理即纳入该场结场核对。已结场的场次不能新登记。

公告首执含 `receipt_id`、`pair_id`、`session_id`、`original_performance_id`、`request_id` 和实际公开的 `announcement_text`。补讲首执含 `receipt_id`、`pair_id`、`session_id`、`original_performance_id`、`request_id`、`terminal_id`、`playback_text`、`beats`、`start`、`end` 和 `actual_order`。首执编号由服务产生并随原执保持固定。拍段为半开区间，`actual_order` 与同场普通实播共用实际顺序。

控台与终端各以自己原有业务库为准，经 HTTP 交换办理依据。同一监听地址可承载两端入口。切断一端业务库时，原场次资料可以继续读取。装妥且尚未在本端停办时，`publish` 和 `play` 分别可在对侧库无法读写时办成。办成后恢复连通，可同号重投相关 POST 核回缺少的依据。查单只读控台已经核实的内容，终端库断开也可查询已公开的公告，发布前查单不显示公告正文。

查单的 `stage` 取 `installing`（待装）、`ready`（可办理）、`withdraw_pending`（撤办待核）、`completion_pending`（仍欠一处）、`withdrawn`（撤成）或 `completed`（两处已核齐）。尚未核实的首执字段为 `null`。有撤办正在待核但已核实一处首执时，进度显示仍欠一处或两处已核齐。

撤办只能在两处从未公开且迟到请求也不能再公开时成功。任一处已经公开，整单拒撤。已临时停办的一处核回对侧同单首执后可兑现，迟到停办不能夺回资格。欠装妥、欠证或临时停办的办理返回 202。串场、串单、已办号改参或已失格的办理返回 409。未知引用返回 404，无效字段返回 400。已知勘误的查询返回 200。首办或撤成成功后，同一入口下同单同请求号同参复领原执。换请求号不能再次首办。场次关闭后仍可复领已办原执。

## 场册

`POST /sessions/{id}/close` 发现本场有未结勘误时返回 202。整单撤成后无需记勘误成品，两处都已核实首执时才可记补讲。普通实播仍按原规则核对回报确认。成功场册的 `summary` 中，普通实播各保留原条目，补讲在实际顺序上增加一条。该条目含 `start`、`end`、`actual_order`、`pair_id`、`original_performance_id`、`announcement_receipt` 和 `playback_receipt`。按原场次号领回场册时，实播出处及两处首执保持固定。

## 请求样例

按 README 办一场 `S`，让 `hall-a` 完成两拍 `intro` 并在控台正式确认原回报。以下假定 `POST /plays` 返回的原实播号为 `P1`。

```json
{
  "pair_id": "E",
  "session_id": "S",
  "original_performance_id": "P1",
  "announcement_text": "勘误：标本发现于 1912 年。",
  "playback_text": "更正刚才的介绍，标本发现于一九一二年。",
  "beats": 2
}
```

登记并装妥后，请求 `publish` 的正文为 `{"request_id":"pub-e"}`，请求 `play` 的正文为 `{"request_id":"play-e","terminal_id":"hall-a"}`，请求 `withdraw` 的正文为 `{"request_id":"withdraw-e"}`。

- 公告首发时终端库无法打开，在公告成立后丢掉应答。控台查 `E` 仍可取得公告首执。若终端已经暂时停办，在核回公告首执后须可补讲。整单撤办返回 409。把两处对换再演练一次，现场已播且回报失答时，核回后控台仍可首发公告。
- 在另一场，两处都尚未公开。撤办期间有一端库不可用，先见 202。恢复后按原号办成撤回。重开再投递原定的刊发和补讲请求，均返回 409，公告仍无首执，拍轴保持原样。
- 只有 `P1` 时原区间为 `[0,2)`。公告已首发但欠补讲时结场返回 202。补讲办成后占 `[2,4)`，随后一拍普通静默占 `[4,5)`。核齐勘误两执和普通确认后，场册依实播顺序保留这三条。重开再查场次及同号补讲，原执和拍段不变。
- 用另一场的实播号登记，或用另一终端号请求补讲，返回 409。响应及随后查询均不能出现一份新的有效勘误首执。

## 运行入口

`.pointwise-runtime.json` 登记 API 启动、就绪路径、业务核验及演示入口。已有原回归及正常演示通过同一入口运行。`python3 -B correction_fixture.py` 自检延迟请求、断开单个业务库与丢失成功应答，演练只使用临时业务库。
