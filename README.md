> 本地环境准备见 [RUNNING.md](RUNNING.md)。当前执行环境不提供 Docker，不要先尝试 `docker compose`。

# 职业资格考点材料版本问答

考点报名支持岗在系统中处理考生追问补交材料及考务内部版本的咨询。公开公告与内部手册独立鉴权。报名阶段转换后旧公告不可作为补交证据，歧义时询问考试类型。系统给出逐条引用当期公开材料要求的补交说明。

回执里的 `candidate_statement` 是给考生、可由值班员原样转交的补交说明，只用公开记录汇编；即使由有权限的值班员代查，内部手册也不参与召回和排序。每条确认的要求附当期公开原文与修订号，缺少公开依据的条目标为“待复核”，其余可确认条目照常给出。授权组变更后旧回执与续问语境一并失效，恢复原授权也不能复用。

## 启动

```sh
docker compose up -d --build
docker compose exec -T app examdesk status
docker compose exec -T app examdesk demo
docker compose exec -T app pytest -q
```

本机接口 [API 文档](http://localhost:18213/docs)。服务使用一个本地 SQLite 数据库，Docker 卷 `desk-state` 保存发布和业务回执。`demo` 使用临时库执行开库、提交、变更、复查和切换五步，打印 JSON。演示数据的业务时钟为 2030 年 6 月 5 日。

## 操作

```sh
docker compose exec -T app examdesk ask-materials --from sample_data/first-notice-request.json --groups notice-desk
docker compose exec -T app examdesk history
docker compose exec -T app examdesk publish --from sample_data/notice-change-notice.json
docker compose exec -T app examdesk switch --generation 1 --cursor 2
```

`publish` 接受 `--from -` 读取标准输入。退出码 2 表示业务字段无法验证，3 表示游标或幂等标记冲突，4 表示输入文件或状态库不可用。JSON 回执的主列表为 `materials_citations`。在已有数据的库中发布时，应先读取 `status` 并更新变更单里的 `expected_cursor`。

本地 Python 3.12 也可直接运行 `pip install -r requirements.txt`、`pip install --no-deps -e .`、`examdesk seed` 和 `examdesk demo`。默认数据库路径 `state/examdesk.sqlite`，可用环境变量 `APP_DB` 或 CLI `--db` 指定。

## HTTP 入口

`POST /notice/ask-materials` 接收查询。读取当期回执用 `GET /notice/receipts/{identity}?scope=beacon-campus`。写操作 `POST /notice/publications` 和 `POST /notice/edition-switch` 需要值班凭据。设置 `.env` 的 `APP_OPERATOR_TOKEN` 及授权组 `APP_OPERATOR_GROUPS` 后重建服务，传 `Authorization: Bearer <值班凭据>`。预览样例所需业务授权组为 `notice-desk`。

匿名查询使用 `public` 主体，只读取公开资料。`APP_READERS_JSON` 可配置令牌到 `subject` 和 `groups` 的映射。权限由服务端映射解析。值班端可固定 `at` 回放业务，普通查询由服务端取当前时间。本地 CLI 由持有数据库文件权限的操作者使用。
