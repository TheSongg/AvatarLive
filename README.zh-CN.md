# AvatarLive

**AI 数字人直播自动化系统**

[简体中文](README.zh-CN.md) | [English](README.md)

AvatarLive 是一个事件驱动的直播自动化平台，围绕**提前制作好的数字人视频素材**构建。系统接收直播互动事件，将事件与媒体库中的视频素材匹配，根据规则和优先级调度播放，并通过 OBS 输出直播画面。

> **当前版本的重要限制：** 所有直播视频都必须提前制作完成。AvatarLive 只负责素材索引、匹配、排队、打断、恢复和播放，**不进行实时 AI 视频生成**，也不需要视频生成模型或 GPU。

## 功能目标

- 通过平台适配器接收直播评论、点歌、礼物、会员、关注等事件。
- 将不同平台的事件转换为统一的数据结构。
- 根据点歌请求和互动规则匹配预制视频素材。
- 按优先级调度播放，支持排队、抢占、中断和恢复。
- 没有更高优先级内容时循环播放待机视频。
- 控制 OBS，并向 Web 控制台提供播放状态。
- 通过适配器扩展平台，不将平台逻辑耦合到播放调度器中。

## 播放优先级

| 优先级 | 内容 | 行为 |
|---|---|---|
| P0 | 会员/礼物感谢及配置为紧急的事件 | 打断低优先级播放 |
| P1 | 点歌及排队的观众内容 | 同优先级 FIFO |
| P2 | 欢迎、关注、聊天互动等视频 | 高优先级任务完成后播放 |
| P3 | 待机视频 | 没有更高优先级任务时循环播放 |

P0 为最高优先级。被打断的视频会保存 OBS 播放位置，在高优先级内容完成后恢复。主动跳过的视频不会自动恢复。清空队列只移除等待中的项目，不会停止当前视频。

## 系统架构

```text
直播平台
   │
   ▼
平台适配器 ──► 标准化事件
                    │
                    ▼
               意图/规则引擎
                    │
                    ▼
媒体库 ─────────► 素材匹配
                    │
                    ▼
                播放调度器
                    │
                    ▼
              OBS Media Source
                    │
                    ▼
                 OBS 输出
                    │
                    ▼
                 直播平台

FastAPI 控制 API ── WebSocket ── Vue 管理界面
```

## 当前已实现

- FastAPI 后端、SQLite 媒体目录、标准化事件接入、事件审计、幂等处理和 WebSocket 更新。
- 平台适配器协议、本地模拟器，以及通过 Docker 内部网络消费独立 `jwwsjlm/douyinLive` 服务的抖音事件连接器。
- 点歌防刷：按用户冷却和全局同歌曲冷却，可通过环境变量配置。
- 基于 FFprobe 的媒体校验和元数据索引，包括时长、分辨率、帧率、编码和文件大小。
- 支持 P0 抢占、保存播放位置后恢复，以及待机视频循环。
- SQLite 持久化播放队列，支持服务重启后恢复等待、被打断和当前播放任务。
- 通过 OBS WebSocket v5 控制 Media Source，并在后端启动时按 OBS 画布尺寸自动缩放、居中普通播放源和 P0 覆盖源，保持视频比例。
- 控制台支持暂停、继续、跳过当前视频、清空等待队列、重试上次失败视频。
- 控制台提供事件审计历史，可按已入队、未匹配、频率限制、拒绝和重复事件筛选；记录保存在 SQLite 中，刷新页面后仍可查询。
- 控制台支持素材管理：编辑名称、分类和标签，启用/停用素材，或仅移除素材库记录而保留原视频文件。正在播放、排队或等待恢复的素材受到保护。
- 控制台支持简体中文和英文切换，并将语言选择保存在浏览器本地。
- 媒体路径校验：注册的媒体文件必须位于 `AVATARLIVE_MEDIA` 指定目录内。
- Docker Compose 部署和 CI 检查。
- 控制台支持简体中文和英文切换，并记住上次选择的语言。

**尚未达到生产就绪状态：** 真实 OBS 环境中的播放和精确 seek/恢复行为仍需在目标机器上验证。douyinLive 连接器已接入事件处理管线，但仍需使用真实直播间完成端到端验证。YouTube 连接器、多直播间编排和完整解码验证尚未实现。

## 快速开始

### 环境要求

- Docker Engine
- Docker Compose

### 启动

1. 克隆仓库。
2. 将提前制作好的视频放入以下目录：`media/song`、`media/welcome`、`media/thanks`、`media/interaction` 和 `media/standby`。
3. 启动服务：

   ```bash
   docker compose up --build -d
   ```

4. 浏览器打开控制台：`http://127.0.0.1:8999`。
5. 扫描媒体文件：

   ```bash
   curl -X POST http://127.0.0.1:8000/api/assets/scan
   ```

6. API 文档：`http://127.0.0.1:8000/docs`。

### 本地访问限制

Docker 默认只将后端和前端端口绑定到宿主机回环地址 `127.0.0.1`。局域网内其他设备不能直接访问这些端口。

- 控制台：`http://127.0.0.1:8999`
- API：`http://127.0.0.1:8000`
- API 文档：`http://127.0.0.1:8000/docs`

除非明确需要远程访问，否则不要将宿主机绑定地址改成 `0.0.0.0`。容器之间仍通过 Docker Compose 内部网络通信，不受该设置影响。

### 模拟直播事件

使用本地模拟器适配器发送开发测试事件：

```bash
python scripts/send_demo_event.py --type song_request --song "晴天"
python scripts/send_demo_event.py --type gift --text "Rocket" --amount 100 --gift-count 1
python scripts/send_demo_event.py --type membership --membership-kind paid --membership-level "Gold"
python scripts/send_demo_event.py --type fan_club_join --membership-kind fan_club
```

模拟器调用 `/api/platform-events/simulator`，事件会经过统一校验、规则匹配、审计和播放队列流程，但不会连接真实直播平台。

### 启用 OBS 播放

默认关闭 OBS 播放。配置 OBS WebSocket v5，并创建名为 `AvatarLivePlayer` 的 Media Source（也可通过 `OBS_MEDIA_INPUT` 修改名称）。设置 `OBS_ENABLED=true`，配置 WebSocket 密码，并将 `OBS_MEDIA_ROOT` 设置为 OBS 能访问到的媒体绝对路径。启动时系统会自动读取 OBS 画布分辨率并放大、居中播放源，默认 `OBS_VIDEO_FIT_MODE=fit`，完整显示画面且不拉伸；设置为 `fill` 可铺满画布但可能裁切边缘。可通过 `OBS_SCENE` 指定场景，留空则使用当前节目场景。启用前请阅读 [OBS 配置说明](docs/OBS_SETUP.md)。


## 浏览器视频预览

后台提供静音 HTML5 视频预览，播放调度器当前选中的预制素材。浏览器通过 `GET /api/assets/{asset_id}/stream` 读取索引视频，接口支持单段 HTTP Byte Range（`206 Partial Content`），用于视频分段读取和定位。WebSocket 仅传输播放控制与状态，不转发视频字节。OBS 独立读取同一份宿主机可访问的素材文件，继续承担正式直播输出。

## AI 弹幕意图识别

当前版本提供可选的 OpenAI Chat Completions 兼容 LLM 意图识别。开启后，`chat` 弹幕会结合素材库标题、分类和标签识别点歌、问候、感谢、提问、夸赞、情绪和普通互动，并由模型从候选预制视频中选择素材。只有模型返回的素材 ID 确实存在、已启用且置信度达到阈值时才会入队；低置信度、无匹配或接口异常均不会随机播放。点歌意图使用 P1，并沿用点歌冷却机制。LLM 生成的 `response_text` 只用于后台审计展示，不会生成语音或视频。系统还会按平台和观众隔离保存最近最多 6 轮短期对话上下文，用于理解“刚才那首”“再来一个”等追问；没有稳定观众 ID/昵称时不启用上下文。观众标识在上下文表中以 SHA-256 哈希保存。上下文默认 30 分钟不活跃后过期，单个观众最多保留 6 轮；历史记录最多保留 30 天。

在 `.env` 配置：

```dotenv
AI_INTENT_ENABLED=true
OPENAI_BASE_URL=https://api.openai.com/v1
OPENAI_API_KEY=your_api_key
OPENAI_MODEL=your-model-name
AI_CONFIDENCE_THRESHOLD=0.72
AI_REQUEST_TIMEOUT=12
AI_MAX_CANDIDATES=80
AI_CONTEXT_TTL_SECONDS=1800
```

`OPENAI_BASE_URL` 填服务商 API 根地址（通常以 `/v1` 结尾），系统自动请求 `/chat/completions`。密钥只传给后端容器，不会返回给浏览器。接口状态：`GET /api/ai/status`；用一条弹幕测试识别：`POST /api/ai/test`，请求体 `{"text":"主播你好，来一首晴天"}`。默认关闭 AI，不配置密钥不会影响原有规则匹配。

## 事件处理

事件处理结果会写入 SQLite，可通过 `GET /api/events?limit=100` 查看。可使用 `decision=queued`、`rate_limited`、`unmatched` 或 `duplicate` 过滤。事件规则通过 `/api/event-rules` 管理，可配置事件类型、礼物/会员条件、素材标签和播放优先级。

普通观众进入（`join`）、付费会员（`membership`）和加入粉丝团（`fan_club_join`）是不同事件类型。**不能将普通观众进入推断为付费会员。**

默认点歌冷却时间为：单用户 60 秒、全局相同歌曲 30 秒。可在 `.env` 中配置 `SONG_USER_COOLDOWN_SECONDS`、`SONG_GLOBAL_COOLDOWN_SECONDS` 和 `EVENT_AUDIT_RETENTION_DAYS`。将冷却时间设置为 `0` 可关闭对应限制。详细说明参见 [事件处理说明](docs/EVENT_PROCESSING.md)。

## 播放控制

控制台提供常用播放操作。HTTP API 说明见 [播放控制文档](docs/PLAYBACK_CONTROLS.md)。媒体目录组织方式见 [媒体库说明](docs/MEDIA_LIBRARY.md)，开发计划见 [路线图](docs/ROADMAP.md)。

## 安全与运维说明

- 仅使用自己拥有或已获得直播授权的媒体素材。
- 遵守各直播平台当前的 API、自动化和直播规范。
- 妥善保管平台 Cookie、Token 和 OBS 凭据，不要将密钥提交到 Git。
- 不要假设所有平台都提供相同事件类型或保证事件必达。
- 尽可能使用事件 ID 和幂等键，减少重复播放。
- 不要将 OBS WebSocket 端口暴露到公网。
- 如果未来通过反向代理或隧道开放远程访问，必须先增加身份认证和访问控制。

## 许可证

MIT，详见 [LICENSE](LICENSE)。


## 抖音弹幕接口对接（douyinLive）

Docker Compose 会自动启动 [jwwsjlm/douyinLive](https://github.com/jwwsjlm/douyinLive)，使用固定版本镜像 `ghcr.io/jwwsjlm/douyinlive:v2.3.1`，服务名为 `douyinlive`。AvatarLive 通过 Docker 私有网络连接 `ws://douyinlive:1088/ws/{live_id}`，1088 端口不映射到宿主机。只需在 `.env` 设置 `DOUYINLIVE_ROOM_ID`。`DOUYINLIVE_API_KEY` 为可选项；设置后 Compose 会将相同密钥传给两个容器。执行 `docker compose up -d` 即可启动全部服务，douyinLive 健康检查通过后才启动 AvatarLive 后端。后端自动重连，并将弹幕、礼物、点赞、普通进场和明确的粉丝团消息转换为现有事件，进入规则、AI 意图识别、审计和播放队列。普通成员进场不会被推断为付费会员；语义不明确的社交消息会忽略。后台显示连接状态和收到的事件。需要升级上游服务时，主动修改 `.env` 中的 `DOUYINLIVE_IMAGE` 并重建容器。
