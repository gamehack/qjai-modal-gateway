# QJAI Modal Gateway

潜界 AI 的 Serverless Modal Functions HTTP 调用适配层。自建 n8n 统一调度，Gateway 不负责定时或业务执行。

## MVP 范围

仅允许调用已验收的 qjai-agent-template / run_smoke。不支持任意函数名称、任意命令、模型调用或业务副作用。所有端点启用 Modal 原生 Proxy Auth；无常驻容器。

| Method | Path |
| --- | --- |
| GET | /v1/health |
| GET | /v1/agents |
| POST | /v1/jobs |
| GET | /v1/jobs/{job_id} |

POST JSON: `{"agent":"smoke","run_id":"unique-run-001","business_date":"2026-11-27"}`

返回 job_id（等于 run_id）、call_id（Modal fc-*）、status、agent、business_date。轮询以 job_id 为准。状态：submitted / pending / succeeded / failed / expired / unknown。unknown 需人工对账，禁止盲目重试。不存在的 job 返回 404。相同 run_id + 同参数复用记录，不同参数返回 409。

Modal Dict 只记录短期任务索引，原子预留防止同 run_id 重复提交；条目 7 天不访问会过期。预留与 spawn 不是同一事务，无法保证 exactly-once；如提交响应丢失且 Call ID 未写入，保留 unknown，不自动恢复。生产使用 Supabase 持久化与业务幂等。取消接口及额度监控在下一阶段实现。

## 测试与部署

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m unittest discover -s tests -v
```

GitHub Actions CI 自动测试；部署仅通过手动触发 Deploy and verify Gateway。先在此仓库配置 MODAL_TOKEN_ID / MODAL_TOKEN_SECRET（部署 API Token）及 MODAL_PROXY_KEY / MODAL_PROXY_SECRET（独立 Proxy Token）。不要把任何原始凭据提交至 Git。Modal 原生认证文档：https://modal.com/docs/guide/webhook-proxy-auth

部署工作流检查匿名请求被拒绝、健康检查、提交、重复提交、非法查询与远端结果。当前依赖直接版本固定，完整传递依赖锁定待后续完成。实际 Starter 权限与远端测试以运行日志为准。

业务模板：https://github.com/gamehack/qjai-agent-template
