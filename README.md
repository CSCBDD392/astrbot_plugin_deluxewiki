# DeluxeWiki 鉴毛 · astrbot_plugin_deluxewiki

AstrBot 插件：查询 [DeluxeBOT](https://deluxebot.wingmark.cn) 的**每日鉴毛热度排行榜**与个人排名，
或随机抽取 [DeluxeWiki](https://deluxebot.wingmark.cn) 词条（附角色贴图）。

> [!IMPORTANT]
> **数据来源**：[DeluxeWiki 公开 API](https://deluxebot.wingmark.cn/about/api)（`https://deluxebot.wingmark.cn/dw-api`）。
> 本插件仅做数据读取与展示，所有词条内容、角色素材、热度数据的版权归 **DeluxeBOT / DeluxeWiki** 及其作者
> （大以巴狼艾斯）所有。请遵守其接口使用规范：**全量数据一天只拉一次**、仅只读、不得用于商业用途、保留来源署名。

> 支持平台：**仅 OneBot 11（aiocqhttp）**
> 依赖：`httpx`、`Pillow`（Pillow 由 AstrBot 自带）

### 兼容性

| 项 | 要求 |
| --- | --- |
| **AstrBot** | **>= 4.13.0, < 5**（`metadata.yaml` 中已声明 `astrbot_version`） |
| Python | >= 3.10 |
| 外部程序 | 无 |

**为什么最低是 4.13.0？**
本插件用 `StarTools.get_data_dir()` 把缓存存到 `data/plugin_data/`，
该接口的 `plugin_name` 参数签名从 **v4.13.0** 起才与现行版本一致。
同时也需要 `AstrBotConfig`（插件配置注入）来读取 Dev Token。

---

## 一、安装

### 方式 A：从文件安装

1. WebUI → **插件** → **从文件安装**，上传 `astrbot_plugin_deluxewiki.zip`
2. 启用插件
3. **进入插件配置填写 Dev Token**（必填，见下）

### 方式 B：手动部署

插件本体（只读，不含用户数据）：

```text
<AstrBot>/data/plugins/astrbot_plugin_deluxewiki/
├── main.py
├── metadata.yaml
├── requirements.txt
├── _conf_schema.json
├── README.md
└── LICENSE
```

运行时数据（由 AstrBot 统一管理，通过 `StarTools.get_data_dir()` 解析）：

```text
<AstrBot>/data/plugin_data/astrbot_plugin_deluxewiki/
├── heat_all.json       # 热度榜全量缓存（约 1000 条）
├── wiki_all.json       # Wiki 词条全量缓存
└── images/             # 角色贴图缓存（按 URL 哈希命名）
```

---

## 二、必须满足的前提：申请 Dev Token

DeluxeWiki 的公开接口**默认返回加密 JSON**（形如 `{"_k": "FjQ8CVMO..."}`），
只有携带有效 Dev Token 才返回明文数据。

- **申请**：联系开发者 **艾斯**（QQ `435570123`）
- **配置**：WebUI → 插件 → 配置 → 填入 `dev_token`

> Token 保存在 `data/config/astrbot_plugin_deluxewiki_config.json`，**不会**写进仓库。

---

## 三、指令

| 指令 | 别名 | 说明 |
| --- | --- | --- |
| `鉴毛` | — | 查看每日鉴毛热度榜 Top 10 |
| `鉴毛 <名字>` | — | 按名字、别名或 B站 ID 查询（覆盖全部 1000 条） |
| `鉴毛 <数字ID>` | — | 按毛毛 ID 精确查询 |
| `随机词条` | `随机wiki`、`撸词条` | 随机抽一条 Wiki 词条，附带角色贴图 |

> 与旧版相比：**查询范围从「榜单 Top 10」扩大到「全部 1000 条毛毛」**，
> 因为现在本地持有完整列表。

---

## 四、接口使用规范符合性（重点）

本插件严格遵循接口开发者发布的《接口使用规范（缓存与限速要求）》，
以下逐条对照：

### 4.1 全量数据「一天只拉一次」

| 项 | 实现 |
| --- | --- |
| 拉取时机 | 首次使用、或缓存超过 **24 小时** |
| 落盘位置 | `data/plugin_data/.../heat_all.json`、`wiki_all.json` |
| 重启后 | **直接读本地，零网络请求** |
| 请求量 | 热度榜 100 页 + Wiki 1 页，**一天合计约 101 次** |

拉取完成后写入 `saved_at` 时间戳，24 小时内无论调用多少次指令都**不会再发请求**。
拉取失败时保留旧缓存，不会因网络抖动丢掉已有数据。

### 4.2 查询走本地缓存

`鉴毛 <名字/ID>` 完全在内存索引里查找，**不产生任何接口调用**。
实测：连续查询 4 个人，接口调用次数 = **0**。

### 4.3 图片本地缓存

规范原文：「图片本身不会变，图片变了那个 URL 才会变」，因此：

- 用 **URL 的 SHA256 哈希**作为本地文件名，URL 不变 → 命中缓存；
- URL 变化（图片更新）→ 自动下载新图片，旧文件自然淘汰；
- 图片**下载不限速**，与接口限速分开处理（独立 `httpx` 客户端）。

实测：同一 URL 连续请求 2 次，下载次数 = **0**（全部命中本地）。

### 4.4 限速：滑动窗口按平均值

规范原文：「滑动时间窗口，并非精确的 1 秒只允许 1 次，限制的只是平均值」。

因此节流器采用 **均值 1 次/秒**（间隔 1.05s），而不是机械的「1 秒 1 次」：
拉取全量时会**连续**快速请求，只要平均值不超标即可。
普通查询走本地缓存，**根本不会触发限速**。

### 4.5 缓存规模

| 数据 | 条数 | 体积 |
| --- | --- | --- |
| 热度榜 | 1000 条 | 约 150 KB |
| Wiki 词条 | 53 条 | 约 145 KB |
| 图片 | 按需 | 单张 1~10 KB |

---

## 五、实现细节

### 5.1 数据目录规范

使用官方接口：

```python
from astrbot.api.star import StarTools
data_dir = StarTools.get_data_dir("astrbot_plugin_deluxewiki")
# -> <AstrBot>/data/plugin_data/astrbot_plugin_deluxewiki
```

三级回退保证任何环境都能加载：
`StarTools.get_data_dir()` → `get_astrbot_data_path()/plugin_data` → 插件目录下 `data/`。

### 5.2 并发控制

首次同步用 `asyncio.Lock` 互斥，多人同时发指令时**只会拉取一次**。

### 5.3 像素贴图放大

DeluxeBOT 的角色贴图原始只有 **64~120 px**，群里手机上几乎看不清。
用 Pillow **最近邻（NEAREST）放大**到 384px 以内——最近邻是像素风的正确放大方式，
边缘锐利不糊。转 PNG 保留透明度，放大结果直接落盘复用。

### 5.4 请求头要求

`/exhibition/*` 系列接口强制要求 User-Agent（缺失返回 403）。
本插件所有请求均带 `User-Agent: AstrBot-Plugin-DeluxeWiki/2.0`。

---

## 六、常见问题

**Q：第一次发「鉴毛」要等很久？**
首次需要拉取 100 页全量数据，约 **100 秒**（受接口 1 QPS 平均值限制）。
**之后 24 小时内都是秒回**，重启 AstrBot 也不会重新拉取。

**Q：提示「本地数据为空，正在首次同步，请稍后再试」？**
首次同步失败或尚未完成。过几十秒再发一次即可。
如果持续出现，请检查 Dev Token 与网络。

**Q：提示「Dev Token 无效或已过期」？**
1. 确认 token 没有多余空格
2. 联系艾斯确认是否被注销
3. token 长期不用可能失效，重新申请即可

**Q：数据看起来是旧的？**
热度榜 24 小时刷新一次，这是**接口规范要求的**（一天只拉一次），不是 bug。

**Q：想立刻刷新数据？**
删掉 `data/plugin_data/astrbot_plugin_deluxewiki/heat_all.json` 后重载插件，
下次发指令会重新同步。**请勿频繁这样做**，会违反接口规范。

**Q：角色图很小？**
已自动最近邻放大到 384px。想更大可调 `main.py` 的 `IMAGE_UPSCALE_TARGET`。

---

## 七、可调常量

| 常量 | 默认值 | 说明 |
| --- | --- | --- |
| `API_BASE` | `https://deluxebot.wingmark.cn/dw-api` | 接口地址 |
| `IMAGE_BASE` | `https://deluxebot.wingmark.cn/images/` | 图片地址 |
| `FULL_REFRESH_SECONDS` | `86400` | 全量数据刷新间隔（**规范要求一天一次，不建议改小**） |
| `API_MIN_INTERVAL` | `1.05` | 接口均值节流间隔 |
| `HEAT_MAX_PAGES` | `120` | 热度榜最大翻页数 |
| `IMAGE_UPSCALE_TARGET` | `384` | 像素图放大目标边长 |
| `RANK_LIMIT` | `10` | 排行榜展示条数 |
| `CONTENT_MAX_CHARS` | `320` | 词条正文截断长度 |

---

## 八、版本变更

### v2.0.0（当前）

**重大重写，修复违反接口规范的问题。**

旧版（v1.0.0）的问题：
- 热度榜缓存仅 **5 分钟**，一天最多拉取 **288 次**全量数据 —— 远超「一天一次」的要求；
- 没有拉取完整列表，只能查榜单前 10 名；
- 图片**每次命令都重新下载**，未做本地缓存；
- 给图片下载也加了限速（规范明确说明图片不限速）。

新版修复：
- 全量数据（1000 条毛毛 + 53 条词条）落盘缓存，**24 小时内零请求**；
- 查询完全走本地索引，**不产生接口调用**；
- 图片按 URL 哈希本地缓存，**同一张图只下载一次**；
- 限速改为符合「滑动窗口平均值」语义；
- 数据目录改用 `plugin_data` 规范路径。

---

## 九、免责声明

- 本项目为个人爱好开发的第三方插件，与 DeluxeBOT / DeluxeWiki 及作者**无隶属关系**。
- 数据准确性以 DeluxeWiki 为准，本插件不对信息误差负责。
- 插件严格按规范调用（只读、全量一天一次、图片本地缓存），
  **请勿修改 `FULL_REFRESH_SECONDS` 进行高频轮询**。
- 如数据来源方认为本项目存在不当之处，请联系删除。

---

## 许可证

代码采用 MIT License，详见 `LICENSE`。
词条内容、角色素材与热度数据版权归 DeluxeBOT / DeluxeWiki 所有，不在本许可证授权范围内。
