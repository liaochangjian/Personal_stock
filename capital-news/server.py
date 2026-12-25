#!/usr/bin/env python3
"""今日资金关注股资讯台：拉取当日快讯与公告，并关联到资金净流入靠前的股票。"""

from __future__ import annotations

import gzip
import hashlib
import json
import re
import ssl
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, urlparse
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
WATCHLIST_FILE = ROOT / "watchlist.json"
PROFILE_CACHE_FILE = ROOT / "profile-cache.json"
TZ = timezone(timedelta(hours=8))
HOST = "127.0.0.1"
PORT = 8765
CACHE_TTL = 45
UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)
SSL_CTX = ssl.create_default_context()

NOISE_TAGS = {
    "融资融券",
    "沪股通",
    "深股通",
    "富时罗素",
    "标准普尔",
    "MSCI中国",
    "证金持股",
    "央国企改革",
    "国企改革",
    "创投",
    "参股券商",
    "参股银行",
    "参股保险",
    "长江三角",
    "深圳特区",
    "一带一路",
    "贬值受益",
    "高送转",
    "举牌",
    "股权转让",
    "股权激励",
    "预盈预增",
    "昨日涨停",
    "昨日连板",
    "昨日触板",
    "昨日高振幅",
    "ST板块",
    "新股与次新股",
    "注册制次新股",
    "转债标的",
    "养老金",
    "社保重仓",
    "基金重仓",
    "机构重仓",
    "QFII重仓",
    "信托重仓",
    "券商重仓",
    "创业板综",
    "独角兽",
    "网红经济",
    "新零售",
    "西部大开发",
    "乡村振兴",
    "雄安新区",
    "稀缺资源",
    "知识产权",
    "在线教育",
    "职业教育",
    "互联网服务",
    "智能穿戴",
    "消费电子",
    "新能源车",
    "充电桩",
    "锂电池",
    "互联网医疗",
    "数字经济",
    "深成500",
    "中证500",
    "沪深300",
    "上证180",
    "上证380",
    "AH股",
    "B股",
    "GDR",
    "AB股",
}

BROAD_WORDS = {
    "算力",
    "包装",
    "航天",
    "新能源",
    "人工智能",
    "AI",
    "芯片",
    "机器人",
    "5G",
    "大数据",
    "云计算",
    "军工",
    "软件",
    "互联网",
    "消费",
    "医药",
    "电子",
    "通信",
    "计算机",
    "新材料",
    "物联网",
    "区块链",
    "元宇宙",
    "国产软件",
    "数据要素",
}

GENERIC_INDUSTRY = {"塑料", "综合", "其他", "贸易", "零售"}

INDUSTRY_GATES = {
    "医疗器械": ("医疗", "医药", "生物", "制药"),
    "创新药": ("医疗", "医药", "生物", "制药"),
    "CRO": ("医疗", "医药", "生物", "制药"),
    "医疗服务": ("医疗", "医药", "生物", "制药"),
    "创新医疗服务": ("医疗", "医药", "生物", "制药"),
}

TITLE_ONLY_FACES = {
    "AI智能体",
    "AI应用",
    "AIGC",
    "ChatGPT",
    "DeepSeek",
    "AI视频",
    "物理AI",
    "智能家居",
    "数字货币",
}

NO_STANDALONE_FACES = {
    "DeepSeek",
    "ChatGPT",
    "Kimi",
    "OpenAI",
}

FOREIGN_REPLY_MARKERS = (
    "互动易",
    "互动平台",
    "董秘回复",
    "投资者问",
)

OFFICIAL_REPLY_MARKERS = (
    "商务部",
    "外交部",
    "发言人",
    "海关",
    "央行",
    "证监会",
    "国务院",
)

MAJOR_OPERATING = (
    "年报",
    "半年报",
    "季报",
    "业绩",
    "预告",
    "快报",
    "重组",
    "收购",
    "出售",
    "中标",
    "合同",
    "立案",
    "处罚",
    "问询",
    "停牌",
    "复牌",
    "回购",
    "增持",
    "减持",
    "分红",
    "定增",
    "配股",
)

MAJOR_SENTIMENT = (
    "政策",
    "规划",
    "印发",
    "批准",
    "落地",
    "突破",
    "首次",
    "制裁",
    "出口管制",
    "禁令",
    "国常会",
    "证监会",
    "工信部",
    "发改委",
)

WRAP_MARKERS = (
    "收评",
    "午评",
    "连板",
    "涨停",
    "跌停",
    "涨跌停",
    "资金监控",
    "净流入",
    "净买入",
    "净卖出",
    "ETF",
    "领涨",
    "拉升",
    "走强",
    "活跃",
    "晋级",
    "触及",
    "收涨",
    "飘红",
    "板块爆发",
    "涨超",
)

GENERIC_FACES = {
    "半导体",
    "软件开发",
    "消费电子",
    "数据中心",
    "计算机设备",
    "IT服务",
    "通信设备",
    "汽车零部件",
    "医疗服务",
    "广告营销",
    "节能环保",
    "小金属",
    "传感器",
    "第三代半导体",
    "工业互联网",
    "智能驾驶",
    "车联网",
    "医疗器械",
    "数据安全",
    "网络安全",
    "量子科技",
    "商业航天",
    "人形机器人",
}

FACE_ALIASES = {
    "网络安全": ("网络安全", "信息安全"),
    "商业航天": ("商业航天", "卫星互联网", "卫星发射", "千帆星座", "卫星小镇"),
    "人形机器人": ("人形机器人", "具身智能"),
    "AI芯片": ("AI芯片", "人工智能芯片"),
    "ChatGPT": ("ChatGPT", "OpenAI"),
    "先进封装": ("先进封装", "3D DRAM", "3D SRAM"),
}

# 同一板块在股票标签、新闻题材和新闻正文里会使用不同名称。按板块归并，避免逐条新闻补词。
SECTOR_GROUPS = {
    "半导体": (
        "半导体", "半导体芯片", "半导体设备", "半导体材料", "第三代半导体",
        "集成电路", "芯片", "光刻机", "存储芯片", "先进封装", "EDA",
    ),
    "商业航天": ("商业航天", "卫星互联网", "卫星发射", "卫星通信", "遥感卫星", "低轨卫星", "航天"),
    "低空经济": ("低空经济", "无人机", "飞行汽车", "eVTOL"),
    "大飞机": ("大飞机", "民用航空", "航空发动机"),
    "人形机器人": ("人形机器人", "具身智能", "机器人"),
    "汽车零部件": ("汽车零部件", "汽车热管理", "底盘与发动机系统", "热管理"),
    "汽车电子": ("汽车电子",),
    "燃料电池": ("燃料电池", "氢能"),
    "包装印刷": ("包装印刷", "纸包装", "包装材料"),
    "电子烟": ("电子烟", "新型烟草"),
    "工业大麻": ("工业大麻",),
    "量子科技": ("量子科技", "量子计算", "量子通信"),
    "食品安全": ("食品安全",),
    "PCB": ("PCB", "印制电路板", "线路板"),
    "玻璃基板": ("玻璃基板",),
    "MLCC": ("MLCC",),
    "智算中心": ("智算中心", "数据中心", "液冷服务器"),
    "存储芯片": ("存储芯片",),
    "网络安全": ("网络安全", "信息安全"),
    "检测服务": ("检测服务", "检验检测", "计量服务"),
    "自动化设备": ("自动化设备", "工控设备"),
}

# 不属于行业板块的标签：交易属性、资本运作、地域和持仓。
NON_SECTOR_TAGS = {
    "减持计划",
    "增持计划",
    "回购",
    "基金减仓",
    "基金增仓",
    "QFII新进",
    "破增发价股",
    "小盘成长",
    "小盘股",
    "大盘股",
    "最近多板",
    "昨日高换手",
    "参股新三板",
    "新型工业化",
}

MAJOR_SECTOR_EVENTS = (
    "出口管制",
    "管制",
    "制裁",
    "禁令",
    "法案",
    "立法",
    "关税",
    "限制出口",
    "出口限制",
    "实体清单",
    "反制",
    "政策",
    "规划",
    "国务院",
    "国会",
    "实施细则",
    "修订",
    "监管",
    "技术突破",
    "新突破",
)

COMPANY_AFFAIR_MARKERS = (
    "IPO",
    "成立",
    "回购股份",
    "减持",
    "澄清",
    "互动易",
    "互动平台",
    "董秘",
    "投资者问",
    "可转债",
    "增发",
    "公司目前",
    "表示，公司",
    "表示，从",
)

CONFLICT_MARKERS = (
    "袭击",
    "击落",
    "拦截",
    "遭袭",
    "复仇",
    "导弹",
    "空袭",
)

_cache_lock = threading.Lock()
_cache = {"ts": 0.0, "payload": None}


def now_cn() -> datetime:
    return datetime.now(TZ)


def today_str() -> str:
    return now_cn().strftime("%Y-%m-%d")


def http_get(url: str, headers: dict | None = None, timeout: int = 14) -> bytes:
    req = Request(url, headers={"User-Agent": UA, **(headers or {})})
    with urlopen(req, timeout=timeout, context=SSL_CTX) as resp:
        raw = resp.read()
        encoding = (resp.headers.get("Content-Encoding") or "").lower()
    if encoding == "gzip" or raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    return raw


def http_json(url: str, headers: dict | None = None, timeout: int = 14):
    raw = http_get(url, headers=headers, timeout=timeout)
    return json.loads(raw.decode("utf-8", "replace"))


def yi(value) -> float:
    try:
        return round(float(value) / 1e8, 2)
    except (TypeError, ValueError):
        return 0.0


def clean_html(text: str) -> str:
    text = re.sub(r"<[^>]+>", "", text or "")
    return re.sub(r"\s+", " ", text).strip()


def normalize_title(text: str) -> str:
    text = clean_html(text)
    text = re.sub(r"^【|】$", "", text)
    text = re.sub(r"[^\w\u4e00-\u9fff]+", "", text)
    return text.lower()


def grade_rank(grade: str) -> int:
    return {"S": 0, "A": 1, "B": 2, "C": 3, "D": 4, "E": 5}.get(grade, 9)


def better_grade(a: str, b: str) -> str:
    return a if grade_rank(a) <= grade_rank(b) else b


def fetch_capital_stocks(limit: int = 20) -> list[dict]:
    fields = "f12,f14,f2,f3,f62,f184,f100,f103"
    url = (
        "https://push2.eastmoney.com/api/qt/clist/get?"
        f"pn=1&pz={limit}&po=1&np=1&fltt=2&invt=2&fid=f62"
        "&fs=m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23"
        f"&fields={fields}"
    )
    data = http_json(
        url,
        headers={"Referer": "https://data.eastmoney.com/zjlx/detail.html"},
    )
    rows = ((data.get("data") or {}).get("diff")) or []
    if isinstance(rows, dict):
        rows = list(rows.values())
    stocks = []
    for idx, row in enumerate(rows, start=1):
        name = str(row.get("f14") or "").strip()
        code = str(row.get("f12") or "").strip()
        if not name or not code:
            continue
        concepts = [
            item.strip()
            for item in str(row.get("f103") or "").split(",")
            if item.strip() and item.strip() != "-"
        ]
        stocks.append(
            {
                "rank": idx,
                "code": code,
                "name": name,
                "price": row.get("f2"),
                "change_pct": row.get("f3"),
                "main_inflow": row.get("f62") or 0,
                "main_inflow_yi": yi(row.get("f62")),
                "main_inflow_pct": row.get("f184"),
                "industry": str(row.get("f100") or "").replace("Ⅱ", "").strip(),
                "concepts": concepts,
            }
        )
    return stocks


def market_prefix(code: str) -> str:
    if code.startswith(("5", "6", "9")):
        return "1"
    return "0"


def load_watchlist() -> list[str]:
    if not WATCHLIST_FILE.exists():
        return []
    try:
        data = json.loads(WATCHLIST_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    codes = data.get("codes") if isinstance(data, dict) else data
    if not isinstance(codes, list):
        return []
    cleaned = []
    for code in codes:
        code = str(code).strip()
        if re.fullmatch(r"\d{6}", code) and code not in cleaned:
            cleaned.append(code)
    return cleaned


def save_watchlist(codes: list[str]) -> None:
    WATCHLIST_FILE.write_text(
        json.dumps({"codes": codes}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def search_stocks(keyword: str) -> list[dict]:
    keyword = (keyword or "").strip()
    if not keyword:
        return []
    url = (
        "https://search-codetable.eastmoney.com/codetable/search/web?"
        f"client=web&keyword={quote(keyword)}&pageIndex=1&pageSize=12"
    )
    payload = http_json(url, headers={"Referer": "https://so.eastmoney.com/"})
    results = []
    for row in payload.get("result") or []:
        code = str(row.get("code") or "")
        name = str(row.get("shortName") or "")
        kind = str(row.get("securityTypeName") or "")
        if not re.fullmatch(r"\d{6}", code) or not name:
            continue
        if kind and not any(token in kind for token in ("A", "京")):
            continue
        results.append({"code": code, "name": name, "market": kind})
    return results


def quote_symbol(code: str) -> str:
    if code.startswith(("4", "8", "92")):
        return f"bj{code}"
    if code.startswith(("5", "6", "9")):
        return f"sh{code}"
    return f"sz{code}"


def f10_code(code: str) -> str:
    symbol = quote_symbol(code)
    return symbol[:2].upper() + code


def fetch_main_inflow(code: str):
    secid = f"{market_prefix(code)}.{code}"
    url = (
        "https://push2.eastmoney.com/api/qt/stock/fflow/kline/get?"
        f"lmt=1&klt=101&secid={secid}"
        "&fields1=f1,f2,f3,f7&fields2=f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61,f62,f63"
    )
    try:
        payload = http_json(url, headers={"Referer": "https://data.eastmoney.com/"}, timeout=8)
        lines = ((payload.get("data") or {}).get("klines")) or []
        if lines:
            parts = str(lines[-1]).split(",")
            if len(parts) >= 2:
                return float(parts[1])
    except Exception:  # noqa: BLE001
        pass
    try:
        payload = http_json(
            "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
            f"MoneyFlow.ssi_ssfx_flzjtj?daima={quote_symbol(code)}",
            headers={"Referer": "https://finance.sina.com.cn/"},
            timeout=8,
        )
        if isinstance(payload, dict) and payload.get("netamount") not in (None, ""):
            return float(payload["netamount"])
    except Exception:  # noqa: BLE001
        pass
    return 0


def load_profile_cache() -> dict:
    if not PROFILE_CACHE_FILE.exists():
        return {}
    try:
        data = json.loads(PROFILE_CACHE_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


_profile_lock = threading.Lock()


def save_profile_cache(cache: dict) -> None:
    try:
        temporary = PROFILE_CACHE_FILE.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(cache, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        temporary.replace(PROFILE_CACHE_FILE)
    except OSError:
        pass


def fetch_profile(code: str) -> tuple[str, list[str], list[str]]:
    url = (
        "https://emweb.securities.eastmoney.com/PC_HSF10/CoreConception/PageAjax?"
        f"code={f10_code(code)}"
    )
    cache = load_profile_cache()
    try:
        payload = http_json(url, headers={"Referer": "https://emweb.securities.eastmoney.com/"}, timeout=8)
    except Exception:  # noqa: BLE001
        payload = {}
    boards = [
        str(row.get("BOARD_NAME") or "").strip()
        for row in (payload.get("ssbk") or [])
        if str(row.get("BOARD_NAME") or "").strip()
    ]
    business = []
    business_text = []
    for row in payload.get("hxtc") or []:
        keyword = str(row.get("KEYWORD") or row.get("KEY_CLASSIF") or "").strip()
        content = str(row.get("MAINPOINT_CONTENT") or "").strip()
        if keyword or content:
            business_text.append(f"{keyword} {content}")
        if any(token in keyword for token in ("领域", "行业", "业务", "产品", "服务")):
            if keyword and keyword not in business:
                business.append(keyword)
    industry = ""
    if len(boards) >= 2:
        industry = boards[1]
    elif boards:
        industry = boards[0]
    if boards or business:
        with _profile_lock:
            cache = load_profile_cache()
            cache[code] = {
                "industry": industry,
                "concepts": boards,
                "business": business,
                "business_text": "\n".join(business_text),
            }
            save_profile_cache(cache)
        return industry, boards, business
    cached = cache.get(code) or {}
    return (
        str(cached.get("industry") or ""),
        list(cached.get("concepts") or []),
        list(cached.get("business") or []),
    )


def fetch_eastmoney_quote(code: str) -> dict | None:
    secid = f"{market_prefix(code)}.{code}"
    url = (
        "https://push2.eastmoney.com/api/qt/stock/get?fltt=2"
        f"&secid={secid}&fields=f57,f58,f43,f170,f184,f127,f129"
    )
    payload = http_json(url, headers={"Referer": "https://quote.eastmoney.com/"}, timeout=8)
    data = payload.get("data") or {}
    if not data.get("f58"):
        return None
    concepts = [
        item.strip()
        for item in str(data.get("f129") or "").split(",")
        if item.strip() and item.strip() != "-"
    ]
    return {
        "code": str(data.get("f57") or code),
        "name": str(data.get("f58") or "").strip(),
        "price": data.get("f43"),
        "change_pct": data.get("f170"),
        "main_inflow_pct": data.get("f184"),
        "industry": str(data.get("f127") or "").replace("Ⅱ", "").strip(),
        "concepts": concepts,
    }


def fetch_tencent_quote(code: str) -> dict | None:
    url = f"https://qt.gtimg.cn/q={quote_symbol(code)}"
    raw = http_get(url, headers={"Referer": "https://gu.qq.com/"}, timeout=8)
    text = raw.decode("gbk", "replace")
    if '="' not in text:
        return None
    body = text.split('="', 1)[1].rsplit('"', 1)[0]
    parts = body.split("~")
    if len(parts) < 33 or not parts[1]:
        return None

    def number(index: int):
        try:
            return float(parts[index])
        except (ValueError, IndexError):
            return None

    industry, concepts, business = fetch_profile(code)
    return {
        "code": parts[2] or code,
        "name": parts[1].strip(),
        "price": number(3),
        "change_pct": number(32),
        "main_inflow_pct": None,
        "industry": industry,
        "concepts": concepts,
        "business": business,
    }


def fetch_one_stock(code: str) -> dict | None:
    stock = None
    try:
        stock = fetch_eastmoney_quote(code)
    except Exception:  # noqa: BLE001
        stock = None
    if not stock:
        stock = fetch_tencent_quote(code)
    if not stock:
        return None
    industry, concepts, business = fetch_profile(code)
    if industry and not stock.get("industry"):
        stock["industry"] = industry
    if concepts:
        merged_concepts = list(stock.get("concepts") or [])
        for concept in concepts:
            if concept not in merged_concepts:
                merged_concepts.append(concept)
        stock["concepts"] = merged_concepts
    stock["business"] = business
    stock["business_text"] = str((load_profile_cache().get(code) or {}).get("business_text") or "")
    inflow = fetch_main_inflow(code)
    stock["main_inflow"] = inflow
    stock["main_inflow_yi"] = yi(inflow)
    return stock


def fetch_stocks_by_codes(codes: list[str]) -> list[dict]:
    if not codes:
        return []
    stocks = []
    failures = []
    with ThreadPoolExecutor(max_workers=min(6, len(codes))) as pool:
        futures = {pool.submit(fetch_one_stock, code): code for code in codes}
        found = {}
        for future in as_completed(futures):
            code = futures[future]
            try:
                stock = future.result()
            except Exception as exc:  # noqa: BLE001
                failures.append(f"{code}: {exc}")
                continue
            if stock:
                found[code] = stock
            else:
                failures.append(f"{code}: 未返回行情")
    for idx, code in enumerate(codes, start=1):
        stock = found.get(code)
        if not stock:
            continue
        stock["rank"] = idx
        stocks.append(stock)
    if not stocks and failures:
        raise RuntimeError("；".join(failures))
    return stocks


def stock_aliases(stock: dict) -> list[str]:
    name = stock["name"]
    aliases = {name, stock["code"]}
    stripped = (
        name.replace("-U", "")
        .replace("-W", "")
        .replace("-UW", "")
        .replace("*ST", "")
        .replace("ST", "")
        .strip()
    )
    if stripped:
        aliases.add(stripped)
    if name.endswith("股份") and len(name) > 4:
        aliases.add(name[:-2])
    return [item for item in aliases if item]


def kept_faces(stock: dict, corpus: str = "") -> list[str]:
    faces = []
    industry = stock.get("industry") or ""
    if industry and industry not in GENERIC_INDUSTRY and len(industry) >= 3:
        faces.append(industry)
    for tag in stock.get("concepts") or []:
        stem = tag.replace("概念", "").replace("（", "(").replace("）", ")").strip()
        stem = stem.split("(")[0].strip()
        if not stem or tag in NOISE_TAGS or stem in NOISE_TAGS:
            continue
        if stem in BROAD_WORDS or tag in BROAD_WORDS:
            continue
        if stem in NO_STANDALONE_FACES or tag in NO_STANDALONE_FACES:
            continue
        if stem in NON_SECTOR_TAGS or tag in NON_SECTOR_TAGS:
            continue
        if stem.endswith("板块") or "预增" in stem or "预减" in stem:
            continue
        if len(stem) < 3 and stem not in {"PCB", "MLCC", "EDA"}:
            continue
        gates = INDUSTRY_GATES.get(stem)
        if gates and not any(token in industry for token in gates):
            continue
        if stem not in faces:
            faces.append(stem)
    return faces


def fetch_cls_today(max_pages: int = 28) -> list[dict]:
    headers = {"Referer": "https://www.cls.cn/"}
    last_time = ""
    items = []
    today = today_str()
    for _ in range(max_pages):
        params = {
            "appName": "CailianpressWeb",
            "os": "web",
            "sv": "7.7.5",
            "last_time": last_time,
            "refresh_type": "1",
            "rn": "20",
        }
        qs = "&".join(f"{k}={params[k]}" for k in sorted(params))
        sign = hashlib.md5(hashlib.sha1(qs.encode()).hexdigest().encode()).hexdigest()
        payload = http_json(
            f"https://www.cls.cn/v1/roll/get_roll_list?{qs}&sign={sign}",
            headers=headers,
        )
        rows = ((payload.get("data") or {}).get("roll_data")) or []
        if not rows:
            break
        reached_old = False
        for row in rows:
            ctime = int(row.get("ctime") or 0)
            dt = datetime.fromtimestamp(ctime, TZ)
            if dt.strftime("%Y-%m-%d") != today:
                reached_old = True
                continue
            title = clean_html(row.get("title") or row.get("brief") or "")
            content = clean_html(row.get("content") or title)
            if not title:
                title = content[:36]
            stocks = []
            for item in row.get("stock_list") or []:
                sid = str(item.get("StockID") or "")
                code = re.sub(r"^(sh|sz|bj)", "", sid, flags=re.I)
                stocks.append({"code": code, "name": item.get("name") or ""})
            subjects = [
                str(sub.get("subject_name") or "").strip()
                for sub in (row.get("subjects") or [])
                if sub.get("subject_name")
            ]
            items.append(
                {
                    "source": "财联社电报",
                    "source_id": f"cls-{row.get('id')}",
                    "time": dt.strftime("%Y-%m-%d %H:%M:%S"),
                    "title": title,
                    "summary": content,
                    "url": row.get("shareurl")
                    or f"https://www.cls.cn/detail/{row.get('id')}",
                    "named_stocks": stocks,
                    "subjects": subjects,
                    "kind": "快讯",
                }
            )
        last_time = str(rows[-1].get("ctime") or "")
        if reached_old or not last_time:
            break
    return items


def fetch_eastmoney_today(max_pages: int = 16) -> list[dict]:
    headers = {"Referer": "https://kuaixun.eastmoney.com/"}
    sort_end = ""
    items = []
    today = today_str()
    trace = str(uuid.uuid4())
    for _ in range(max_pages):
        url = (
            "https://np-weblist.eastmoney.com/comm/web/getFastNewsList?"
            f"client=web&biz=web_724&fastColumn=102&sortEnd={sort_end}"
            f"&pageSize=50&req_trace={trace}"
        )
        payload = http_json(url, headers=headers)
        data = payload.get("data") or {}
        rows = data.get("fastNewsList") or []
        if not rows:
            break
        reached_old = False
        for row in rows:
            show_time = str(row.get("showTime") or "")
            if not show_time.startswith(today):
                reached_old = True
                continue
            title = clean_html(row.get("title") or "")
            summary = clean_html(row.get("summary") or title)
            code = str(row.get("code") or "")
            items.append(
                {
                    "source": "东方财富7×24",
                    "source_id": f"em-{code or normalize_title(title)[:24]}",
                    "time": show_time,
                    "title": title or summary[:36],
                    "summary": summary,
                    "url": f"https://kuaixun.eastmoney.com/news/{code}.html"
                    if code
                    else "https://kuaixun.eastmoney.com/",
                    "named_stocks": [],
                    "subjects": [],
                    "kind": "快讯",
                }
            )
        sort_end = str(data.get("sortEnd") or "")
        if reached_old or not sort_end:
            break
    return items


def fetch_sina_today(max_pages: int = 12) -> list[dict]:
    headers = {"Referer": "https://finance.sina.com.cn/7x24/"}
    items = []
    today = today_str()
    for page in range(1, max_pages + 1):
        url = (
            "https://zhibo.sina.com.cn/api/zhibo/feed?"
            f"page={page}&page_size=20&zhibo_id=152&tag_id=0&type=0"
        )
        payload = http_json(url, headers=headers)
        rows = (
            (((payload.get("result") or {}).get("data") or {}).get("feed") or {}).get(
                "list"
            )
        ) or []
        if not rows:
            break
        reached_old = False
        for row in rows:
            create_time = str(row.get("create_time") or "")
            if not create_time.startswith(today):
                reached_old = True
                continue
            text = clean_html(row.get("rich_text") or "")
            title = text
            match = re.match(r"【(.+?)】", text)
            if match:
                title = match.group(1)
            items.append(
                {
                    "source": "新浪7×24",
                    "source_id": f"sina-{row.get('id')}",
                    "time": create_time,
                    "title": title[:80],
                    "summary": text,
                    "url": row.get("docurl") or "https://finance.sina.com.cn/7x24/",
                    "named_stocks": [],
                    "subjects": [],
                    "kind": "快讯",
                }
            )
        if reached_old:
            break
    return items


def fetch_stock_announcements(stock: dict) -> list[dict]:
    code = stock["code"]
    url = (
        "https://np-anotice-stock.eastmoney.com/api/security/ann?"
        f"sr=-1&page_size=20&page_index=1&ann_type=A&client_source=web&stock_list={code}"
    )
    payload = http_json(url, headers={"Referer": "https://data.eastmoney.com/"})
    rows = ((payload.get("data") or {}).get("list")) or []
    today = today_str()
    items = []
    for row in rows:
        notice_date = str(row.get("notice_date") or "")[:10]
        display_time = str(row.get("display_time") or notice_date)
        if notice_date != today and not display_time.startswith(today):
            continue
        title = clean_html(row.get("title_ch") or row.get("title") or "")
        art_code = row.get("art_code") or ""
        items.append(
            {
                "source": "交易所公告",
                "source_id": f"ann-{art_code or code + title}",
                "time": display_time[:19].replace("T", " "),
                "title": f"{stock['name']}：{title}" if stock["name"] not in title else title,
                "summary": title,
                "url": (
                    f"https://data.eastmoney.com/notices/detail/{code}/{art_code}.html"
                    if art_code
                    else f"https://data.eastmoney.com/notices/stock/{code}.html"
                ),
                "named_stocks": [{"code": code, "name": stock["name"]}],
                "subjects": [],
                "kind": "公告",
            }
        )
    return items


def collect_news(stocks: list[dict]) -> tuple[list[dict], list[str], dict]:
    errors = []
    stats = {"财联社电报": 0, "东方财富7×24": 0, "新浪7×24": 0, "交易所公告": 0}
    collected: list[dict] = []

    jobs = {
        "财联社电报": fetch_cls_today,
        "东方财富7×24": fetch_eastmoney_today,
        "新浪7×24": fetch_sina_today,
    }
    with ThreadPoolExecutor(max_workers=6) as pool:
        future_map = {pool.submit(fn): name for name, fn in jobs.items()}
        for stock in stocks:
            future_map[pool.submit(fetch_stock_announcements, stock)] = f"公告:{stock['code']}"
        for future in as_completed(future_map):
            name = future_map[future]
            try:
                rows = future.result()
            except (HTTPError, URLError, TimeoutError, json.JSONDecodeError, KeyError) as exc:
                errors.append(f"{name} 获取失败：{exc}")
                continue
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{name} 获取失败：{exc}")
                continue
            if name.startswith("公告:"):
                stats["交易所公告"] += len(rows)
            else:
                stats[name] = len(rows)
            collected.extend(rows)
    return collected, errors, stats


def text_blob(item: dict) -> str:
    parts = [item.get("title") or "", item.get("summary") or ""]
    parts.extend(item.get("subjects") or [])
    for stock in item.get("named_stocks") or []:
        parts.append(stock.get("name") or "")
        parts.append(stock.get("code") or "")
    return " ".join(parts)


def named_hit(item: dict, stock: dict, blob: str) -> str | None:
    for named in item.get("named_stocks") or []:
        if named.get("code") == stock["code"] or named.get("name") == stock["name"]:
            return named.get("name") or stock["name"]
    for alias in stock_aliases(stock):
        if alias and alias in blob:
            return alias
    return None


def is_wrap(item: dict) -> bool:
    title = item.get("title") or ""
    return any(marker in title for marker in WRAP_MARKERS)


def is_foreign_company_item(item: dict, stocks: list[dict]) -> bool:
    """别家上市公司的问答、回应，不能靠概念词映射到资金关注股。"""
    blob = text_blob(item)
    if any(named_hit(item, stock, blob) for stock in stocks):
        return False
    title = item.get("title") or ""
    if any(marker in title for marker in FOREIGN_REPLY_MARKERS):
        return True
    if "回应" in title and not any(marker in title for marker in OFFICIAL_REPLY_MARKERS):
        return True
    our_codes = {stock["code"] for stock in stocks}
    foreign_codes = re.findall(r"(\d{6})\.(?:SH|SZ|BJ)", blob, flags=re.I)
    return bool(foreign_codes) and all(code not in our_codes for code in foreign_codes)


def is_company_statement(item: dict, stock: dict) -> bool:
    if item.get("kind") == "公告":
        return True
    title = item.get("title") or ""
    blob = text_blob(item)
    for alias in stock_aliases(stock):
        if title.startswith(alias) or f"{alias}：" in title or f"{alias}:" in title:
            return True
        if f"{alias}公告" in blob or f"{alias}称" in blob:
            return True
    return False


def title_blob(item: dict) -> str:
    return item.get("title") or ""


def match_blob(item: dict) -> str:
    parts = [title_blob(item)]
    if not is_wrap(item):
        parts.append(item.get("summary") or "")
    return " ".join(parts)


def normalize_sector_name(name: str) -> str:
    name = (name or "").replace("概念", "").replace("（", "(").replace("）", ")").strip()
    return name.split("(")[0].strip()


def sector_of(name: str) -> str | None:
    stem = normalize_sector_name(name)
    if not stem or stem in NON_SECTOR_TAGS or stem in NOISE_TAGS:
        return None
    for sector, terms in SECTOR_GROUPS.items():
        if stem == sector or stem in terms:
            return sector
    return None


def stock_sectors(stock: dict) -> dict[str, str]:
    """股票所属板块：行业、板块标签，以及公司资料中的业务领域。"""
    sectors: dict[str, str] = {}
    sources = []
    if stock.get("industry"):
        sources.append((stock["industry"], "所属行业"))
    for heading in stock.get("business") or []:
        sources.append((heading, "公司业务"))
    business_text = " ".join(stock.get("business") or []) + " " + str(stock.get("business_text") or "")
    for tag in stock.get("concepts") or []:
        stem = normalize_sector_name(tag)
        if not stem or stem in NON_SECTOR_TAGS or stem in NOISE_TAGS or tag in NOISE_TAGS:
            continue
        if stem.endswith("板块") or "预增" in stem or "预减" in stem:
            continue
        sources.append((tag, "所属板块"))
    for name, origin in sources:
        sector = sector_of(name)
        if sector is None:
            text = normalize_sector_name(name)
            for candidate, terms in SECTOR_GROUPS.items():
                if any(term in text for term in terms if len(term) >= 2):
                    sector = candidate
                    break
        if sector and sector not in sectors:
            sectors[sector] = f"{origin}“{normalize_sector_name(name)}”"
    return sectors


def is_digest(item: dict) -> bool:
    title = item.get("title") or ""
    return "新闻精选" in title or "要闻汇总" in title or "早报" in title or "晚报" in title


def is_other_company_affair(item: dict, stocks: list[dict]) -> bool:
    title = item.get("title") or ""
    blob = text_blob(item)
    summary = item.get("summary") or ""
    if any(named_hit(item, stock, blob) for stock in stocks):
        return False
    if any(marker in title for marker in COMPANY_AFFAIR_MARKERS):
        return True
    if "互动平台" in summary or "互动易" in summary:
        return True
    sector_policy = any(
        word in title or word in summary
        for word in ("法案", "出口管制", "制裁", "禁令", "关税", "实体清单")
    )
    if sector_policy and "互动" not in summary:
        return is_foreign_company_item(item, stocks)
    prefix = re.split(r"[：:]", title, maxsplit=1)[0].strip()
    official = ("商务部", "外交部", "国家发改委", "国务院", "证监会", "工信部", "市场监管总局", "上交所", "深交所")
    if (
        "：" in title or ":" in title
    ) and 2 <= len(prefix) <= 8 and not any(name in prefix for name in official):
        if any(word in title for word in ("公司", "股份", "科技", "表示")) or "互动" in summary:
            return True
    return is_foreign_company_item(item, stocks)


def is_sector_wide_event(item: dict) -> bool:
    title = item.get("title") or ""
    summary = item.get("summary") or ""
    text = title + " " + summary
    if any(word in text for word in MAJOR_SECTOR_EVENTS):
        return True
    if any(word in title for word in ("板块", "行业", "产业", "概念")):
        return True
    return False


def is_conflict_report(item: dict) -> bool:
    title = item.get("title") or ""
    subjects = " ".join(item.get("subjects") or [])
    if any(marker in title for marker in CONFLICT_MARKERS):
        return True
    return any(marker in subjects for marker in ("中东冲突", "俄乌冲突"))


def news_sectors(item: dict) -> dict[str, str]:
    """新闻影响的板块。优先使用新闻源给出的题材，其次看标题，重大事件再看正文。"""
    if is_digest(item):
        return {}
    found: dict[str, str] = {}
    subjects = [subject for subject in (item.get("subjects") or []) if subject]
    subject_sectors = []
    for subject in subjects:
        sector = sector_of(subject)
        if sector and sector not in subject_sectors:
            subject_sectors.append(sector)
    listed_industries = sum(
        word in (item.get("summary") or "")
        for word in ("人工智能", "集成电路", "具身智能", "量子科技", "商业航天", "低空", "核聚变", "生物制造", "脑机接口", "新能源")
    )
    # 题材标签过多，或正文并列多个产业时，说明这条新闻同时覆盖很多行业。
    if len(subject_sectors) <= 2 and listed_industries < 3:
        for subject in subjects:
            sector = sector_of(subject)
            if sector and sector not in found:
                found[sector] = f"新闻题材“{subject}”"
    title = item.get("title") or ""
    summary = item.get("summary") or ""
    major = any(word in title or word in summary for word in MAJOR_SECTOR_EVENTS)
    for sector, terms in SECTOR_GROUPS.items():
        if sector in found:
            continue
        title_hit = next((term for term in terms if term in title), None)
        if title_hit:
            found[sector] = f"标题涉及“{title_hit}”"
            continue
        restriction = any(
            word in title
            for word in ("出口管制", "法案", "制裁", "禁令", "关税", "实体清单", "管制")
        )
        if restriction and not is_wrap(item):
            body_hit = next((term for term in terms if len(term) >= 2 and term in summary), None)
            if body_hit:
                found[sector] = f"正文涉及“{body_hit}”"
    body_sectors = []
    for sector, terms in SECTOR_GROUPS.items():
        if any(len(term) >= 2 and term in summary for term in terms):
            body_sectors.append(sector)
    title_sectors = {
        sector
        for sector, terms in SECTOR_GROUPS.items()
        if any(term in title for term in terms)
    }
    if len(body_sectors) >= 3:
        found = {
            sector: reason
            for sector, reason in found.items()
            if sector in title_sectors or (sector in subject_sectors and len(subject_sectors) <= 2)
        }
    return found


def is_major_sector_event(item: dict) -> bool:
    text = (item.get("title") or "") + " " + (item.get("summary") or "")
    return any(word in text for word in MAJOR_SECTOR_EVENTS)


def face_hits(stock: dict, item: dict) -> list[str]:
    hits = []
    title = title_blob(item)
    blob = match_blob(item)
    for face in stock.get("faces") or []:
        haystack = (
            title
            if face in TITLE_ONLY_FACES or face in GENERIC_FACES or is_wrap(item)
            else blob
        )
        aliases = FACE_ALIASES.get(face, (face,))
        if any(alias in haystack for alias in aliases):
            hits.append(face)
    return hits


def grade_operating(item: dict, blob: str) -> str:
    if item.get("kind") == "公告" or any(word in blob for word in MAJOR_OPERATING):
        return "S"
    return "A"


def grade_sentiment(item: dict, faces: list[str], wrap: bool) -> str:
    if wrap:
        return "C"
    title = item.get("title") or ""
    if any(word in title for word in MAJOR_SENTIMENT):
        return "A"
    if len(faces) >= 2:
        return "B"
    return "B"


def associate_item(item: dict, stocks: list[dict]) -> list[dict]:
    blob = text_blob(item)
    wrap = is_wrap(item)
    foreign_company = is_foreign_company_item(item, stocks)
    blocked_sentiment = (
        is_other_company_affair(item, stocks)
        or is_conflict_report(item)
        or is_digest(item)
    )
    item_sectors = {} if blocked_sentiment or not is_sector_wide_event(item) else news_sectors(item)
    links = []
    for stock in stocks:
        reasons = []
        faces = []
        channels = []
        grades = []
        hit_name = named_hit(item, stock, blob)
        if hit_name and is_company_statement(item, stock):
            channels.append("经营")
            faces.append("公司本体")
            grades.append(grade_operating(item, blob))
            reasons.append(f"新闻点名{hit_name}，属于公司经营信息")
        elif hit_name:
            channels.append("情绪")
            faces.append("当日盘面")
            grades.append("C")
            reasons.append(f"当日盘面资讯点名{hit_name}，属于交易回顾，不是公司经营公告")
        matched_faces = (
            []
            if (foreign_company or blocked_sentiment) and not hit_name
            else face_hits(stock, item)
        )
        matched_faces = [
            face
            for face in matched_faces
            if face not in NON_SECTOR_TAGS and sector_of(face) is None
        ]
        if matched_faces and not is_digest(item):
            channels.append("情绪")
            faces.extend(matched_faces)
            grades.append(grade_sentiment(item, matched_faces, wrap))
            reasons.append(
                "打中该股情绪关注面："
                + "、".join(matched_faces)
                + "。这是题材或行业传导，不代表公司参与该事件"
            )
        owned = stock_sectors(stock)
        sector_hits = [sector for sector in item_sectors if sector in owned]
        if sector_hits and not (hit_name and not is_company_statement(item, stock) and wrap):
            channels.append("情绪")
            faces.extend(sector_hits)
            if wrap:
                grades.append("C")
            elif is_major_sector_event(item):
                grades.append("A")
            else:
                grades.append("B")
            details = []
            for sector in sector_hits:
                details.append(
                    f"新闻属于{sector}板块（{item_sectors[sector]}），"
                    f"{stock['name']}的{owned[sector]}属于该板块"
                )
            reasons.append(
                "；".join(details)
                + "。这是板块层面的传导，不代表公司参与该事件"
            )
        if not channels:
            continue
        grade = grades[0]
        for extra in grades[1:]:
            grade = better_grade(grade, extra)
        unique_channels = list(dict.fromkeys(channels))
        channel = "两者" if "经营" in unique_channels and "情绪" in unique_channels else unique_channels[0]
        links.append(
            {
                "code": stock["code"],
                "name": stock["name"],
                "rank": stock["rank"],
                "channel": channel,
                "faces": list(dict.fromkeys(faces)),
                "grade": grade,
                "reason": "；".join(reasons),
            }
        )
    return links


def similar_enough(a: dict, b: dict) -> bool:
    ta = normalize_title(a.get("title") or "")
    tb = normalize_title(b.get("title") or "")
    if not ta or not tb:
        return False
    if ta == tb:
        return True
    short, long_ = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    return len(short) >= 12 and short in long_


def merge_news(items: list[dict]) -> list[dict]:
    merged: list[dict] = []
    for item in sorted(items, key=lambda row: row.get("time") or "", reverse=True):
        found = None
        for existing in merged:
            if similar_enough(existing, item):
                found = existing
                break
        if not found:
            merged.append(
                {
                    **item,
                    "sources": [item["source"]],
                    "source_ids": [item["source_id"]],
                }
            )
            continue
        if item["source"] not in found["sources"]:
            found["sources"].append(item["source"])
        found["source_ids"].append(item["source_id"])
        if len(item.get("summary") or "") > len(found.get("summary") or ""):
            found["summary"] = item["summary"]
        if item.get("kind") == "公告":
            found["kind"] = "公告"
            found["url"] = item.get("url") or found.get("url")
        named = {(s.get("code"), s.get("name")) for s in found.get("named_stocks") or []}
        for stock in item.get("named_stocks") or []:
            key = (stock.get("code"), stock.get("name"))
            if key not in named:
                found.setdefault("named_stocks", []).append(stock)
                named.add(key)
        for subject in item.get("subjects") or []:
            if subject not in found.setdefault("subjects", []):
                found["subjects"].append(subject)
        if (item.get("time") or "") > (found.get("time") or ""):
            found["time"] = item["time"]
    return merged


def rebuild_link_reason(link: dict) -> dict:
    faces = link.get("faces") or []
    reasons = []
    theme_faces = [face for face in faces if face not in {"公司本体", "当日盘面"}]
    if "公司本体" in faces:
        reasons.append(f"新闻点名{link['name']}，属于公司经营信息")
    if "当日盘面" in faces:
        reasons.append(f"当日盘面资讯点名{link['name']}，属于交易回顾，不是公司经营公告")
    if theme_faces and "板块" not in (link.get("reason") or ""):
        reasons.append(
            "打中该股情绪关注面："
            + "、".join(theme_faces)
            + "。这是题材或行业传导，不代表公司参与该事件"
        )
    if not (theme_faces and "板块" in (link.get("reason") or "")):
        link["reason"] = "；".join(reasons)
    has_operating = "公司本体" in faces
    has_sentiment = any(face != "公司本体" for face in faces)
    if has_operating and has_sentiment:
        link["channel"] = "两者"
    elif has_operating:
        link["channel"] = "经营"
    else:
        link["channel"] = "情绪"
    return link


def drop_crowded_sentiment(items: list[dict], stock_count: int) -> None:
    """同一条新闻里，一个情绪面若打中过多资金股，视为宽口径，不作为关联依据。"""
    limit = max(8, stock_count // 2)
    kept_items = []
    for item in items:
        face_stocks: dict[str, set[str]] = {}
        for link in item.get("links") or []:
            for face in link.get("faces") or []:
                if face in {"公司本体", "当日盘面"}:
                    continue
                face_stocks.setdefault(face, set()).add(link["code"])
        crowded = {face for face, codes in face_stocks.items() if len(codes) >= limit}
        new_links = []
        for link in item.get("links") or []:
            faces = [
                face
                for face in (link.get("faces") or [])
                if face in {"公司本体", "当日盘面"} or face not in crowded
            ]
            if not faces:
                continue
            link = dict(link)
            link["faces"] = faces
            new_links.append(rebuild_link_reason(link))
        if not new_links:
            continue
        item["links"] = sorted(new_links, key=lambda row: (grade_rank(row["grade"]), row["rank"]))
        item_grade = item["links"][0]["grade"]
        for link in item["links"][1:]:
            item_grade = better_grade(item_grade, link["grade"])
        item["grade"] = item_grade
        kept_items.append(item)
    items[:] = kept_items


def build_payload() -> dict:
    started = time.time()
    errors: list[str] = []
    watch_codes = load_watchlist()
    if not watch_codes:
        return {
            "ok": True,
            "date": today_str(),
            "updated_at": now_cn().strftime("%Y-%m-%d %H:%M:%S"),
            "mode": "watchlist",
            "stocks": [],
            "items": [],
            "stats": {
                "capital_stocks": 0,
                "raw_news": 0,
                "merged_news": 0,
                "related_news": 0,
                "grades": {"S": 0, "A": 0, "B": 0, "C": 0},
                "sources": {},
            },
            "errors": [],
            "disclaimer": "仅供资讯整理参考，不构成投资建议。情绪关联只说明题材传导，不代表公司参与相关事件。",
        }
    try:
        stocks = fetch_stocks_by_codes(watch_codes)
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": False,
            "date": today_str(),
            "updated_at": now_cn().strftime("%Y-%m-%d %H:%M:%S"),
            "error": f"自选股行情获取失败：{exc}",
            "stocks": [],
            "items": [],
            "stats": {},
            "errors": [str(exc)],
        }

    news, news_errors, source_stats = collect_news(stocks)
    errors.extend(news_errors)
    merged = merge_news(news)
    corpus = " ".join(
        " ".join(
            [
                item.get("title") or "",
                item.get("summary") or "",
                " ".join(item.get("subjects") or []),
            ]
        )
        for item in merged
    )
    for stock in stocks:
        faces = kept_faces(stock, corpus)
        for sector in stock_sectors(stock):
            if sector not in faces:
                faces.append(sector)
        stock["faces"] = faces
        stock["sectors"] = list(stock_sectors(stock))
    associated = []
    for item in merged:
        links = associate_item(item, stocks)
        visible = [link for link in links if grade_rank(link["grade"]) <= grade_rank("C")]
        if not visible:
            continue
        item_grade = visible[0]["grade"]
        for link in visible[1:]:
            item_grade = better_grade(item_grade, link["grade"])
        associated.append(
            {
                "id": item.get("source_id"),
                "time": item.get("time"),
                "title": item.get("title"),
                "summary": item.get("summary"),
                "url": item.get("url"),
                "kind": item.get("kind"),
                "sources": item.get("sources") or [item.get("source")],
                "subjects": item.get("subjects") or [],
                "grade": item_grade,
                "links": sorted(visible, key=lambda row: (grade_rank(row["grade"]), row["rank"])),
            }
        )
    drop_crowded_sentiment(associated, len(stocks))
    associated.sort(key=lambda row: row.get("time") or "", reverse=True)
    associated.sort(key=lambda row: grade_rank(row["grade"]))

    stock_hits = {stock["code"]: 0 for stock in stocks}
    grade_counts = {"S": 0, "A": 0, "B": 0, "C": 0}
    for item in associated:
        grade_counts[item["grade"]] = grade_counts.get(item["grade"], 0) + 1
        for link in item["links"]:
            stock_hits[link["code"]] = stock_hits.get(link["code"], 0) + 1
    for stock in stocks:
        stock["news_count"] = stock_hits.get(stock["code"], 0)

    return {
        "ok": True,
        "date": today_str(),
        "updated_at": now_cn().strftime("%Y-%m-%d %H:%M:%S"),
        "elapsed_ms": int((time.time() - started) * 1000),
        "mode": "watchlist",
        "stocks": stocks,
        "items": associated,
        "stats": {
            "capital_stocks": len(stocks),
            "raw_news": len(news),
            "merged_news": len(merged),
            "related_news": len(associated),
            "grades": grade_counts,
            "sources": source_stats,
        },
        "errors": errors,
        "disclaimer": "仅供资讯整理参考，不构成投资建议。情绪关联只说明题材传导，不代表公司参与相关事件。",
    }


def get_payload(force: bool = False) -> dict:
    with _cache_lock:
        fresh = _cache["payload"] is not None and (time.time() - _cache["ts"] < CACHE_TTL)
        if fresh and not force:
            return _cache["payload"]
    payload = build_payload()
    with _cache_lock:
        _cache["payload"] = payload
        _cache["ts"] = time.time()
    return payload


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(STATIC), **kwargs)

    def log_message(self, fmt: str, *args) -> None:
        print("[%s] %s" % (now_cn().strftime("%H:%M:%S"), fmt % args))

    def do_GET(self):  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path in {"/", "/index.html"}:
            self.path = "/index.html"
            return SimpleHTTPRequestHandler.do_GET(self)
        if parsed.path == "/api/today":
            force = "refresh=1" in (parsed.query or "")
            payload = get_payload(force=force)
            self.send_json(payload, 200 if payload.get("ok") else 502)
            return
        if parsed.path == "/api/watchlist":
            self.send_json({"ok": True, "codes": load_watchlist()})
            return
        if parsed.path == "/api/stocks/search":
            keyword = (parse_qs(parsed.query).get("q") or [""])[0]
            try:
                results = search_stocks(keyword)
                self.send_json({"ok": True, "results": results})
            except Exception as exc:  # noqa: BLE001
                self.send_json({"ok": False, "error": f"股票搜索失败：{exc}", "results": []}, 502)
            return
        return SimpleHTTPRequestHandler.do_GET(self)

    def do_POST(self):  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path != "/api/watchlist":
            self.send_json({"ok": False, "error": "接口不存在"}, 404)
            return
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        except json.JSONDecodeError:
            self.send_json({"ok": False, "error": "请求内容不是有效数据"}, 400)
            return
        codes = body.get("codes")
        if not isinstance(codes, list):
            self.send_json({"ok": False, "error": "请提交股票代码列表"}, 400)
            return
        cleaned = []
        for code in codes:
            code = str(code).strip()
            if re.fullmatch(r"\d{6}", code) and code not in cleaned:
                cleaned.append(code)
        if len(cleaned) > 30:
            self.send_json({"ok": False, "error": "自选股最多保留 30 只"}, 400)
            return
        save_watchlist(cleaned)
        with _cache_lock:
            _cache["payload"] = None
            _cache["ts"] = 0.0
        self.send_json({"ok": True, "codes": cleaned})

    def send_json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main() -> None:
    STATIC.mkdir(exist_ok=True)
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"今日资金资讯台 http://{HOST}:{PORT}")
    server.serve_forever()


if __name__ == "__main__":
    main()
