"""AstrBot 插件：DeluxeWiki 每日鉴毛 & Wiki 随机角色。

数据来源：DeluxeBOT / DeluxeWiki 公开只读 API
（https://deluxebot.wingmark.cn/about/api）

功能：
1. ``鉴毛``         —— 每日鉴毛热度排行榜 Top 榜
2. ``鉴毛 <关键词>`` —— 按名字/别名/B站ID 查询个人热度与名次
3. ``鉴毛 <ID>``    —— 按毛毛 ID 查询
4. ``随机词条``      —— 随机 Wiki 角色/词条，带角色立绘

设计要点：
- 纯异步：httpx.AsyncClient；
- 严格限速：接口按 IP 限制 1 QPS，插件内置全局节流，避免被封 IP；
- 缓存：榜单 5 分钟、随机词条 1 分钟，避免刷屏打爆接口；
- Dev Token 通过插件配置注入，不硬编码在代码里。
"""

from __future__ import annotations

import asyncio
import os
import re
import tempfile
import time
from datetime import date
from typing import Optional

import httpx

from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, register

# ---------------------------------------------------------------------------
# 常量配置
# ---------------------------------------------------------------------------

API_BASE = "https://deluxebot.wingmark.cn/dw-api"
IMAGE_BASE = "https://deluxebot.wingmark.cn/images/"

HTTP_TIMEOUT = httpx.Timeout(20.0, connect=10.0)

# 接口限速：1 QPS，这里留一点余量用 1.2 秒
MIN_REQUEST_INTERVAL = 1.2

# 缓存时长（秒）
HEAT_CACHE_TTL = 5 * 60
WIKI_CACHE_TTL = 60

# 排行榜展示条数
RANK_LIMIT = 10

# 像素图放大目标边（原始只有 64~120px，放大后群里才看得清）
IMAGE_UPSCALE_TARGET = 384

# 词条正文最多展示字符数（群聊里太长没人看）
CONTENT_MAX_CHARS = 320

MSG_NO_TOKEN = (
    "未配置 Dev Token，无法获取明文数据。\n"
    "请在插件配置中填入 DeluxeWiki 的 Dev Token（联系艾斯申请）。"
)
MSG_TOKEN_INVALID = "Dev Token 无效或已过期，请联系管理员更新配置"
MSG_RATE_LIMITED = "请求太频繁啦，接口限速 1 QPS，请稍后再试"
MSG_NOT_FOUND = "没有找到这个毛毛，换个名字或 ID 试试~"
MSG_NETWORK_ERROR = "请求接口失败，请稍后再试"


# ---------------------------------------------------------------------------
# 限速器
# ---------------------------------------------------------------------------


class RateLimiter:
    """全局节流器：保证任意两次请求间隔不小于 MIN_REQUEST_INTERVAL。

    接口按 IP 限制 1 QPS，超限返回 429。插件内所有请求共用一把锁，
    即使多人同时发指令也不会触发限速。
    """

    def __init__(self, interval: float):
        self._interval = interval
        self._lock = asyncio.Lock()
        self._last = 0.0

    async def acquire(self) -> None:
        async with self._lock:
            wait = self._interval - (time.monotonic() - self._last)
            if wait > 0:
                await asyncio.sleep(wait)
            self._last = time.monotonic()


# ---------------------------------------------------------------------------
# API 客户端
# ---------------------------------------------------------------------------


class DeluxeClient:
    """DeluxeWiki 公开接口客户端。"""

    def __init__(self, token: str):
        self._token = (token or "").strip()
        self._limiter = RateLimiter(MIN_REQUEST_INTERVAL)
        self._client: Optional[httpx.AsyncClient] = None

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            headers = {
                # 部分接口强制要求 UA，缺失返回 403
                "User-Agent": "AstrBot-Plugin-DeluxeWiki/1.0",
                "Accept": "application/json",
            }
            if self._token:
                headers["Authorization"] = f"Bearer {self._token}"
            self._client = httpx.AsyncClient(
                base_url=API_BASE,
                headers=headers,
                timeout=HTTP_TIMEOUT,
                follow_redirects=True,
            )
        return self._client

    async def close(self) -> None:
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
        self._client = None

    async def get(self, path: str, **params) -> Optional[dict | list]:
        """发起一次 GET 请求，返回 JSON 或 None。

        异常按状态码区分抛出，由调用方转换为用户可读提示。
        """
        client = await self._get_client()
        await self._limiter.acquire()
        try:
            resp = await client.get(path, params=params)
        except httpx.HTTPError as exc:
            logger.error(f"[鉴毛] 请求 {path} 失败：{type(exc).__name__}: {exc}")
            raise

        if resp.status_code == 401:
            raise PermissionError("401 未授权")
        if resp.status_code == 429:
            raise RuntimeError("429 限速")
        resp.raise_for_status()
        data = resp.json()

        # 未带有效 token 时，接口返回 {"_k": "..."} 密文
        if isinstance(data, dict) and "_k" in data:
            raise PermissionError("返回密文，说明 Dev Token 缺失或无效")
        return data

    # -- 具体业务接口 -------------------------------------------------

    async def heat_ranking(self, page: int = 1) -> dict:
        """热度排行榜。"""
        return await self.get("/mrjm/heat", page=page)

    async def heat_by_fid(self, fid: int) -> dict:
        """按毛毛 ID 查询热度与名次。"""
        return await self.get(f"/mrjm/heat/fid/{fid}")

    async def random_pages(self, limit: int = 1) -> list:
        """随机 Wiki 词条。"""
        return await self.get("/wiki/pages/random", limit=limit)


# ---------------------------------------------------------------------------
# 插件主体
# ---------------------------------------------------------------------------


@register(
    "astrbot_plugin_deluxewiki",
    "cscbdd392",
    "DeluxeWiki 每日鉴毛热度查询与 Wiki 随机角色",
    "v1.0.0",
)
class DeluxeWikiPlugin(Star):
    """DeluxeWiki 每日鉴毛 & Wiki 随机角色。"""

    def __init__(self, context: Context, config: AstrBotConfig | None = None):
        super().__init__(context)
        self.config = config or {}
        token = str(self.config.get("dev_token", "") or "")
        self.client = DeluxeClient(token)

        # 从配置读取，带兜底默认值
        try:
            self.rank_limit = int(self.config.get("rank_limit", RANK_LIMIT) or RANK_LIMIT)
        except (TypeError, ValueError):
            self.rank_limit = RANK_LIMIT
        try:
            self.content_max_chars = int(
                self.config.get("content_max_chars", CONTENT_MAX_CHARS)
                or CONTENT_MAX_CHARS
            )
        except (TypeError, ValueError):
            self.content_max_chars = CONTENT_MAX_CHARS
        # 做个合理范围保护，避免配置写错导致渲染异常
        self.rank_limit = max(1, min(self.rank_limit, RANK_LIMIT))
        self.content_max_chars = max(80, min(self.content_max_chars, 2000))

        # 简单内存缓存：(拉取时间, 数据)
        self._heat_cache: tuple[float, dict] | None = None

        # 插件私有临时目录，用于存放放大后的图片
        self.temp_dir = os.path.join(
            tempfile.gettempdir(), "astrbot_plugin_deluxewiki"
        )
        try:
            os.makedirs(self.temp_dir, exist_ok=True)
        except OSError as exc:
            logger.warning(f"[鉴毛] 创建临时目录失败：{exc}")
        self._pending_files: list[str] = []

    async def initialize(self):
        if not str(self.config.get("dev_token", "") or "").strip():
            logger.warning(
                "[鉴毛] 未配置 dev_token，接口只会返回密文数据。"
                "请到插件配置中填入 Dev Token。"
            )
        else:
            logger.info("[鉴毛] 插件已加载，Dev Token 已配置")

    async def terminate(self):
        await self.client.close()
        # 清理临时图片
        for path in self._pending_files:
            try:
                os.remove(path)
            except OSError:
                pass
        self._pending_files.clear()
        logger.info("[鉴毛] 插件已卸载")

    # ------------------------------------------------------------------
    # 工具方法
    # ------------------------------------------------------------------

    def _has_token(self) -> bool:
        return bool(str(self.config.get("dev_token", "") or "").strip())

    async def _fetch_ranking(self) -> dict:
        """拉取排行榜（带 5 分钟缓存）。"""
        now = time.time()
        if self._heat_cache and now - self._heat_cache[0] < HEAT_CACHE_TTL:
            return self._heat_cache[1]
        data = await self.client.heat_ranking(page=1)
        self._heat_cache = (now, data)
        return data

    @staticmethod
    def _format_ranking(data: dict, today: date, limit: int = RANK_LIMIT) -> str:
        """把排行榜数据格式化成纯文本。"""
        items = data.get("ranking") or []
        if not items:
            return "排行榜暂无数据"

        lines = [f"🐾 每日鉴毛 · 热度榜  {today:%m/%d}", ""]
        medals = {1: "🥇", 2: "🥈", 3: "🥉"}
        for idx, item in enumerate(items[:limit], start=1):
            name = item.get("name") or "未知"
            heat = item.get("heat", 0)
            bili = item.get("bili")
            medal = medals.get(idx, f"{idx:>2}.")
            suffix = f"（B站：{bili}）" if bili else ""
            lines.append(f"{medal} {name}  🔥{heat}{suffix}")

        lines.append("")
        lines.append("发送「鉴毛 名字」可查询个人热度")
        return "\n".join(lines)

    @staticmethod
    def _format_person(data: dict) -> str:
        """把单人查询结果格式化成纯文本。"""
        ranking = data.get("ranking") or []
        target_fid = data.get("target_fid")
        target_rank = data.get("target_rank")

        target = None
        for item in ranking:
            if item.get("id") == target_fid:
                target = item
                break
        if target is None and ranking:
            target = ranking[0]

        if target is None:
            return MSG_NOT_FOUND

        name = target.get("name") or "未知"
        heat = target.get("heat", 0)
        bili = target.get("bili")
        aliases = target.get("alias") or []

        lines = [f"🐾 {name}"]
        lines.append(f"热度：🔥{heat}")
        if target_rank:
            lines.append(f"排名：第 {target_rank} 名")
        if bili:
            lines.append(f"B站：{bili}")
        if aliases:
            lines.append(f"别名：{'、'.join(str(a) for a in aliases[:5])}")
        return "\n".join(lines)

    @staticmethod
    def _format_wiki(page: dict, max_chars: int = CONTENT_MAX_CHARS) -> str:
        """把 Wiki 词条格式化成纯文本（截断正文）。"""
        title = page.get("title") or "未命名词条"
        content = (page.get("content") or "").strip()
        tags = page.get("tags") or []
        resource_id = page.get("resource_id") or ""

        # 粗略去掉 Markdown 标记，群聊里更易读
        text = content
        text = text.replace("**", "").replace("##", "").replace("#", "")
        text = text.replace("||", "").replace("`", "")
        # 去掉图片/链接语法，保留文字
        text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
        text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
        # 合并连续空白
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
        if len(text) > max_chars:
            text = text[:max_chars].rstrip() + "……"

        lines = [f"📖 {title}"]
        if tags:
            lines.append("标签：" + "、".join(str(t) for t in tags[:5]))
        lines.append("")
        lines.append(text or "（该词条暂无正文）")
        if resource_id:
            lines.append("")
            lines.append(f"词条 ID：{resource_id}")
        return "\n".join(lines)

    @staticmethod
    def _image_url(page: dict) -> Optional[str]:
        """拼接角色立绘的完整 URL。"""
        img = page.get("character_img")
        if not img:
            return None
        img = str(img).strip()
        if not img:
            return None
        if img.startswith("http"):
            return img
        return IMAGE_BASE + img.lstrip("/")

    async def _fetch_scaled_image(self, url: str) -> Optional[bytes]:
        """下载像素图并做最近邻放大，避免群聊里显示过小。

        DeluxeBOT 的角色贴图只有 64~120px，直接发出去在手机上几乎看不清。
        用最近邻（NEAREST）放大可以保持像素风锐利，不会糊。
        任何失败都返回 None，由调用方退化为直接发 URL。
        """
        try:
            async with httpx.AsyncClient(
                timeout=HTTP_TIMEOUT,
                headers={"User-Agent": "AstrBot-Plugin-DeluxeWiki/1.0"},
                follow_redirects=True,
            ) as client:
                resp = await client.get(url)
                resp.raise_for_status()
                raw = resp.content

            # 延迟导入，避免 Pillow 缺失时影响插件加载
            import io

            from PIL import Image

            with Image.open(io.BytesIO(raw)) as im:
                width, height = im.size
                if max(width, height) < 128:
                    # 像素风放大用 NEAREST，保持锐利
                    factor = max(1, IMAGE_UPSCALE_TARGET // max(width, height))
                    if factor > 1:
                        im = im.resize(
                            (width * factor, height * factor),
                            Image.Resampling.NEAREST,
                        )
                # 统一转 PNG（保留透明度）
                buffer = io.BytesIO()
                im.save(buffer, format="PNG", optimize=True)
                return buffer.getvalue()
        except Exception as exc:  # noqa: BLE001 - 图片处理失败不应影响主流程
            logger.warning(f"[鉴毛] 图片处理失败，改用原图链接：{exc}")
            return None

    # ------------------------------------------------------------------
    # 指令
    # ------------------------------------------------------------------

    @filter.command("鉴毛")
    async def mrjm(self, event: AstrMessageEvent):
        """查询每日鉴毛热度排行榜，或按名字/ID 查询个人热度。"""
        if not self._has_token():
            yield event.plain_result(MSG_NO_TOKEN)
            return

        parts = event.message_str.strip().split(maxsplit=1)
        query = parts[1].strip() if len(parts) > 1 else ""

        try:
            if not query:
                # 无参数：展示排行榜
                data = await self._fetch_ranking()
                yield event.plain_result(
                    self._format_ranking(data, date.today(), self.rank_limit)
                )
                return

            # 纯数字 → 按 ID 查询；否则按名字查询
            if query.isdigit():
                data = await self.client.heat_by_fid(int(query))
                yield event.plain_result(self._format_person(data))
                return

            # 按名字查询：排行榜接口不带搜索，这里拉第一页做本地匹配
            data = await self._fetch_ranking()
            ranking = data.get("ranking") or []
            lowered = query.lower()
            matched = None
            for item in ranking:
                names = [str(item.get("name") or "")]
                names.extend(str(a) for a in (item.get("alias") or []))
                bili = item.get("bili")
                if bili:
                    names.append(str(bili))
                if any(lowered in n.lower() for n in names if n):
                    matched = item
                    break

            if matched is None:
                yield event.plain_result(
                    f"排行榜 Top {len(ranking)} 里没有找到「{query}」。\n"
                    f"可以试试发「鉴毛 {query}」的毛毛 ID，或换个名字。"
                )
                return

            # 有 ID 时再查一次，拿到准确名次
            detail = await self.client.heat_by_fid(int(matched["id"]))
            yield event.plain_result(self._format_person(detail))

        except PermissionError as exc:
            logger.error(f"[鉴毛] 鉴权失败：{exc}")
            yield event.plain_result(MSG_TOKEN_INVALID)
        except RuntimeError as exc:
            logger.warning(f"[鉴毛] {exc}")
            yield event.plain_result(MSG_RATE_LIMITED)
        except (httpx.HTTPError, OSError) as exc:
            logger.error(f"[鉴毛] 网络错误：{type(exc).__name__}: {exc}")
            yield event.plain_result(MSG_NETWORK_ERROR)
        except Exception as exc:  # noqa: BLE001 - 兜底，防止插件崩溃
            logger.error(f"[鉴毛] 未知异常：{type(exc).__name__}: {exc}", exc_info=True)
            yield event.plain_result(MSG_NETWORK_ERROR)

    @filter.command("随机词条", alias={"随机wiki", "撸词条"})
    async def random_wiki(self, event: AstrMessageEvent):
        """随机抽取一条 DeluxeWiki 词条，附带角色立绘。"""
        if not self._has_token():
            yield event.plain_result(MSG_NO_TOKEN)
            return

        try:
            pages = await self.client.random_pages(limit=1)
            if not pages:
                yield event.plain_result("没有抽到词条，请稍后再试")
                return
            page = pages[0]

            # 先发立绘（如果有），再发文字
            img_url = self._image_url(page)
            if img_url:
                scaled = await self._fetch_scaled_image(img_url)
                if scaled:
                    # 写入插件临时目录，发送后由插件自行清理
                    path = os.path.join(
                        self.temp_dir,
                        f"dw_{int(time.time() * 1000)}.png",
                    )
                    with open(path, "wb") as fp:
                        fp.write(scaled)
                    yield event.image_result(path)
                    # 记录待清理文件，避免长期占用磁盘
                    self._pending_files.append(path)
                    if len(self._pending_files) > 20:
                        old = self._pending_files.pop(0)
                        try:
                            os.remove(old)
                        except OSError:
                            pass
                else:
                    # 放大失败就退化为直接发原始 URL
                    yield event.image_result(img_url)

            yield event.plain_result(self._format_wiki(page, self.content_max_chars))

        except PermissionError as exc:
            logger.error(f"[鉴毛] 鉴权失败：{exc}")
            yield event.plain_result(MSG_TOKEN_INVALID)
        except RuntimeError as exc:
            logger.warning(f"[鉴毛] {exc}")
            yield event.plain_result(MSG_RATE_LIMITED)
        except (httpx.HTTPError, OSError) as exc:
            logger.error(f"[鉴毛] 网络错误：{type(exc).__name__}: {exc}")
            yield event.plain_result(MSG_NETWORK_ERROR)
        except Exception as exc:  # noqa: BLE001
            logger.error(f"[鉴毛] 未知异常：{type(exc).__name__}: {exc}", exc_info=True)
            yield event.plain_result(MSG_NETWORK_ERROR)
