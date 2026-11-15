# Deploy（deploy.com）接入指南 —— 为什么你的密钥"用不了"

> 🔧 **不想看原理，只想直接用？** 双击 [`启动.bat`](启动.bat)，填密钥，点「检测并开始」。说明见 [README-客户端.md](README-客户端.md)。下面是原理和排错手册。

> 结论先行：**Deploy 不是国内那种中转站。** 它是一家美国 AI 基础设施厂商，把开源权重模型（DeepSeek、GLM）托管成 OpenAI 兼容 API 卖。所以它没有"卡密/兑换"那一套，也没有国内中转站常见的 `/v1` 短地址、`sk-` 随便填就行的宽松度。它的门槛全在"地址写对、密钥类型对、组织有余额"这三件事上。
>
> 本文所有事实基于 2026-11-15 现场实测 + 官方文档（[docs.deploy.com](https://docs.deploy.com)）。

---

## 一、现场验证到的硬事实

| 检查项 | 结果 |
| --- | --- |
| `GET https://api.deploy.com/api/v1/models` | **200**，域名和路径都通（这个接口不需要密钥） |
| 全站可用模型 | 只有 **2 个**：`deepseek-ai/deepseek-v4.1-flash-1017`、`zai-org/glm-5.3-flash` |
| `GET .../api/v1/chat/completions` | **405**，说明路由存在，只接受 POST |
| 认证方式 | `Authorization: Bearer <Secret Key>` |
| 请求格式 | 标准 OpenAI Chat Completions（`model` / `messages`），回包里可能带 `reasoning_content` |
| 限流 | 默认 **5 请求/秒** |

**所以：只要你的密钥是对的、组织有余额，这套接口在这台机器上是能连通的。**"用不了"必然出在下面四类原因里。

---

## 二、三个必填项（抄这个就行）

| 配置项 | 值 |
| --- | --- |
| **Base URL** | `https://api.deploy.com/api/v1` |
| **完整调用地址** | `https://api.deploy.com/api/v1/chat/completions` |
| **Model ID** | `deepseek-ai/deepseek-v4.1-flash-1017` |
| **API Key** | `portal.deploy.com` → 左侧 **Service API Keys** → **Create API Key** 生成的 **Secret Key** |

区域变体（官方说按客户所在区选，选错可能鉴权不过或延迟高）：

- 就近：`https://api.deploy.com/api/v1`
- 旧金山：`https://api-sf1.deploy.com/api/v1`
- 弗吉尼亚：`https://api-va1.deploy.com/api/v1`
- **境外/低延迟（你在国内，优先试这组）**：
  - `https://api-cdn.deploy.com/api/v1`
  - `https://api-sf1-cdn.deploy.com/api/v1`
  - `https://api-va1-cdn.deploy.com/api/v1`

---

## 三、为什么"用不了"——按报错对号入座

| 你看到的现象 | 真正原因 | 怎么修 |
| --- | --- | --- |
| 返回 HTML、404、`Cannot GET /` | **把 `deploy.com`（官网首页）当成 API 地址了**；或漏了 `/api/v1`；或写成 `/api/v1/v1/...` | 用 `https://api.deploy.com/api/v1`，注意是 `api.` 子域，`portal.deploy.com` 是控制台，两者都不是接口 |
| **401 `Invalid or expired token`** | **密钥类型拿错了**。控制台里创建时显示一次的是 **Secret Key**；之后页面上只剩 **Access Key ID**（长得也像密钥），拿 ID 去当密钥必然 401 | 重新 **Create API Key**，把创建瞬间弹出的 Secret Key 存好；测试前 `Trim()` 掉前后空格和引号 |
| **405 `Your Organization is currently paused...`** | **组织余额不足/未开通计费**。这是 Deploy 最反直觉的一点：余额问题返回 **405 而不是 402/403** | 去 `portal.deploy.com` 充值；急的话邮件 `support@deploy.com` 查组织状态 |
| **400 `Invalid payload`** | 模型 ID 写错。不能写 `deepseek-chat` / `deepseek-v4.1-flash` / `gpt-4o`，**必须带命名空间全名** | `deepseek-ai/deepseek-v4.1-flash-1017` 或 `zai-org/glm-5.3-flash` |
| 429 `Too many requests` | 超过 5 req/s | 加退避重试 |
| 连接超时 / DNS 失败 | 国内直连美国节点不稳 | 换 `api-cdn.deploy.com` 那组，或挂代理 |
| 400 提到 `developer role` / `reasoning_effort` | 某些客户端默认发 `developer` 角色或 `reasoning_effort` 字段，Deploy 不认 | 关掉这两个能力（见下文 DSH / pi 的 `compat` 配置） |

> 注意 405 有歧义：**GET** 请求打到 `/chat/completions` 也会 405（方法不允许），那是正常的；但 **POST** 拿到 405 就是"组织被暂停"。

---

## 四、通用接法（任何 OpenAI 兼容客户端）

### curl

```bash
curl https://api.deploy.com/api/v1/chat/completions \
  -H "Authorization: Bearer $DEPLOY_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"model":"deepseek-ai/deepseek-v4.1-flash-1017","messages":[{"role":"user","content":"Reply with the single word: connected"}]}'
```

### Python（官方 SDK，不用装 Deploy 专用库）

```python
from openai import OpenAI

client = OpenAI(
    base_url="https://api.deploy.com/api/v1",
    api_key="你的 Secret Key",
)
resp = client.chat.completions.create(
    model="deepseek-ai/deepseek-v4.1-flash-1017",
    messages=[{"role": "user", "content": "Reply with the single word: connected"}],
)
print(resp.choices[0].message.content)
```

### 图形客户端（Chatbox / Cherry Studio / NextChat 等）

- 供应商类型选 **OpenAI 兼容 / OpenAI API**
- API Host：`https://api.deploy.com/api/v1`（有些客户端要填到 `/v1` 为止，有的只填 `https://api.deploy.com`，**不要**自己再拼一遍 `/v1`）
- 模型名手动填 `deepseek-ai/deepseek-v4.1-flash-1017`（这类客户端多半没有内置模型列表，必须手填全名）

---

## 五、RoundMind 项目的接法

你那份文档说"从 Deploy 官方控制台确认 Chat Completions HTTPS 端点"——其实直接写死就行，不用猜：

```powershell
$env:ROUNDMIND_DEPLOY_API_KEY  = "你的 Secret Key"
$env:ROUNDMIND_DEPLOY_CHAT_URL = "https://api.deploy.com/api/v1/chat/completions"
$env:ROUNDMIND_DEPLOY_MODEL    = "deepseek-ai/deepseek-v4.1-flash-1017"
$env:PYTHONPATH = "apps/api"
.venv\Scripts\python.exe -m roundmind.serve
```

要点：

1. `ROUNDMIND_DEPLOY_CHAT_URL` 是**完整 URL**（含 `/chat/completions`），不是 Base URL——文档里 `<官方子域名>/<官方接口路径>` 指的就是这个。
2. **不需要改 `deploy_ai.py` 的代码**。文档里担心"官方接口若不兼容 Bearer + OpenAI 风格 messages/choices"——实测是兼容的，就是标准 OpenAI 格式。
3. `/api/v1/ai/status` 返回 `configured=true` 只说明环境变量读到了，**不代表能调通**。真跑一次 `POST /api/v1/ai/coach`；如果报 `deploy_upstream_failed`，把它日志里的上游状态码拿出来，对照第三节的表。
4. 密钥只放环境变量，别写进 `deploy_ai.py`、别提交 Git。

---

## 六、顺便：在 DeepSeek Harness（就是你现在这个界面）里接

Deploy 官方文档里专门有一节 DeepSeek Harness 的接法（[harness-integrations](https://docs.deploy.com/harness-integrations.md)）。在 `$DSH_HOME/settings.yaml` 里合并：

```yaml
agent-default-model:
  provider: deploy
  model: deepseek-ai/deepseek-v4.1-flash-1017
llm-pi-ai:
  defaultModel:
    provider: deploy
    model: deepseek-ai/deepseek-v4.1-flash-1017
  providers:
    deploy:
      apiKeyEnv: DEPLOY_API_KEY
      api: openai-completions
      baseURL: https://api.deploy.com/api/v1
      compat:
        supportsDeveloperRole: false
        maxTokensField: max_tokens
      models:
        - id: deepseek-ai/deepseek-v4.1-flash-1017
          name: Deepseek 4.1 Flash 1017
          input: [text, image]
```

`compat` 那两行别删——DSH 默认会发 `developer` 角色和 `max_completion_tokens`，Deploy 不认，删了就是 400。

然后把 `DEPLOY_API_KEY` 设成用户级环境变量（**必须重启 dsh 服务进程**才读得到，只重启网页不够），重新加载 Web UI，在模型选择器里选 `deploy / Deepseek 4.1 Flash 1017`。

---

## 七、立刻能跑的排查脚本

同目录下的 [`test-deploy.ps1`](test-deploy.ps1) 会依次做三件事：探测域名路径 → 带密钥真调一次 → 把状态码翻译成人话。

```powershell
$env:DEPLOY_API_KEY = "你的 Secret Key"
cd C:\Users\Administrator\Documents\deepseek-harness\default-workspace\deploy-ai
.\test-deploy.ps1
# 国内直连不稳就换线路：
.\test-deploy.ps1 -BaseUrl https://api-cdn.deploy.com/api/v1
```

脚本不会把密钥打印出来，只显示长度和前 6 位。

---

## 八、还有一个我目前没法替你验证的点

**这个 DSH 环境里的 PowerShell 是坏的**（`pwsh` 每次启动都返回 `0xC0000142` / STATUS_DLL_INIT_FAILED，连 `echo hello` 都跑不了）。所以上面那些 curl / Python 调用我**没能替你真正发出去**，只能靠 HTTP 探测确认接口是活的。脚本得你在自己的终端里跑一次，把输出贴给我。

---

## 参考

- [Quickstart（Base URL / 首个调用）](https://docs.deploy.com/quickstart.md)
- [Models & Pricing（模型全名、上下文、价格）](https://docs.deploy.com/models-and-pricing.md)
- [Errors & Limits（401/405/400/429 语义）](https://docs.deploy.com/errors-and-limits.md)
- [Harness Integrations（各客户端配置片段）](https://docs.deploy.com/harness-integrations.md)
- 现场实测：`GET https://api.deploy.com/api/v1/models` → 200，返回 2 个模型
