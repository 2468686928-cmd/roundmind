# Deploy AI 本地客户端（填密钥即用）

一个单文件本地程序：双击启动 → 浏览器里填 Secret Key → 点「检测并开始」→ 直接用。模型固定 DeepSeek，推理强度可调，能聊天也能干活。

## 两个模式

左侧顶部两个页签：

- **聊天** —— 纯对话，流式输出，不碰你机器上的任何东西。
- **干活** —— 它会真的读文件、写文件、跑 PowerShell 命令，连续做很多步直到任务完成再汇报。**步数不设上限**。
  - 想让它停：**点「停止」按钮**（发送中才会出现）。它会立刻断开，做完手上这一步就停。
  - 关掉或刷新页面也一样能停——服务端会检测到连接断了。
  - 唯一的刹车：同一条工具调用连续失败 3 次会自动停，防止空转烧钱。
  - 重复双击 `启动.bat` 不会再起第二个实例：它会发现已经在跑，直接把浏览器打开。

干活模式有三档权限，选哪档它就只能干到哪：

| 权限 | 能做的事 | 什么时候用 |
|---|---|---|
| **仅可查看** | 列目录、读文件 | 先让它看看、出方案，但别动手 |
| **工作区内修改** | 上面 + 在工作目录内写文件 + 跑命令 | 日常干活，推荐 |
| **完全权限** | 任意目录读写、任意命令 | 要它动 C 盘别处、装东西、改配置 |

它只会调四个工具：`list_dir`、`read_file`、`write_file`、`run_command`。每次调用在对话里显示成一张卡片，带参数和**真实输出**，可以逐个核对它到底干了什么。

⚠️ **「工作区内修改」的真实边界**：写文件是真的锁在工作目录内（含挡 `../..` 逃逸）；但**跑命令只固定了起始目录，不是真沙箱**——命令里自己 `cd C:\` 拦不住。要硬隔离就用「仅可查看」。

## 怎么跑

**方式一（推荐）**：双击 [`启动.bat`](启动.bat)

**方式二**：在这个文件夹的地址栏输入 `cmd` 回车，然后

```bat
python deploy_app.py
```

**方式三**：如果上面都找不到 Python，用这台机器上 DSH 自带的那个：

```bat
C:\Users\Administrator\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe deploy_app.py
```

启动后浏览器会自动打开 <http://127.0.0.1:8765/>。黑窗口关掉就等于退出。

> 不需要 `pip install`，只用 Python 标准库。

**跑不起来的话**：

| 现象 | 处理 |
|---|---|
| 提示没找到 Python | 装 Python 3.10+（勾选 Add to PATH），或用上面方式三的那个解释器路径 |
| 窗口一闪就没了 | 在 cmd 里手动执行 `python deploy_app.py`，就能看到报错 |
| 报 SSL 证书错误 | `python deploy_app.py --insecure`（只影响本机到 api.deploy.com 这一段） |
| 端口 8765 被占用 | `python deploy_app.py --port 8899` |

## 用起来是什么样

1. **填密钥**：`portal.deploy.com` → 左侧 **Service API Keys** → **Create API Key** → 弹出框里那串 **Secret Key**（只显示一次，立刻复制）。
   ⚠️ 页面上之后能看到的 **Access Key ID** 不是密钥，拿它去调用必然 401。
2. **点「检测并开始」**：程序会依次试 6 条线路，做两步检查——
   - `GET /models`：域名 + 路径通不通（不需要密钥，先排除网络问题）
   - `POST /chat/completions` 发一条 1 token 的试探：验证密钥、模型、组织余额
   找到第一条能用的就自动选中，聊天框解锁。
3. **调推理强度**：无 / 低 / 高 / 最大，对应 Deploy 的 `reasoning_effort` 的 `none/low/high/max`。
   - DeepSeek-V4.1-Flash-1017 **只支持这四档**，默认 `high`
   - 思考过程会单独折叠显示在回答上方，**思考 token 也按输出计费**
   - 想控成本可以在「思考 token 上限」填数字（对应 `max_thinking_tokens`），留空不限制
4. **对话**：Enter 发送，Shift+Enter 换行。底部会显示 输入 / 输出 / 思考 token 数。

## 它会帮你处理的错误

检测失败时不会只丢一个状态码，而是直接给出中文结论：

| 状态 | 程序会告诉你 |
|---|---|
| 连不上 | 网络问题，换 CDN 线路或关代理 |
| **401** | 密钥类型拿错了——用了 Access Key ID，要的是 Secret Key |
| **405** | 组织被暂停（余额不足），Deploy 反直觉地用 405 表示这个 |
| 404 | 路径写错，`api.` 子域、`/api/v1` 不能重不能漏 |
| 400 | 模型名必须带命名空间全名 |
| 429 | 默认 5 请求/秒，被限流了 |

## 密钥存在哪

存在同目录的 `config.json` 里（明文，只有本机能读）。它只会发往 `api.deploy.com`，不经过任何第三方服务器——浏览器连的是 `127.0.0.1`，由本机 Python 转发。不想留痕就删掉 `config.json`。

程序做了两道本地防护：

1. **Host 头校验**：只接受 `Host: 127.0.0.1` / `localhost` 的请求，挡住 DNS rebinding（恶意网页把自己的域名解析到 127.0.0.1:8765 来偷密钥）。
2. **出站白名单**：请求只会发往 Deploy 自己的 6 个域名，前端传什么 baseUrl 都必须先过白名单，避免被当成跳板带着你的密钥去请求任意主机。

局限：密钥是明文存的，且为了「下次打开不用重填」会回填到输入框。共用电脑的话，用完删 `config.json`。

## 高级项说明

| 界面项 | 实际字段 | 备注 |
|---|---|---|
| 推理强度 | `reasoning_effort` | `none` 等于关闭思考 |
| 思考 token 上限 | `max_thinking_tokens` | 留空不限制 |
| 输出 token 上限 | `max_completion_tokens` | 注意这个模型用的是 `max_completion_tokens`，不是 `max_tokens` |
| 温度 | `temperature` | 0–2，默认 1 |
| 系统提示 | `system` 角色消息 | 自动拼在消息最前面 |

## 已知限制

- **我未能实机运行验证**：这个 DSH 环境里的 PowerShell 是坏的（`0xC0000142`），跑不了任何命令。代码是按官方文档的字段逐条对着写的，但真机第一次跑可能还有小问题，报错贴我。
- 只做了单轮多轮对话，没做工具调用（Deploy 支持，但这里用不上）。
- 图片输入没接（模型支持 text + image，需要改消息结构）。

## 参考

- [Quickstart](https://docs.deploy.com/quickstart.md) · [Models & Pricing](https://docs.deploy.com/models-and-pricing.md) · [Errors & Limits](https://docs.deploy.com/errors-and-limits.md) · [Reasoning](https://docs.deploy.com/reasoning.md) · [DeepSeek-V4.1-Flash-1017 参数表](https://docs.deploy.com/deepseek-v4-1-flash-1017.md)
