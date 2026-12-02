# 🐍 本插件要求 Python >= 3.10 ｜ AstrBot >= 4.13.0, < 5

# ⚠️ 装不上？先检查 Python 版本！Python 3.9 及以下无法运行 ⚠️

> [!CAUTION]
> ## 装不上先自查：Python 版本够不够？
>
> 本插件**要求 Python 3.10 或更高**。
>
> ```bash
> python --version
> ```
>
> 输出 `Python 3.10.x` / `3.11.x` / `3.12.x` / `3.13.x` 才可以。
> 低于 3.10 请先升级 Python，**这不是插件的 bug**。

> [!NOTE]
> **补充事实（避免误解）**：AstrBot **本体**要求 **Python >= 3.12**
> （见其 `pyproject.toml` 的 `requires-python`）。
> 也就是说，只要你能正常跑起 AstrBot（4.13+），Python 版本**天然满足**本插件要求。
>
> 本插件代码使用 `from __future__ import annotations`，
> 在 3.9 的语法层面其实可以解析；但**不保证运行时行为**，
> 且 AstrBot 自身在低版本 Python 上也无法运行。
>
> **结论：跑不起来优先检查 AstrBot 版本和 Python 版本，两者都要达标。**

---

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
| **Python** | **>= 3.10**（AstrBot 本体要求 >= 3.12，通常已满足） |
| **AstrBot** | **>= 4.13.0, < 5**（`metadata.yaml` 中已声明 `astrbot_version`） |
| 外部程序 | 无 |

**为什么最低是 4.13.0？**
本插件用 `StarTools.get_data_dir()` 把缓存存到 `data/plugin_data/`，
该接口的 `plugin_name` 参数签名从 **v4.13.0** 起才与现行版本一致。
同时也需要 `AstrBotConfig`（插件配置注入）来读取 Dev Token。

---

## 中国大陆网络：无法访问 GitHub 怎么办？

如果你在国内，安装或更新插件时经常遇到 **下载超时 / 连接失败 / 拉取仓库失败**，
可以配置 GitHub 加速。以下是 AstrBot 官方推荐的做法。

### 方式一：使用 AstrBot 的「GitHub 加速地址」（推荐，官方方案）

AstrBot 内置了代理配置项，设置后会作用于**插件市场、插件下载、AstrBot 升级**。

1. 用管理员账号登录 AstrBot **WebUI**
2. 进入 **设置 → 网络**
3. 找到 **GitHub 加速地址（GitHub Proxy）**
4. 填入加速服务地址，保存

加速地址示例（第三方公益服务，**可用性随时可能变化，失效请自行更换**）：

```text
https://gh-proxy.com
https://ghfast.top
```

> [!TIP]
> 这些是社区公益代理，**不是官方服务**，随时可能失效或限流。
> 如果失效，可以自己搭一个（下面方式二），只需 2 分钟。

### 方式二：自建加速服务（最稳，官方文档方案）

参考 AstrBot 官方文档 [自建 GitHub 加速服务](https://docs.astrbot.app/others/github-proxy.html)：

1. Fork [lxfight/astrbot2github](https://github.com/lxfight/astrbot2github)
2. 登录 [Deno Deploy](https://dash.deno.com/)，**New Project** → 选 GitHub 仓库
3. **Entrypoint 必须选 `deno_index.ts`**（关键步骤）
4. 部署完成后拿到形如 `https://<项目名>.deno.dev` 的地址
5. 把该地址填到 AstrBot **设置 → 网络 → GitHub 加速地址**

### 方式三：直接用 ZIP 安装（最省事）

如果网络实在不通，可以让能上网的人**下载 zip 后发给你**，然后在
**WebUI → 插件 → 从文件安装** 上传安装，完全绕过 GitHub。

### ⚠️ 重要提醒

**你浏览器能打开 GitHub，不代表 AstrBot 所在环境也能访问。**

- AstrBot 在 **服务器 / Docker / 另一台机器** 上运行时，
  要在**那台机器**上验证能否访问 `github.com`
- 浏览器能访问 ≠ Docker 容器能访问（容器可能有独立网络配置）
- 配置加速地址后，**务必重启 AstrBot 或重载插件** 才会生效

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
| `鉴毛` | — | 查看热度榜**第 1 页**（第 1-10 名） |
| `鉴毛 第N页` | `N页`、`页N`、`pN` | **翻页查看榜单**，每页 10 条，最多 100 页（第 1-1000 名） |
| `鉴毛 <名字>` | — | 按名字、别名或 B站 ID 查询（覆盖全部 1000 条） |
| `鉴毛 <数字ID>` | — | 按毛毛 ID 精确查询 |
| `随机词条` | `随机wiki`、`撸词条` | 随机抽一条 Wiki 词条，附带角色贴图 |

### 怎么看 Top 10 以后的毛毛？

有三种方式，**任选其一**：

**① 翻页浏览**（看榜单位置最直观）

```
鉴毛 第2页    →  第 11-20 名
鉴毛 第5页    →  第 41-50 名
鉴毛 第100页  →  第 991-1000 名（最后一页）
```

翻页写法很宽松，以下**都等价**：`鉴毛 2页`、`鉴毛 页2`、`鉴毛 p2`、`鉴毛 第 2 页`

每页底部会提示上一页/下一页，例如：

```
「鉴毛 第1页」上一页 · 「鉴毛 第3页」下一页
```

**② 按名字直接查**（知道是谁最快）

```
鉴毛 焱焰     →  第 801 名，热度 + B站 + 别名
鉴毛 七夜     →  第 1 名
```

支持**名字、别名、B站ID** 的精确与模糊匹配，覆盖全部 1000 条。

**③ 按 ID 精确查**

```
鉴毛 1327
```

> [!TIP]
> **翻页不会产生任何接口请求。** 全量数据已在本地，
> 翻多少页都不影响接口调用量，也完全符合「一天只拉一次」的规范。
>
> 纯数字参数优先按 **毛毛 ID** 解析，不会被误判成页码；
> 只有带「页」或 `p` 前缀（如 `2页`、`p2`）才会当作翻页。

> 与旧版相比：**榜单从固定 Top 10 变为可分页浏览全部 1000 名**，
> 查询范围也从「Top 10」扩大到「全部 1000 条毛毛」。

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
| `HEAT_MAX_PAGES` | `120` | 拉取全量时热度榜最大翻页数（实测 100 页封顶） |
| `RANK_LIMIT` | `10` | 榜单每页展示条数（同时决定分页：100 页 × 10 条） |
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
