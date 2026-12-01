# DeluxeWiki 鉴毛 · astrbot_plugin_deluxewiki

AstrBot 插件：查询 [DeluxeBOT](https://deluxebot.wingmark.cn) 的**每日鉴毛热度排行榜**与个人排名，
或随机抽取 [DeluxeWiki](https://deluxebot.wingmark.cn) 词条（附角色贴图）。

> [!IMPORTANT]
> **数据来源**：[DeluxeWiki 公开 API](https://deluxebot.wingmark.cn/about/api)（`https://deluxebot.wingmark.cn/dw-api`）。
> 本插件仅做数据读取与展示，所有词条内容、角色素材、热度数据的版权归 **DeluxeBOT / DeluxeWiki** 及其作者
> （大以巴狼艾斯）所有。请遵守其接口使用规范：**1 QPS 限速**、仅只读、不得用于商业用途、保留来源署名。

> 支持平台：**仅 OneBot 11（aiocqhttp）**
> 依赖：`httpx`、`Pillow`（Pillow 由 AstrBot 自带）

---

## 一、安装

### 方式 A：从文件安装

1. WebUI → **插件** → **从文件安装**，上传 `astrbot_plugin_deluxewiki.zip`
2. 启用插件
3. **进入插件配置填写 Dev Token**（必填，见下）

### 方式 B：手动部署

```text
<AstrBot>/data/plugins/astrbot_plugin_deluxewiki/
├── main.py
├── metadata.yaml
├── requirements.txt
├── _conf_schema.json
└── README.md
```

---

## 二、必答前提：申请 Dev Token

DeluxeWiki 的公开接口**默认返回加密 JSON**（形如 `{"_k": "FjQ8CVMO..."}`）。
只有请求头携带有效 Dev Token，才会返回明文数据。

### 申请

联系 DeluxeBOT 开发者 **艾斯**（QQ `435570123`）申请 Dev Token。

### 配置

WebUI → 插件 → DeluxeWiki 鉴毛 → **配置** → 填入 `dev_token`。

> Token 存在 `data/config/astrbot_plugin_deluxewiki_config.json`，**不会**写进本仓库。
> 请勿把 token 提交到公开仓库。

### 保持有效

Dev Token 长期不活跃可能被注销。建议定期使用插件（例如每天群里发一次「鉴毛」），
既能让数据保持新鲜，也能保持 token 活跃状态。

---

## 三、指令

| 指令 | 别名 | 说明 |
| --- | --- | --- |
| `鉴毛` | — | 查看每日鉴毛热度排行榜 Top 10 |
| `鉴毛 <名字>` | — | 按名字、别名或 B站 ID 查询个人热度与排名 |
| `鉴毛 <数字ID>` | — | 按毛毛 ID 精确查询 |
| `随机词条` | `随机wiki`、`撸词条` | 随机抽一条 Wiki 词条，附带角色贴图 |

### 效果示例

```
🐾 每日鉴毛 · 热度榜  12/01

🥇 七夜  🔥12052（B站：喵丶七夜）
🥈 骨头  🔥8508（B站：骨头guto_）
🥉 艾斯  🔥4633（B站：大以巴狼艾斯）
 4. 狐九  🔥4221（B站：狐九Fox-Nine）
...
```

```
🐾 七夜
热度：🔥12052
排名：第 1 名
B站：喵丶七夜
别名：七姥爷、喵的七夜
```

---

## 四、实现说明

### 4.1 接口限速保护（重要）

接口按 **IP 限制 1 QPS**，超出直接返回 `429`。插件内实现了**全局节流器**
（`RateLimiter`），保证任意两次请求间隔 ≥ 1.2 秒：

- 所有请求共用一把 `asyncio.Lock`；
- 即使群里多人同时发指令，也不会触发限速；
- 收到 429 时给用户提示「请求太频繁啦」，而不是报错。

### 4.2 缓存

| 数据 | 缓存时长 | 原因 |
| --- | --- | --- |
| 热度排行榜 | 5 分钟 | 避免刷屏式查询打爆接口 |
| 随机词条 | 无缓存 | 本身就要随机，且已受限流保护 |

### 4.3 加密响应识别

未配置或 token 失效时，接口返回 `{"_k": "..."}`。插件会把这种情况识别为鉴权失败，
提示用户检查配置，**不会**把密文当作数据展示。

### 4.4 角色贴图放大

DeluxeBOT 的角色贴图原始尺寸只有 **64~120 px**，直接发到群里在手机上几乎看不清。
插件会用 **Pillow 最近邻（NEAREST）放大**到 384px 以内：

- 最近邻是像素风的正确放大方式，边缘保持锐利不会糊；
- 放大后转成 PNG 保留透明度；
- 临时文件写在系统临时目录下的 `astrbot_plugin_deluxewiki/`，只保留最近 20 张，插件卸载时自动清理。

### 4.5 请求头要求

`/exhibition/*` 系列接口**强制要求 User-Agent**（缺失返回 403）。本插件所有请求都带
`User-Agent: AstrBot-Plugin-DeluxeWiki/1.0`。

---

## 五、常见问题

**Q：提示「未配置 Dev Token」？**
去插件配置里填 `dev_token`，保存后重载插件。

**Q：提示「Dev Token 无效或已过期」？**
1. 确认 token 没有多余空格
2. 联系艾斯确认 token 是否被注销
3. token 长期不用可能失效，重新申请即可

**Q：提示「请求太频繁啦」？**
接口限速 1 QPS。插件内部已做节流，正常使用不会触发；如果触发了，
通常是同 IP 下有其他程序也在请求该接口。

**Q：`鉴毛 名字` 查不到人？**
按名字查询目前只在**排行榜 Top 10**范围内匹配（接口的排行榜不支持关键词搜索）。
如果目标不在榜内，可以用「鉴毛 数字ID」精确查询。
接口的 `/mrjm/heat/fid/{fid}` 支持任意 ID。

**Q：角色图很小？**
插件已经自动放大到 384px（像素风锐利放大）。如果仍觉得小，
可以把 `main.py` 里的 `IMAGE_UPSCALE_TARGET` 调大。

**Q：会违反接口规范吗？**
插件严格限速 1 QPS、只发 GET 请求、不抓取非公开接口；
但**请勿用于商业用途**，并保留「数据来源 DeluxeWiki」的署名。

---

## 六、可调常量

均位于 `main.py` 顶部：

| 常量 | 默认值 | 说明 |
| --- | --- | --- |
| `API_BASE` | `https://deluxebot.wingmark.cn/dw-api` | 接口地址 |
| `IMAGE_BASE` | `https://deluxebot.wingmark.cn/images/` | 图片地址 |
| `MIN_REQUEST_INTERVAL` | `1.2` | 全局请求间隔（秒），对应 1 QPS 限制 |
| `HEAT_CACHE_TTL` | `300` | 排行榜缓存时长 |
| `RANK_LIMIT` | `10` | 排行榜展示条数（接口单页固定 10 条） |
| `IMAGE_UPSCALE_TARGET` | `384` | 像素图放大目标边长 |
| `CONTENT_MAX_CHARS` | `320` | 词条正文截断长度 |

`rank_limit` 与 `content_max_chars` 也可在插件配置面板中修改。

---

## 七、免责声明

- 本项目为个人爱好开发的第三方插件，与 DeluxeBOT / DeluxeWiki 及作者**无隶属关系**。
- 数据准确性以 DeluxeWiki 为准，本插件不对信息误差负责。
- 插件按接口文档规范调用（只读、1 QPS），请勿修改限速参数进行高频请求。
- 如数据来源方认为本项目存在不当之处，请联系删除。

---

## 许可证

代码采用 MIT License，详见 `LICENSE`。
词条内容、角色素材与热度数据版权归 DeluxeBOT / DeluxeWiki 所有，不在本许可证授权范围内。
