"""AstrBot 插件：DeluxeWiki 每日鉴毛 & Wiki 词条。

数据来源：DeluxeBOT / DeluxeWiki 公开只读 API
（https://deluxebot.wingmark.cn/about/api）

================================================================
实现严格遵循接口开发者的《接口使用规范》：
1. 完整列表「一天只拉一次」，落盘缓存到 data/plugin_data，重启也不重拉；
2. 查询走本地缓存，正常使用几乎不产生网络请求；
3. 图片 URL 长期缓存（图片本身不变，URL 变了才代表图变了），
   并落盘复用，不重复下载；
4. 图片下载「不限速」，与接口限速分开处理；
5. 接口限速是「滑动时间窗口/平均值」，因此用温和的均速节流，
   而不是机械的「1 秒 1 次」。
================================================================

指令：
- 鉴毛                 热度排行榜
- 鉴毛 <名字|别名|ID>  查询个人热度与排名
- 随机词条             随机 Wiki 词条（带角色贴图）
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import time
from datetime import date, datetime
from typing import Optional

import httpx

from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, StarTools, register

# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------

PLUGIN_NAME = "astrbot_plugin_deluxewiki"

API_BASE = "https://deluxebot.wingmark.cn/dw-api"
IMAGE_BASE = "https://deluxebot.wingmark.cn/images/"

# 接口与图片用不同超时：图片是不限速的普通 CDN，可以短一些
API_TIMEOUT = httpx.Timeout(25.0, connect=10.0)
IMAGE_TIMEOUT = httpx.Timeout(20.0, connect=10.0)

# 接口调用节流：规范说明是「滑动时间窗口/平均值 1 QPS」，
# 这里按均值 1 次/秒执行，另外只在「拉全量」时才会连续请求。
API_MIN_INTERVAL = 1.05

# 全量数据的刷新间隔：规范要求「一天只需拉一次」
FULL_REFRESH_SECONDS = 24 * 60 * 60

# 热度榜分页上限（实测共 100 页 / 1000 条）
HEAT_MAX_PAGES = 120

# 像素贴图放大目标边长
IMAGE_UPSCALE_TARGET = 384

# 排行榜展示条数
RANK_LIMIT = 10
# 词条正文最大字符数
CONTENT_MAX_CHARS = 320

MSG_NO_TOKEN = (
    "未配置 Dev Token，无法获取明文数据。\n"
    "请在插件配置中填入 DeluxeWiki 的 Dev Token（联系艾斯申请）。"
)
MSG_TOKEN_INVALID = "Dev Token 无效或已过期，请联系管理员更新配置"
MSG_NETWORK_ERROR = "请求接口失败，请稍后再试"
MSG_CACHE_EMPTY = "本地数据为空，正在首次同步，请稍后再试"


# ---------------------------------------------------------------------------
# 磁盘缓存
# ---------------------------------------------------------------------------


class DataStore:
    """本地数据仓库：负责 JSON 缓存与图片缓存的读写。

    所有数据都放在 AstrBot 官方的 ``data/plugin_data/<插件名>/`` 下，
    不写进插件安装目录，保证升级不丢数据。
    """

    def __init__(self, data_dir: str):
        self.root = data_dir
        self.images_dir = os.path.join(data_dir, "images")
        os.makedirs(self.images_dir, exist_ok=True)

        self.heat_file = os.path.join(data_dir, "heat_all.json")
        self.wiki_file = os.path.join(data_dir, "wiki_all.json")

    # -- JSON ---------------------------------------------------------

    def read_json(self, path: str) -> Optional[dict]:
        if not os.path.isfile(path):
            return None
        try:
            with open(path, "r", encoding="utf-8") as fp:
                return json.load(fp)
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning(f"[鉴毛] 读取缓存失败 {os.path.basename(path)}：{exc}")
            return None

    def write_json(self, path: str, payload: dict) -> None:
        """原子写入，避免下载中途被打断留下坏文件。"""
        tmp = path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as fp:
                json.dump(payload, fp, ensure_ascii=False)
            os.replace(tmp, path)
        except OSError as exc:
            logger.error(f"[鉴毛] 写入缓存失败 {os.path.basename(path)}：{exc}")

    # -- 图片 ---------------------------------------------------------

    @staticmethod
    def _image_key(url: str) -> str:
        """用 URL 的哈希做文件名。

        规范明确：图片本身不变，URL 变了才代表图片变了。
        所以「URL → 本地文件」的映射可以长期复用，无需失效检查。
        """
        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:32]
        return digest + ".png"

    def image_path(self, url: str) -> str:
        return os.path.join(self.images_dir, self._image_key(url))

    def has_image(self, url: str) -> bool:
        path = self.image_path(url)
        return os.path.isfile(path) and os.path.getsize(path) > 0


# ---------------------------------------------------------------------------
# 接口客户端
# ---------------------------------------------------------------------------


class DeluxeClient:
    """DeluxeWiki 公开接口客户端（只读）。"""

    def __init__(self, token: str):
        self._token = (token or "").strip()
        self._lock = asyncio.Lock()
        self._last_call = 0.0
        self._api: Optional[httpx.AsyncClient] = None
        self._img: Optional[httpx.AsyncClient] = None

    async def _api_client(self) -> httpx.AsyncClient:
        if self._api is None or self._api.is_closed:
            headers = {
                # 部分接口强制要求 UA，缺失返回 403
                "User-Agent": "AstrBot-Plugin-DeluxeWiki/2.0",
                "Accept": "application/json",
            }
            if self._token:
                headers["Authorization"] = f"Bearer {self._token}"
            self._api = httpx.AsyncClient(
                base_url=API_BASE, headers=headers, timeout=API_TIMEOUT,
                follow_redirects=True,
            )
        return self._api

    async def _image_client(self) -> httpx.AsyncClient:
        if self._img is None or self._img.is_closed:
            self._img = httpx.AsyncClient(
                headers={"User-Agent": "AstrBot-Plugin-DeluxeWiki/2.0"},
                timeout=IMAGE_TIMEOUT,
                follow_redirects=True,
            )
        return self._img

    async def close(self) -> None:
        for c in (self._api, self._img):
            if c is not None and not c.is_closed:
                await c.aclose()
        self._api = None
        self._img = None

    async def _throttle(self) -> None:
        """均值 1 QPS 的温和节流（规范：滑动窗口，限制的是平均值）。"""
        async with self._lock:
            wait = API_MIN_INTERVAL - (time.monotonic() - self._last_call)
            if wait > 0:
                await asyncio.sleep(wait)
            self._last_call = time.monotonic()

    async def get(self, path: str, **params):
        client = await self._api_client()
        await self._throttle()
        resp = await client.get(path, params=params)

        if resp.status_code == 401:
            raise PermissionError("401")
        if resp.status_code == 429:
            raise RuntimeError("429")
        resp.raise_for_status()
        data = resp.json()

        # token 无效时返回密文 {"_k": "..."}
        if isinstance(data, dict) and "_k" in data:
            raise PermissionError("encrypted")
        return data

    async def fetch_image(self, url: str) -> Optional[bytes]:
        """下载图片（规范：图片下载本身不限速，这里也不做节流）。"""
        client = await self._image_client()
        resp = await client.get(url)
        resp.raise_for_status()
        return resp.content


# ---------------------------------------------------------------------------
# 插件
# ---------------------------------------------------------------------------


@register(
    PLUGIN_NAME,
    "cscbdd392",
    "DeluxeWiki 每日鉴毛热度查询与 Wiki 随机词条（本地缓存，一天只拉一次全量数据）",
    "v2.1.0",
)
class DeluxeWikiPlugin(Star):
    """DeluxeWiki 每日鉴毛 & Wiki 词条。"""

    def __init__(self, context: Context, config: AstrBotConfig | None = None):
        super().__init__(context)
        self.config = config or {}

        token = str(self.config.get("dev_token", "") or "")
        self.client = DeluxeClient(token)

        self.data_dir = self._resolve_data_dir()
        self.store = DataStore(self.data_dir)

        # 每页固定 10 条（与接口单页条数一致，群里也好读），不支持配置修改
        self.content_max_chars = self._int_cfg(
            "content_max_chars", CONTENT_MAX_CHARS, 80, 2000
        )

        # 内存索引，避免每次都解析 JSON
        self._heat_index: dict[int, dict] = {}
        self._heat_rank: dict[int, int] = {}
        self._wiki_pages: list[dict] = []

        # 全量同步互斥锁，防止并发重复拉取
        self._sync_lock = asyncio.Lock()

    def _int_cfg(self, key: str, default: int, low: int, high: int) -> int:
        try:
            value = int(self.config.get(key, default) or default)
        except (TypeError, ValueError):
            value = default
        return max(low, min(value, high))

    def _resolve_data_dir(self) -> str:
        """解析数据目录（同样遵循 plugin_data 规范）。"""
        try:
            return str(StarTools.get_data_dir(PLUGIN_NAME))
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                f"[鉴毛] StarTools 不可用（{type(exc).__name__}），回退到 plugin_data"
            )
            try:
                from astrbot.core.utils.astrbot_path import get_astrbot_data_path

                path = os.path.join(
                    str(get_astrbot_data_path()), "plugin_data", PLUGIN_NAME
                )
            except Exception:  # noqa: BLE001
                path = os.path.join(
                    os.path.dirname(os.path.abspath(__file__)), "data"
                )
            os.makedirs(path, exist_ok=True)
            return path

    # ------------------------------------------------------------------
    # 生命周期
    # ------------------------------------------------------------------

    async def initialize(self):
        if not self._has_token():
            logger.warning(
                "[鉴毛] 未配置 dev_token，接口只会返回密文数据。请到插件配置中填写。"
            )
        else:
            logger.info("[鉴毛] Dev Token 已配置")

        logger.info(f"[鉴毛] 数据目录：{self.data_dir}")

        # 启动时只读本地缓存，不发起任何网络请求
        self._load_local()
        if not self._heat_index and not self._wiki_pages:
            logger.info("[鉴毛] 本地无缓存，将在收到首个指令时同步一次全量数据")
        else:
            logger.info(
                f"[鉴毛] 已加载本地缓存：热度 {len(self._heat_index)} 条，"
                f"词条 {len(self._wiki_pages)} 条"
            )

    async def terminate(self):
        await self.client.close()
        logger.info("[鉴毛] 插件已卸载")

    def _has_token(self) -> bool:
        return bool(str(self.config.get("dev_token", "") or "").strip())

    # ------------------------------------------------------------------
    # 全量数据：一天只拉一次
    # ------------------------------------------------------------------

    def _load_local(self) -> None:
        """把落盘的 JSON 载入内存索引。"""
        heat = self.store.read_json(self.store.heat_file)
        if heat and isinstance(heat.get("items"), list):
            self._heat_index = {int(i["id"]): i for i in heat["items"] if "id" in i}
            self._heat_rank = {
                int(i["id"]): idx
                for idx, i in enumerate(heat["items"], start=1)
                if "id" in i
            }

        wiki = self.store.read_json(self.store.wiki_file)
        if wiki and isinstance(wiki.get("items"), list):
            self._wiki_pages = wiki["items"]

    def _is_stale(self, path: str) -> bool:
        """判断缓存是否超过一天。"""
        if not os.path.isfile(path):
            return True
        try:
            payload = self.store.read_json(path)
            if not payload:
                return True
            saved_at = float(payload.get("saved_at", 0))
        except (TypeError, ValueError):
            return True
        return (time.time() - saved_at) >= FULL_REFRESH_SECONDS

    async def _ensure_full_data(self) -> None:
        """确保本地有全量数据；过期则（一天内最多一次）重新同步。

        同步策略：
        - 本地内存有数据且文件未过期 → 直接返回，零网络请求；
        - 否则进入锁再检查一次（防止并发重复拉取），然后拉取全量；
        - 拉取失败时保留旧缓存，不影响已有数据的使用。
        """
        if not self._has_token():
            return

        need_heat = not self._heat_index or self._is_stale(self.store.heat_file)
        need_wiki = not self._wiki_pages or self._is_stale(self.store.wiki_file)
        if not (need_heat or need_wiki):
            return

        async with self._sync_lock:
            # 等锁期间可能已被别的请求同步好，再检查一次
            if not self._heat_index:
                self._load_local()
                need_heat = True
            if not self._wiki_pages:
                self._load_local()
                need_wiki = True

            need_heat = (
                (not self._heat_index) or self._is_stale(self.store.heat_file)
            )
            need_wiki = (
                (not self._wiki_pages) or self._is_stale(self.store.wiki_file)
            )
            if not (need_heat or need_wiki):
                return

            if need_heat:
                try:
                    await self._sync_heat()
                except (PermissionError, RuntimeError):
                    raise
                except httpx.HTTPError as exc:
                    logger.warning(f"[鉴毛] 热度榜同步失败，沿用旧缓存：{exc}")

            if need_wiki:
                try:
                    await self._sync_wiki()
                except (PermissionError, RuntimeError):
                    raise
                except httpx.HTTPError as exc:
                    logger.warning(f"[鉴毛] Wiki 同步失败，沿用旧缓存：{exc}")

    async def _sync_heat(self) -> None:
        """翻页拉取完整热度榜，一天一次。"""
        logger.info("[鉴毛] 开始同步完整热度榜（一天一次的全量拉取）")
        t0 = time.time()
        all_items: list[dict] = []
        seen: set[int] = set()

        for page in range(1, HEAT_MAX_PAGES + 1):
            try:
                data = await self.client.get("/mrjm/heat", page=page)
            except (PermissionError, RuntimeError):
                raise
            except httpx.HTTPError as exc:
                logger.warning(f"[鉴毛] 热度榜第 {page} 页拉取失败：{exc}")
                break

            items = data.get("ranking") or []
            for item in items:
                item_id = item.get("id")
                if item_id is None or item_id in seen:
                    continue
                seen.add(item_id)
                all_items.append(item)

            if not data.get("has_next") or not items:
                break

        if not all_items:
            logger.warning("[鉴毛] 热度榜同步结果为空，保留旧缓存")
            return

        self.store.write_json(
            self.store.heat_file,
            {"saved_at": time.time(), "items": all_items},
        )
        self._heat_index = {int(i["id"]): i for i in all_items if "id" in i}
        self._heat_rank = {
            int(i["id"]): idx for idx, i in enumerate(all_items, start=1) if "id" in i
        }
        logger.info(
            f"[鉴毛] 热度榜同步完成：{len(all_items)} 条，"
            f"耗时 {time.time() - t0:.1f}s（下次刷新在 24 小时后）"
        )

    async def _sync_wiki(self) -> None:
        """拉取全部 Wiki 词条，一天一次。"""
        logger.info("[鉴毛] 开始同步完整 Wiki 词条")
        t0 = time.time()
        items: list[dict] = []
        page = 1

        while page <= 20:
            data = await self.client.get("/wiki/pages", page=page, page_size=100)
            batch = data.get("items") or []
            items.extend(batch)
            total_pages = int(data.get("total_pages") or 1)
            if page >= total_pages or not batch:
                break
            page += 1

        if not items:
            logger.warning("[鉴毛] Wiki 同步结果为空，保留旧缓存")
            return

        self.store.write_json(
            self.store.wiki_file, {"saved_at": time.time(), "items": items}
        )
        self._wiki_pages = items
        logger.info(
            f"[鉴毛] Wiki 同步完成：{len(items)} 条，耗时 {time.time() - t0:.1f}s"
        )

    # ------------------------------------------------------------------
    # 图片缓存（URL 变了才重新下载）
    # ------------------------------------------------------------------

    async def _local_image(self, url: str) -> Optional[str]:
        """返回本地图片路径；没有则下载并落盘（图片不限速）。"""
        if not url:
            return None
        path = self.store.image_path(url)
        if self.store.has_image(url):
            return path

        try:
            raw = await self.client.fetch_image(url)
        except (httpx.HTTPError, OSError) as exc:
            logger.warning(f"[鉴毛] 图片下载失败：{url} - {exc}")
            return None

        converted = self._process_image(raw)
        if converted is None:
            return None
        try:
            with open(path, "wb") as fp:
                fp.write(converted)
        except OSError as exc:
            logger.warning(f"[鉴毛] 图片落盘失败：{exc}")
            return None
        return path

    @staticmethod
    def _process_image(raw: bytes) -> Optional[bytes]:
        """像素贴图最近邻放大，转 PNG 保留透明通道。任何异常返回 None。"""
        try:
            import io

            from PIL import Image

            with Image.open(io.BytesIO(raw)) as im:
                width, height = im.size
                if max(width, height) < 128:
                    factor = max(1, IMAGE_UPSCALE_TARGET // max(width, height))
                    if factor > 1:
                        im = im.resize(
                            (width * factor, height * factor),
                            Image.Resampling.NEAREST,
                        )
                buffer = io.BytesIO()
                im.save(buffer, format="PNG", optimize=True)
                return buffer.getvalue()
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"[鉴毛] 图片处理失败：{exc}")
            return None

    # ------------------------------------------------------------------
    # 格式化
    # ------------------------------------------------------------------

    def _format_ranking(
        self, page: int = 1, page_size: int = RANK_LIMIT
    ) -> str:
        """格式化排行榜的某一页。

        全量数据已在本地，翻页不会产生任何接口请求。
        """
        if not self._heat_index:
            return MSG_CACHE_EMPTY

        ordered = sorted(self._heat_rank.items(), key=lambda kv: kv[1])
        total = len(ordered)
        total_pages = max(1, (total + page_size - 1) // page_size)
        page = max(1, min(page, total_pages))

        start = (page - 1) * page_size
        chunk = ordered[start : start + page_size]

        medals = {1: "🥇", 2: "🥈", 3: "🥉"}
        header = f"🐾 每日鉴毛 · 热度榜  {date.today():%m/%d}"
        if total_pages > 1:
            header += f"  （第 {page}/{total_pages} 页）"
        lines = [header, ""]

        rank_no = start + 1
        for item_id, rank in chunk:
            item = self._heat_index.get(item_id) or {}
            name = item.get("name") or "未知"
            heat = item.get("heat", 0)
            bili = item.get("bili")
            # 前三名用奖牌；其余显示真实名次
            prefix = medals.get(rank, f"{rank:>4}.")
            suffix = f"（B站：{bili}）" if bili else ""
            lines.append(f"{prefix} {name}  🔥{heat}{suffix}")
            rank_no += 1

        lines.append("")
        nav = []
        if page > 1:
            nav.append(f"「鉴毛 第{page - 1}页」上一页")
        if page < total_pages:
            nav.append(f"「鉴毛 第{page + 1}页」下一页")
        if nav:
            lines.append(" · ".join(nav))
        lines.append(
            f"共收录 {total} 位毛毛 · 发送「鉴毛 名字」或「鉴毛 第N页」"
        )
        return "\n".join(lines)

    def _parse_page_query(self, query: str) -> Optional[int]:
        """识别翻页参数：第N页 / N页 / 页N / pN。

        只在明确表达"翻页"时才返回页码，避免把纯数字 ID 误判成页码。
        """
        text = query.strip().lower()
        if not text:
            return None
        m = re.fullmatch(r"第?\s*(\d{1,4})\s*页", text)
        if m:
            return int(m.group(1))
        m = re.fullmatch(r"页\s*(\d{1,4})", text)
        if m:
            return int(m.group(1))
        m = re.fullmatch(r"p\s*(\d{1,4})", text)
        if m:
            return int(m.group(1))
        return None

    def _max_rank_page(self) -> int:
        """当前数据下的最大页码，用于给用户可读的报错。"""
        total = len(self._heat_index)
        return max(1, (total + RANK_LIMIT - 1) // RANK_LIMIT)

    def _find_person(self, query: str) -> Optional[tuple[dict, int]]:
        """在本地缓存里查找：先按 ID，再按名字/别名/B站名。"""
        # 纯数字 → ID
        if query.isdigit():
            fid = int(query)
            item = self._heat_index.get(fid)
            if item:
                return item, self._heat_rank.get(fid, 0)
            return None

        lowered = query.lower()
        best: Optional[tuple[dict, int]] = None
        for fid, item in self._heat_index.items():
            names = [str(item.get("name") or "")]
            names.extend(str(a) for a in (item.get("alias") or []))
            bili = item.get("bili")
            if bili:
                names.append(str(bili))
            if any(lowered == n.lower() for n in names if n):
                return item, self._heat_rank.get(fid, 0)
            if best is None and any(lowered in n.lower() for n in names if n):
                best = (item, self._heat_rank.get(fid, 0))
        return best

    @staticmethod
    def _format_person(item: dict, rank: int) -> str:
        name = item.get("name") or "未知"
        heat = item.get("heat", 0)
        bili = item.get("bili")
        aliases = item.get("alias") or []

        lines = [f"🐾 {name}"]
        lines.append(f"热度：🔥{heat}")
        if rank:
            lines.append(f"排名：第 {rank} 名")
        if bili:
            lines.append(f"B站：{bili}")
        if aliases:
            lines.append(f"别名：{'、'.join(str(a) for a in aliases[:5])}")
        return "\n".join(lines)

    def _format_wiki(self, page: dict) -> str:
        title = page.get("title") or "未命名词条"
        content = (page.get("content") or "").strip()
        tags = page.get("tags") or []
        resource_id = page.get("resource_id") or ""

        text = content
        text = text.replace("**", "").replace("##", "").replace("#", "")
        text = text.replace("||", "").replace("`", "")
        text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
        text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
        if len(text) > self.content_max_chars:
            text = text[: self.content_max_chars].rstrip() + "……"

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
        img = page.get("character_img")
        if not img:
            return None
        img = str(img).strip()
        if not img:
            return None
        if img.startswith("http"):
            return img
        return IMAGE_BASE + img.lstrip("/")

    # ------------------------------------------------------------------
    # 指令
    # ------------------------------------------------------------------

    @filter.command("鉴毛")
    async def mrjm(self, event: AstrMessageEvent):
        """查询每日鉴毛热度榜，或按名字/ID 查询个人热度。"""
        if not self._has_token():
            yield event.plain_result(MSG_NO_TOKEN)
            return

        parts = event.message_str.strip().split(maxsplit=1)
        query = parts[1].strip() if len(parts) > 1 else ""

        try:
            # 首次使用（或缓存过期）时同步一次全量数据，一天最多一次
            await self._ensure_full_data()

            if not self._heat_index:
                yield event.plain_result(MSG_CACHE_EMPTY)
                return

            if not query:
                yield event.plain_result(self._format_ranking(page=1))
                return

            # 翻页：鉴毛 第2页 / 鉴毛 2页 / 鉴毛 页2 / 鉴毛 p2
            page = self._parse_page_query(query)
            if page is not None:
                max_page = self._max_rank_page()
                if page < 1:
                    yield event.plain_result("页码从 1 开始哦，发「鉴毛」看第一页。")
                    return
                if page > max_page:
                    yield event.plain_result(
                        f"总共只有 {max_page} 页（{len(self._heat_index)} 位毛毛），"
                        f"没有第 {page} 页。"
                    )
                    return
                yield event.plain_result(self._format_ranking(page=page))
                return

            found = self._find_person(query)
            if found is None:
                yield event.plain_result(
                    f"没有找到「{query}」。\n"
                    f"可以试试名字、别名、B站ID，或直接发毛毛 ID。\n"
                    f"想看榜单位置？发「鉴毛 第N页」逐页翻。"
                )
                return
            item, rank = found
            yield event.plain_result(self._format_person(item, rank))

        except PermissionError as exc:
            logger.error(f"[鉴毛] 鉴权失败：{exc}")
            yield event.plain_result(MSG_TOKEN_INVALID)
        except RuntimeError as exc:
            logger.warning(f"[鉴毛] 触发限速：{exc}")
            yield event.plain_result("接口限速了，请稍后再试")
        except (httpx.HTTPError, OSError) as exc:
            logger.error(f"[鉴毛] 网络错误：{type(exc).__name__}: {exc}")
            # 有本地缓存时不影响使用
            if self._heat_index:
                yield event.plain_result(self._format_ranking(page=1))
            else:
                yield event.plain_result(MSG_NETWORK_ERROR)
        except Exception as exc:  # noqa: BLE001
            logger.error(f"[鉴毛] 异常：{type(exc).__name__}: {exc}", exc_info=True)
            yield event.plain_result(MSG_NETWORK_ERROR)

    @filter.command("随机词条", alias={"随机wiki", "撸词条"})
    async def random_wiki(self, event: AstrMessageEvent):
        """随机抽取一条 Wiki 词条（数据来自本地缓存）。"""
        if not self._has_token():
            yield event.plain_result(MSG_NO_TOKEN)
            return

        try:
            # 首次使用（或缓存过期）时同步一次全量数据，一天最多一次
            await self._ensure_full_data()

            if not self._wiki_pages:
                yield event.plain_result(MSG_CACHE_EMPTY)
                return

            import random

            page = random.choice(self._wiki_pages)

            img_url = self._image_url(page)
            if img_url:
                local = await self._local_image(img_url)
                if local:
                    yield event.image_result(local)
                else:
                    yield event.image_result(img_url)

            yield event.plain_result(self._format_wiki(page))

        except PermissionError as exc:
            logger.error(f"[鉴毛] 鉴权失败：{exc}")
            yield event.plain_result(MSG_TOKEN_INVALID)
        except (httpx.HTTPError, OSError) as exc:
            logger.error(f"[鉴毛] 网络错误：{type(exc).__name__}: {exc}")
            yield event.plain_result(MSG_NETWORK_ERROR)
        except Exception as exc:  # noqa: BLE001
            logger.error(f"[鉴毛] 异常：{type(exc).__name__}: {exc}", exc_info=True)
            yield event.plain_result(MSG_NETWORK_ERROR)
