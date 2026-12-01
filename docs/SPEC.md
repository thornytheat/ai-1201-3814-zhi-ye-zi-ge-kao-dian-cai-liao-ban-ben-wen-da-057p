# 职业资格考点材料版本问答的请求和发布契约

## ask-materials 请求字段

| 字段 | 类型 | 样例 |
|---|---|---|
| `center` | 业务范围编码 | `beacon-campus` |
| `subject` | 稳定业务主体编码 | `preview-operator` |
| `text` | 查询原文，最多 1000 字符 | `补交` |
| `at` | 含时区偏移的时间，仅值班回放使用 | `2030-06-05T14:00:00Z` |
| `request_id` | 当期幂等键，可选 | `desk-preview` |
| `limit` | 1 到 30 条 | `3` |

`facts` 接受下表字段，数字必须有限，时间统一转为 UTC。`!` 或 `-` 可在单独的检索词前表示排除。普通查询的业务时点由服务器确定。

| 业务字段 | 类型 | 示例 |
|---|---|---|
| `exam_type` | `text` | `"building-tech"` |
| `candidate_track` | `text` | `"ordinary"` |
| `phase` | `text` | `"supplement"` |

## 状态与生效

`publication` 唯一标记一张变更单，`expected_cursor` 是发单时查询到的记录游标。`changes` 包含 `put` 和 `delete` 操作。`notice` 是主记录类型，属性明细可查看 `sample_data/notice-opening.json`。`alias` 指向主记录，`signal` 保存上游观测，`block` 保存独立运行禁用。一个变更单内同一记录只接受一次。非法普通录入按行隔离，破损停用命令使整张变更单回滚。

发布和代际切换串行提交。`generation` 表示被读到的目录，`cursor` 表示最近成功的目录写操作。切换旧代际时当前停用登记仍然生效。`valid_from` 包含起始时点，`valid_until` 到达即失效。读取方先锁定一个发布视图，再沿检索、资质判断、结果编排及回执写入传递版本。

## 结果

正常动作 `cite-enrollment-materials` 会返回 `materials_citations` 及入选来源。无法自动裁决时返回 `refer-to-exam-office`，`reasons` 按业务拒绝原因汇总。回执绑定主体、即时授权组和发布游标，重试相同幂等键可凭回执复现当期决策。`as_of` 为决策时点，`decision_window` 列明复核截止时点。授权变化、运行禁用生效或回执到期后，重新查询需要使用新的幂等键。

## 考生补交说明

回执中的 `candidate_statement` 是可直接转交考生的说明，只由公开发布记录汇编。带 `groups` 的记录属于内部手册，即使查询由具备该组的值班员代查，也不得参与召回与排序。每条 `requirements` 标注 `status`：`confirmed` 附当期公开原文 `quote` 与修订号 `notice_revision`；公开文本仅列材料名而缺少适用条件的条目标为 `pending`（`status_label` 为“待复核”，`missing_public_basis` 列出缺失字段），并与可确认条目并列给出，不因个别条目待复核而整体搁置；`clarify` 表示考生尚需补充的报考事实。`lines` 为逐条中文说明，可原样转交。

## 授权规则变更

授权组按主体记录为只增不减的 `authorization_epoch`。回执、会话上下文、活动汇总和签收历史均绑定当期的授权世代。同一主体的授权规则更新后，旧回执与续问语境一并失效；恢复原授权只会得到更高的世代，不能复活任何旧回执。

值班签收可调用 `POST /notice/receipts/{identity}/acknowledge-materials?scope=beacon-campus`，请求体为 `{"choice":"候选标识"}`。调用者须具备当期回执的主体和授权组。服务保存首次签收时间、回执版本及业务证据。
