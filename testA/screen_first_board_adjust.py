#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Mac 可跑：通达信「首板断板后调整」条件选股（Python 版）。

对齐源码最终选股行：

    XG: REF(FIRST_ZT,2) AND BROKEN AND ADJUST AND NOT ST

时间线（以选股当日 D 计）：
  - D-2：20 日首板（FIRST_ZT）
  - D-1：放量且不涨停（BROKEN：V[D-1] > V[D-2]*1.1）
  - D  ：两连阴（ADJUST：C[D] < C[D-1] < C[D-2]）

注意：源码定义了 LOW_POS，但未写入 XG；默认不启用。
若要加上，使用 ``--require-low-pos``（阈值 ``--range-max``，原式 1.15）。

用法：

    ../Big-A-chovy/.venv/bin/python screen_first_board_adjust.py
    ../Big-A-chovy/.venv/bin/python screen_first_board_adjust.py --require-low-pos
"""

from __future__ import annotations

import argparse
import json
import math
import ssl
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parent
CACHE_DIR = ROOT / ".kline_cache"
BIG_A_SCRIPTS = ROOT.parent / "Big-A-chovy" / "daily-stock-analysis" / "scripts"
if BIG_A_SCRIPTS.exists():
    sys.path.insert(0, str(BIG_A_SCRIPTS))

try:
    import tencent_kline  # type: ignore
except ImportError:  # pragma: no cover - 允许脱离 Big-A-chovy 退化运行
    tencent_kline = None  # type: ignore

EM_CLIST_URLS = (
    "https://push2.eastmoney.com/webguest/api/qt/clist/get",
    "https://82.push2.eastmoney.com/webguest/api/qt/clist/get",
)
EM_UT = "bd1d9ddb04089700cf9c27f6f7426281"
TENCENT_KLINE_URLS = (
    "https://ifzq.gtimg.cn/appstock/app/fqkline/get",
    "https://proxy.finance.qq.com/ifzqgtimg/appstock/app/fqkline/get",
)


@dataclass
class Stock:
    code: str
    name: str
    board: str


@dataclass
class Bar:
    date: str
    open: float
    close: float
    high: float
    low: float
    volume: float


def _ssl_ctx() -> ssl.SSLContext:
    return ssl.create_default_context()


def _http_json(url: str, params: Optional[Dict[str, Any]] = None, timeout: float = 10.0) -> Dict[str, Any]:
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, context=_ssl_ctx(), timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def board_of(code: str) -> str:
    c = code.strip()
    if c.startswith(("60", "00")):
        return "main"
    if c.startswith(("300", "301")):
        return "chinext"
    if c.startswith(("688", "689")):
        return "star"
    return "unknown"


def zt_threshold(code: str) -> float:
    """涨停判定阈值：主板约 9.5%，创业/科创约 19.5%（对齐截图 1.095 写法）。"""
    b = board_of(code)
    if b in {"chinext", "star"}:
        return 1.195
    return 1.095


def is_st_name(name: str) -> bool:
    n = (name or "").upper()
    return "ST" in n  # 覆盖 ST / *ST / S*ST


def fetch_stock_universe(boards: Sequence[str]) -> List[Stock]:
    """东财 clist 拉取沪深 A 股代码+名称。"""
    wanted = set(boards)
    page_size = 100
    stocks: List[Stock] = []
    total: Optional[int] = None
    page = 1
    while True:
        params = {
            "pn": page,
            "pz": page_size,
            "po": 1,
            "np": 1,
            "ut": EM_UT,
            "fltt": 2,
            "invt": 2,
            "fid": "f12",
            "fs": "m:1+t:2,m:0+t:6,m:0+t:80,m:1+t:23",
            "fields": "f12,f14",
        }
        data = None
        last_err: Optional[Exception] = None
        for base in EM_CLIST_URLS:
            try:
                data = _http_json(base, params)
                if data.get("data") is not None:
                    break
            except Exception as exc:  # noqa: BLE001
                last_err = exc
                data = None
        if data is None or data.get("data") is None:
            raise RuntimeError(f"拉取股票列表失败: {last_err}")
        block = data["data"]
        if total is None:
            total = int(block.get("total") or 0)
        for row in block.get("diff") or []:
            code = str(row.get("f12") or "").strip()
            name = str(row.get("f14") or "").strip()
            if not code or not name:
                continue
            b = board_of(code)
            if b not in wanted:
                continue
            if is_st_name(name):
                continue
            stocks.append(Stock(code=code, name=name, board=b))
        if page * page_size >= (total or 0) or not (block.get("diff") or []):
            break
        page += 1
        time.sleep(0.05)
    # 去重保序
    seen = set()
    out: List[Stock] = []
    for s in stocks:
        if s.code in seen:
            continue
        seen.add(s.code)
        out.append(s)
    return out


def _parse_kline_rows(rows: List[Any]) -> List[Bar]:
    bars: List[Bar] = []
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) < 6:
            continue
        try:
            bars.append(
                Bar(
                    date=str(row[0]),
                    open=float(row[1]),
                    close=float(row[2]),
                    high=float(row[3]),
                    low=float(row[4]),
                    volume=float(row[5]),
                )
            )
        except (TypeError, ValueError):
            continue
    return bars


def fetch_daily_bars(code: str, count: int = 40) -> List[Bar]:
    """拉前复权日 K；优先复用 Big-A-chovy 的 tencent_kline。"""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_path = CACHE_DIR / f"{code}_{count}.json"
    if cache_path.exists() and time.time() - cache_path.stat().st_mtime < 6 * 3600:
        try:
            raw = json.loads(cache_path.read_text(encoding="utf-8"))
            bars = _parse_kline_rows(raw)
            if len(bars) >= 25:
                return bars
        except Exception:  # noqa: BLE001
            pass

    rows: List[Any] = []
    if tencent_kline is not None:
        payload, _host = tencent_kline.fetch_kline_json(code, count, require_qfq=True)
        rows = tencent_kline.kline_rows(payload, code, require_qfq=True)
    else:
        symbol = ("sh" if code.startswith(("6", "9")) else "sz") + code
        param = f"{symbol},day,,,{count},qfq"
        last_err: Optional[Exception] = None
        for base in TENCENT_KLINE_URLS:
            try:
                payload = _http_json(base, {"param": param})
                node = ((payload or {}).get("data") or {}).get(symbol) or {}
                rows = list(node.get("qfqday") or [])
                if rows:
                    break
            except Exception as exc:  # noqa: BLE001
                last_err = exc
                rows = []
        if not rows and last_err:
            raise last_err

    bars = _parse_kline_rows(rows)
    if bars:
        cache_path.write_text(
            json.dumps([[b.date, b.open, b.close, b.high, b.low, b.volume] for b in bars], ensure_ascii=False),
            encoding="utf-8",
        )
    return bars


def _is_zt(bars: Sequence[Bar], i: int, thr: float) -> bool:
    if i <= 0:
        return False
    prev = bars[i - 1].close
    if prev <= 0:
        return False
    cur = bars[i]
    return (cur.close / prev) >= thr and math.isclose(cur.close, cur.high, rel_tol=0, abs_tol=1e-6)


def bars_as_of(bars: Sequence[Bar], as_of: Optional[str]) -> List[Bar]:
    """截断到 as_of（含当日）。as_of 支持 YYYY-MM-DD / YYYYMMDD。"""
    if not as_of:
        return list(bars)
    target = as_of.strip().replace("/", "-")
    if len(target) == 8 and target.isdigit():
        target = f"{target[:4]}-{target[4:6]}-{target[6:]}"
    return [b for b in bars if b.date <= target]


def evaluate(
    code: str,
    name: str,
    bars: Sequence[Bar],
    *,
    range_max: float = 1.15,
    require_low_pos: bool = False,
    as_of: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """对齐源码 XG: REF(FIRST_ZT,2) AND BROKEN AND ADJUST AND NOT ST。"""
    bars = bars_as_of(bars, as_of)
    if len(bars) < 25:
        return None
    # 若指定 as_of，要求最后一根正好是该日（避免休市日 silently 用前一日）
    if as_of:
        target = as_of.strip().replace("/", "-")
        if len(target) == 8 and target.isdigit():
            target = f"{target[:4]}-{target[4:6]}-{target[6:]}"
        if bars[-1].date != target:
            return None
    thr = zt_threshold(code)
    n = len(bars)
    i = n - 1  # 最新一根 = 选股日 D
    if i < 2:
        return None

    zt = [_is_zt(bars, j, thr) for j in range(n)]

    window = bars[i - 19 : i + 1]
    hhv = max(b.high for b in window)
    llv = min(b.low for b in window)
    if llv <= 0:
        return None
    range_20d = hhv / llv

    def first_zt_at(j: int) -> bool:
        # FIRST_ZT:=COUNT(ZT,20)=1 AND ZT
        if not zt[j]:
            return False
        start = max(0, j - 19)
        return sum(1 for k in range(start, j + 1) if zt[k]) == 1

    # REF(FIRST_ZT,2) —— 前日（D-2）是 20 日首板
    first_j = i - 2
    if not first_zt_at(first_j):
        return None

    # BROKEN:=REF(V,1)>REF(V,2)*1.1 AND NOT(REF(ZT,1))
    broken = bars[i - 1].volume > bars[i - 2].volume * 1.1 and (not zt[i - 1])
    if not broken:
        return None

    # ADJUST:=C<REF(C,1) AND REF(C,1)<REF(C,2)
    adjust = bars[i].close < bars[i - 1].close and bars[i - 1].close < bars[i - 2].close
    if not adjust:
        return None

    # LOW_POS 源码有定义但未进 XG；仅 --require-low-pos 时启用
    if require_low_pos and not (range_20d < range_max):
        return None

    return {
        "code": code,
        "name": name,
        "board": board_of(code),
        "date": bars[i].date,
        "close": round(bars[i].close, 3),
        "change_2d": round((bars[i].close / bars[i - 2].close - 1) * 100, 2),
        "range_20d": round(range_20d, 4),
        "vol_ratio_broken": round(bars[i - 1].volume / bars[i - 2].volume, 3)
        if bars[i - 2].volume
        else None,
        "first_zt_date": bars[first_j].date,
        "broken_date": bars[i - 1].date,
        "mode": "xg_source",
    }


def screen(
    stocks: Sequence[Stock],
    *,
    workers: int = 16,
    kline_count: int = 40,
    range_max: float = 1.15,
    require_low_pos: bool = False,
    as_of: Optional[str] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    hits: List[Dict[str, Any]] = []
    stats = {"ok": 0, "fail": 0, "thin": 0, "no_bar": 0}

    def _one(s: Stock) -> Tuple[str, Optional[Dict[str, Any]]]:
        try:
            bars = fetch_daily_bars(s.code, kline_count)
        except Exception:  # noqa: BLE001
            return "fail", None
        clipped = bars_as_of(bars, as_of)
        if as_of:
            target = as_of.strip().replace("/", "-")
            if len(target) == 8 and target.isdigit():
                target = f"{target[:4]}-{target[4:6]}-{target[6:]}"
            if not clipped or clipped[-1].date != target:
                return "no_bar", None
        if len(clipped) < 25:
            return "thin", None
        return "ok", evaluate(
            s.code,
            s.name,
            bars,
            range_max=range_max,
            require_low_pos=require_low_pos,
            as_of=as_of,
        )

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futs = {pool.submit(_one, s): s for s in stocks}
        done = 0
        total = len(futs)
        for fut in as_completed(futs):
            done += 1
            if done % 100 == 0 or done == total:
                print(f"  进度 {done}/{total} …", flush=True)
            status, row = fut.result()
            stats[status] = stats.get(status, 0) + 1
            if row:
                hits.append(row)

    hits.sort(key=lambda r: (r["date"], r["code"]))
    return hits, stats


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="首板断板后调整 · Mac Python 选股")
    parser.add_argument(
        "--boards",
        nargs="+",
        default=["main"],
        choices=["main", "chinext", "star"],
        help="交易板范围，默认仅沪深主板（对齐截图 9.5%% 涨停）",
    )
    parser.add_argument("--limit", type=int, default=0, help="只扫前 N 只（调试用，0=全量）")
    parser.add_argument("--workers", type=int, default=16, help="并发拉取日 K 线程数")
    parser.add_argument("--kline-count", type=int, default=40, help="每只股票拉取日 K 根数")
    parser.add_argument(
        "--save",
        type=Path,
        default=ROOT / "选股结果.json",
        help="结果 JSON 路径",
    )
    parser.add_argument(
        "--range-max",
        type=float,
        default=1.15,
        help="仅 --require-low-pos 时生效：20日 HHV/LLV 上限（原式 1.15）",
    )
    parser.add_argument(
        "--require-low-pos",
        action="store_true",
        help="额外要求 LOW_POS（源码定义了但未写入 XG）",
    )
    parser.add_argument(
        "--as-of",
        default="",
        help="按指定交易日回测，如 2026-12-12（上周五）",
    )
    args = parser.parse_args(argv)

    as_of = args.as_of.strip() or None
    print("1) 拉取股票列表 …", flush=True)
    universe = fetch_stock_universe(args.boards)
    if args.limit and args.limit > 0:
        universe = universe[: args.limit]
    print(
        f"   待扫描 {len(universe)} 只（boards={args.boards}, "
        f"as_of={as_of or '最新'}, "
        f"XG=REF(FIRST_ZT,2)&BROKEN&ADJUST, low_pos={args.require_low_pos}）",
        flush=True,
    )

    print("2) 拉日 K 并套用公式 …", flush=True)
    t0 = time.time()
    hits, stats = screen(
        universe,
        workers=args.workers,
        kline_count=args.kline_count,
        range_max=args.range_max,
        require_low_pos=args.require_low_pos,
        as_of=as_of,
    )
    elapsed = time.time() - t0

    print()
    print(f"完成：命中 {len(hits)} 只，用时 {elapsed:.1f}s")
    print(
        f"数据：ok={stats['ok']} fail={stats['fail']} "
        f"thin={stats['thin']} no_bar={stats.get('no_bar', 0)}"
    )
    print()
    if not hits:
        print("无符合条件的股票。")
    else:
        print(
            f"{'代码':<8}{'名称':<10}{'日期':<12}{'收盘':>8}"
            f"{'2日涨跌%':>10}{'断板量比':>10}{'首板':<12}{'断板'}"
        )
        print("-" * 86)
        for r in hits:
            print(
                f"{r['code']:<8}{r['name']:<10}{r['date']:<12}"
                f"{r['close']:>8.2f}{r['change_2d']:>10.2f}"
                f"{(r.get('vol_ratio_broken') or 0):>10.3f}"
                f"  {r['first_zt_date']:<12}{r['broken_date']}"
            )

    payload = {
        "formula_mode": "xg_source",
        "formula": "XG: REF(FIRST_ZT,2) AND BROKEN AND ADJUST AND NOT ST",
        "as_of": as_of,
        "require_low_pos": args.require_low_pos,
        "range_max": args.range_max,
        "boards": list(args.boards),
        "scanned": len(universe),
        "elapsed_seconds": round(elapsed, 2),
        "stats": stats,
        "hits": hits,
    }
    args.save.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n已写入 {args.save}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
