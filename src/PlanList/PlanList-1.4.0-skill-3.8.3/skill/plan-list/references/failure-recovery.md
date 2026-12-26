# PlanList 故障恢复

用于故障演练、连接失败、并发冲突和审计包损坏后的安全恢复。核心原则是先证明边界，再建立基线，
只在副本上注入故障，最后用正常读取、导出和离线验证证明工作区仍可继续。

## 硬边界

- 不直接改 SQLite、WAL、备份、导出或审计包来“修复”故障。
- 不在唯一的好审计包上篡改或删除文件；先复制到隔离的故障目录。
- restore 会覆盖当前账本；未展示具体备份并取得用户明确确认时禁止调用。
- workspace 不匹配、schema 不支持或结构检查失败时停止，不连接其他 `.planlist` 碰运气。
- API 不可达时停止写入；恢复连接后仍需重新证明 workspace 身份。

## 建立基线

故障注入前按顺序完成：

1. `runtime_probe` 返回 `api_ready`，或用明确 runtime 启动后复探成功。
2. `GET /health` 为 `integrity: "ok"`。
3. `GET /workspace` 的 `workspace_path` 等于当前工程，`schema_version` 为 `3`。
4. `GET /workspace/check` 返回 `structure.ok: true`。
5. 用显式 `--topic-ref` 或 `--space-ref` 导出**只读预览审计包**，再运行
   `verify_audit_bundle.py`，成功退出且 `checks_passed == checks_total`。故障基线演练不要
   使用默认正式模式，因为正式模式会封存 Stage 与 Topic。
6. 读取并保存稳定 ID/ref、Space revision、焦点、状态、关系数量和关键内容，计算快照哈希。

故障后的“未破坏”必须由同一组读取和哈希再次证明，不能只凭没有明显报错。

## 五类故障

| 故障 | 预期失败 | 恢复动作 |
| --- | --- | --- |
| Workspace 不匹配 | probe 退出 `3`、`status=workspace_mismatch`；exporter 退出 `3`、`error.code=workspace_mismatch` | 立即停止写入，重新选择或提供当前工程；复探成功后再继续 |
| Revision 过期 | URL 级写入通常 HTTP `409`、`entry.revision_conflict`；导出预检为退出 `2`、`revision_mismatch` | 重新读取目标和 Space revision，确认意图未变后用新 revision 重试一次 |
| API 不可达 | exporter 退出 `1`、通常 `api.unreachable`；输出目录不应发布 | 恢复本次拥有的进程或正确 URL，重新 probe、health、workspace、check 后再执行 |
| 不可变文件篡改 | verifier 退出 `1`、`audit_verify.file_size_mismatch` 或 `file_hash_mismatch` | 隔离故障副本，保留原始包，从 API 重新导出或使用已核实原件 |
| 审计包缺文件 | verifier 退出 `1`、`audit_verify.file_set_invalid` | 隔离故障副本，保留剩余文件用于取证；不要在副本中补一个猜测文件 |
| 多活动 Stage | 默认正式导出退出 `2`、`stage.selection_required`；不封存任何对象 | 列出候选，由用户选择后以 `--stage-ref` 重试 |
| 正式封口后本地打包失败 | seal API 已成功而脚本未发布目录；Stage 已封存、活跃 Topic 已封存、下一 Stage 已创建 | 先读 Stage `/stages/{id}`；用同一 `--stage-ref` 重建审计包，禁止再次封口或猜测另起 Stage |

其他包故障：

| 错误码 | 含义 | 动作 |
| --- | --- | --- |
| `audit_verify.jsonl_invalid` | JSONL 无法解析 | 隔离副本，重导或取回可信原件 |
| `audit_verify.file_manifest_invalid` | manifest 文件清单不完整 | 隔离副本，不手工改 manifest |
| `audit_verify.coverage_invalid` | coverage 或逐项覆盖失败 | 视为未验证，重导 |
| `audit_verify.source_zip_invalid` | ZIP 或内部 manifest 损坏 | 隔离副本，重导 |
| `audit_verify.workspace_mismatch` | 包内 workspace 与期望路径不一致 | 停止；确认是否拿错工程 |
| `audit_verify.stage_closure_invalid` | Stage policy、revision、Topic 集合或 closure 不一致 | 视为未验证；隔离副本，从服务器已封存快照重建并复核 |
| `audit_verify.stage_topics_not_sealed` | 正式 Stage 快照里出现未封存 Topic | 视为未通过；停止下游写入，核对 Stage 快照与 API 状态 |
| `audit_verify.review_incomplete` | `--require-review-complete` 下仍有未完成核查项 | 按 `incomplete_check_ids` 补齐 verdict、evidence/notes 和更新需求；不要绕过门禁 |

## 正式阶段封口的不可逆边界

默认导出不是只读操作：`POST /stages/{id}/seal` 成功后 Stage 和全部活跃 Topic 立即封存，
并创建/切换到下一 Stage。脚本除首次预检 `revision_mismatch` 外，若并发修改发生在预检与
seal 之间，API 会返回 `entry.revision_conflict`；此时重读状态，不能盲目重试旧意图。

如果服务器已封口但本地失败，不需要也不能“回滚封口”。恢复路径只有：

1. 读取 Stage，确认 `status=sealed` 并记录 `sealed_revision` 与 `sealed_snapshot_id`。
2. 用同一 `--stage-ref` 重跑 `export_audit_bundle.py`，从既有快照重建审计包。
3. 运行离线 verifier，确认正式 policy、Stage closure 和全部哈希。
4. 仅当用户明确要重新编辑旧主题时，才逐个 `unarchive` Topic 并在新 Stage 继续；这不会
   改写旧 Stage 快照。

重建到新目录时，`manifest.json` 的 `generated_at`、`extraction.reused` 与
`closure.stage_sealed_now` 会不同于首次导出，因此不能用 manifest 文件自哈希判断快照是否
复用；应比较 `extraction_id`、content/file/ZIP 哈希及不可变审计文件哈希。

## 故障副本

每个演练使用独立目录：

```text
<isolated-workspace>/
|-- baseline/                 原始审计包，只读
|-- fault-bundles/
|   |-- tampered/             baseline 的副本，仅改这里
|   `-- missing/              baseline 的副本，只在副本内移走文件
`-- evidence/                 错误响应、哈希和复放结果
```

记录原件的 `manifest.json`、不可变文件和 source ZIP 哈希。故障发生后再次验证 baseline；原件仍应
全部通过。

## 每次故障后的门禁

1. 记录 HTTP status、稳定 `error.code`、脚本退出码和是否发布了半成品。
2. 重新读取 `/health`、`/workspace` 和 `/workspace/check`。
3. 对比故障前后的稳定 ID/ref、revision、焦点、状态和关系。
4. 用可信原件运行 verifier，或重新导出一个新 revision 并验证。
5. 确认本次启动的 PID 消失、端口关闭，未启动的服务不受影响。

任一门禁失败时停止继续注入，先报告当前状态和恢复选择。

## 防误写

- 所有写请求要求唯一 `request_id`；不要为不同意图复用同一 ID。
- 并发敏感写入传 `expected_revision`；冲突后重读，不盲重试。
- 删除、归档和恢复前展示影响；备份完全由用户决定。
- 审计包中的 `review-sheet.jsonl` 可以填写处理字段，但不要改 `audit_id`、`resource_ref` 或
  `source_sha256`。
- 下游实例完成核查后运行
  `verify_audit_bundle.py --require-review-complete`；只有 `review_complete: true` 才可交给
  后续长期资源写入流程。

## Windows 中文请求

PowerShell、控制台代码页和 Python stdin 可能使用不同编码。需要写入中文标题或正文时：

- 设置 `$env:PYTHONUTF8="1"`，并统一控制台输入输出为 UTF-8；或
- 把请求对象写成明确 UTF-8 的 JSON 文件，再以 `application/json; charset=utf-8` 发送；或
- 在 JSON 中使用 `\u` 转义。

避免把含中文的 Python 源码直接通过管道传给另一个 Python 进程，除非已显式验证两端编码。发现
乱码时停止继续写入，用新 `request_id` 修正目标并重新读取核对。

## 脚本退出码

| 脚本 | 退出码 | 含义 |
| --- | --- | --- |
| `runtime_probe.py` | `0` | `api_ready` 或 `launch_required` |
| `runtime_probe.py` | `2` | runtime 未找到或无效 |
| `runtime_probe.py` | `3` | workspace 不匹配 |
| `export_audit_bundle.py` | `0` | `created` 或 `already_exists`（正式包可能已执行一次阶段封口） |
| `export_audit_bundle.py` | `1` | API、完整性、封口后检查、审计或内部操作失败；先核对服务器是否已封口 |
| `export_audit_bundle.py` | `2` | 参数、schema、Stage/Topic 选择或 revision 预检失败 |
| `export_audit_bundle.py` | `3` | workspace 不匹配 |
| `verify_audit_bundle.py` | `0` | 验证通过 |
| `verify_audit_bundle.py` | `1` | 验证失败或内部错误 |

机器自动化优先使用稳定 `status`/`error.code`，退出码作为进程级分支。
