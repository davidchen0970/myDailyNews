#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
把暫存區的每日新聞 Markdown 解析成網站資料檔。

用法：
    python3 tools/build_data.py                 # 使用預設暫存區
    python3 tools/build_data.py <staging 目錄>  # 指定單一目錄
    python3 tools/build_data.py -o <輸出目錄>

預設只掃描 <專案根目錄>/staging。
另有擱檔目錄時用 --extra-staging 明確指定，可重覆給；同名檔案以先列出的為準。

輸出：
    data/news.json  以 http 服務開啟時使用
    data/news.js    以 file:// 直接開啟時使用（JSON 包成 JS 全域變數）

Markdown 慣例（解析器依賴此格式）：
    1. 檔名以日期開頭，例如 2026-12-16_國際重大新聞分洲彙整.md
    2. 各大洲章節為「## 三、亞洲（…）」這類二級標題
    3. 新聞列表為 6 欄表格：編號 | 新聞事件 | 地點 | 時間戳 | 來源 | 等級

補強檔的頂層 "day_en" 提供這一天報告層的英文內容：其中的 title_en /
summary_en / method_en 會併入這一天，作為封面的英文呈現（見 load_enrich）。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

# tz_resolve 與本檔同目錄：直接以腳本執行時 Python 已把 tools/ 放進 sys.path，
# 但被其他程式 import 時不一定，所以自己補一次。
_TOOLS_DIR = str(Path(__file__).resolve().parent)
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)
import tz_resolve                                      # noqa: E402

# ---------------------------------------------------------------- 洲別對照

# 二級標題關鍵字 → (代碼, 正式名稱, emoji)
CONTINENTS = {
    "亞洲": ("asia", "亞洲", "🌏"),
    "歐洲": ("europe", "歐洲", "🌍"),
    "北美洲": ("north-america", "北美洲", "🌎"),
    "南美洲": ("south-america", "南美洲", "🌎"),
    "非洲": ("africa", "非洲", "🌍"),
    "大洋洲": ("oceania", "大洋洲", "🌏"),
}

# 編號前綴 → 洲代碼，用作章節判讀失效時的備援
PREFIX_TO_CONTINENT = {
    "A": "asia", "E": "europe", "N": "north-america",
    "S": "south-america", "F": "africa", "O": "oceania",
}

CONTINENT_SCOPE = {  # 各洲涵蓋範圍，取自報告中的「分洲方式」說明
    "asia": "東亞、東南亞、南亞、西亞（中東）",
    "europe": "歐盟、英國、東歐與巴爾幹",
    "north-america": "美國、加拿大、墨西哥、中美洲與加勒比海",
    "south-america": "南美大陸",
    "africa": "撒哈拉以南與北非",
    "oceania": "澳洲、紐西蘭與太平洋島國",
}

# 洲名的英文。放在這一層而不是補強檔：洲別是本站固定的 6 個入口，
# 不會因為某一天的報導而增減，英文也沒有逐日判讀的問題。
# 少了它，英文模式下的封面入口與側欄會一直顯示中文洲名。
CONTINENT_NAMES_EN = {
    "asia": "Asia",
    "europe": "Europe",
    "north-america": "North America",
    "south-america": "South America",
    "africa": "Africa",
    "oceania": "Oceania",
}

GRADES = {
    "A": "通訊社或權威媒體",
    "B": "地區主流媒體或官方發布",
    "C": "聚合站、二手轉述或單一來源，需再驗證",
}

# ---------------------------------------------------------------- 時間解析

# 時區偏移的權威改由 tz_resolve（系統 IANA 資料庫）計算，見該模組的模組說明。
# 本表只在系統找不到 tzdata 時作為退回用對照，且仍保留給其他參考者使用；
# 它是固定小時數，表達不了日光節約時間，也不分地區消歧，所以不自動作為排序依據。
TZ_OFFSET = {
    "KST": 9, "JST": 9, "ICT": 7, "MYT": 8, "SGT": 8, "WIB": 7,
    "PHT": 8, "IST": 5.5, "NPT": 5.75, "PKT": 5, "BST": 6, "AFT": 4.5,
    "EET": 2, "EEST": 3, "CET": 1, "CEST": 2, "WET": 0, "GMT": 0, "UTC": 0,
    "MSK": 3, "AZOT": -1,
    "EST": -5, "EDT": -4, "CST": -6, "CDT": -5, "MST": -7, "PST": -8,
    "PDT": -7, "AKST": -9,
    "AEST": 10, "AEDT": 11, "NZST": 12, "NZDT": 13,
    "BRT": -3, "ART": -3, "CLT": -4, "COT": -5, "PET": -5, "VET": -4,
}

RE_FULL = re.compile(
    r"(20\d{2})-(\d{2})-(\d{2})[ T](\d{1,2}):(\d{2})(?::\d{2})?\s*([A-Z]{2,5})?"
)
RE_DATE_ONLY = re.compile(r"(20\d{2})-(\d{2})-(\d{2})")
RE_MD_ONLY = re.compile(r"(?<!\d)(\d{1,2})-(\d{1,2})(?!\d)")
# 時間範圍的縮寫只寫在尾端（例：03:55 至 04:31 UTC），此時縮寫屬於整個範圍，
# 不能因為沒貼在第一個時刻後面就當成「未標時區」。
RE_RANGE_TZ = re.compile(r"^\s*(?:至|-|~|–)\s*\d{1,2}:\d{2}(?::\d{2})?\s*([A-Z]{2,5})")

# 描述性時段 → 代表時刻，純粹為了可排序
REASONABLE_HOURS = {
    "晨間": 8, "早上": 8, "上午": 9, "中午": 12, "午間": 12,
    "下午": 15, "傍晚": 18, "夜間": 21, "晚間": 21, "深夜": 23,
}


# 解析後附在每則新聞上的時區標記，供建置報告與資料查核使用：
#   ok             由 tzdata 算出當日偏移（含依地點線索消歧）
#   dst-assumed    同上，但來源寫的縮寫與該區當日實際縮寫不同（沿用冬令標籤），
#                  偏移已按該則新聞的日期換算
#   assumed-utc    來源只給時刻、沒有縮寫，沿用「未標時區即 UTC」的專案慣例
#   tz-ambiguous   多個地區共用同一縮寫而且地點給不出線索 → 不排序、列警告
#   tz-unknown     tzdata 與對照表都查不到這個縮寫 → 不排序、列警告
#   fallback-tzoffset  系統沒有 tzdata，退回 TZ_OFFSET 的固定值
TZ_STATUS_OK = ("ok", "dst-assumed")

# 只有日期、沒有時刻的新聞不涉及時區換算，但欄位要齊全，
# 否則下游（介面與閘門）得處處防缺鍵。
TZ_BLANK = {"tz_zone": None, "tz_status": "", "tz_note": ""}


def _tz_unresolved(item: dict, status: str, tz: str | None, note: str,
                   precision: str | None = None) -> dict:
    """偏移無法判定時的輸出：不假裝知道是哪一刻。

    sort_iso 給 None、has_exact_time 給 False，介面會退回以日期排序與顯示；
    這是刻意選擇——把不知道寫成 UTC 會讓讀者以為比較得準。
    """
    item.update({"sort_iso": None, "precision": precision or status,
                 "tz": tz or "UTC",
                 "has_exact_time": False, "tz_zone": None,
                 "tz_status": status, "tz_note": note})
    return item


def parse_timestamp(raw: str, default_date: str | None,
                    place: str | None = None, source: str | None = None) -> dict:
    """把來源自報時間拆成可排序用的 UTC 時間點。

    回傳 sort_iso / precision / has_exact_time，另附 tz_zone / tz_status /
    tz_note 記錄這一筆的時區是怎麼定的。
    來源常只寫「12-16 晨間簡報」這類描述，此時不假裝知道精確時刻，
    而是以代表時刻代入排序，並把 precision 標為較低等級，讓介面能如實說明。
    place 與 source 是消歧線索：同一個 CST，地點寫北京與寫芝加哥差 14 小時。
    """
    text = raw or ""

    m = RE_FULL.search(text)
    if m:
        y, mo, d, hh, mm, tz = m.groups()
        from_range = False
        if not tz:
            # 「03:55 至 04:31 UTC」這種寫法，縮寫屬於整個範圍，要回頭補上
            mr = RE_RANGE_TZ.match(text[m.end():])
            if mr:
                tz, from_range = mr.group(1), True
        try:
            wall = datetime(int(y), int(mo), int(d), int(hh), int(mm))
        except ValueError:
            # 日期本身不合法（例：2 月 30 日），原本的行為就是不給排序值
            return _tz_unresolved({"tz": tz or "UTC"}, "bad-date", tz,
                                  "日期欄不合法，無法換算", precision="none")

        res = tz_resolve.resolve(tz, when=wall, place=place, source=source)
        base = {"tz": tz or "UTC"}
        if res.ok:
            offset = res.offset_hours
            status = "dst-assumed" if res.dst_assumed else "ok"
            note = "；".join(x for x in (
                "縮寫取自時間範圍尾端，適用於本時刻" if from_range else "",
                res.evidence, res.note) if x)
            utc = wall.replace(tzinfo=timezone.utc) - timedelta(hours=offset)
            return {**base,
                    "sort_iso": utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "precision": "exact",
                    "has_exact_time": True,
                    "tz_zone": res.zone,
                    "tz_status": status,
                    "tz_note": note}

        if res.method == "no-abbr":
            # 沒有縮寫不等於有錯：沿用專案慣例以 UTC 代入，但要列得看得見
            utc = wall.replace(tzinfo=timezone.utc)
            return {**base,
                    "sort_iso": utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "precision": "exact",
                    "has_exact_time": True,
                    "tz_zone": None,
                    "tz_status": "assumed-utc",
                    "tz_note": "來源只有時刻、沒有時區縮寫，依慣例視為 UTC"}

        if res.method == "no-tzdata" and (tz or "").upper() in TZ_OFFSET:
            # 資料庫缺席時寧可沿用舊表的固定值，也不要整站失去排序；
            # 這是一個會偏 1 小時的已知取捨，所以狀態要標出來、報告要列。
            utc = wall.replace(tzinfo=timezone.utc) - timedelta(
                hours=TZ_OFFSET[(tz or "").upper()])
            return {**base,
                    "sort_iso": utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "precision": "exact",
                    "has_exact_time": True,
                    "tz_zone": None,
                    "tz_status": "fallback-tzoffset",
                    "tz_note": res.note}

        return _tz_unresolved(base, "tz-ambiguous" if res.ambiguous else "tz-unknown",
                              tz, res.describe())

    date = None
    md = RE_DATE_ONLY.search(text)
    if md:
        date = f"{md.group(1)}-{md.group(2)}-{md.group(3)}"
    elif default_date:
        md2 = RE_MD_ONLY.search(text)
        if md2:
            year = default_date.split("-")[0]
            date = f"{year}-{int(md2.group(1)):02d}-{int(md2.group(2)):02d}"
        else:
            date = default_date

    if not date:
        return {"sort_iso": None, "precision": "none", "tz": None,
                "has_exact_time": False, **TZ_BLANK}

    hour, matched = 12, False        # 無從判斷時以當日中午代表，避免排到兩端
    for word, h in REASONABLE_HOURS.items():
        if word in text:
            hour, matched = h, True
            break

    try:
        dt = datetime.strptime(date, "%Y-%m-%d").replace(hour=hour)
    except ValueError:
        return {"sort_iso": None, "precision": "none", "tz": None,
                "has_exact_time": False, **TZ_BLANK}

    return {
        "sort_iso": dt.strftime("%Y-%m-%dT%H:%M:00Z"),
        "precision": "approx" if matched else "date-only",
        "tz": None,
        "has_exact_time": False,
        **TZ_BLANK,
    }


# ---------------------------------------------------------------- Markdown

RE_SECTION = re.compile(r"^##\s+[一二三四五六七八九十]+、(.+?)\s*$")
RE_ROW = re.compile(r"^\|\s*([A-Z])-(\d+)\s*\|")
RE_TOPIC_ROW = re.compile(r"^\|\s*([^|]+?)\s*\|\s*(\d+)\s*筆")


def split_row(line: str) -> list[str]:
    """拆一列 Markdown 表格，去除首尾空欄。"""
    return [c.strip() for c in line.strip().strip("|").split("|")]


def parse_bullets(lines: list[str], keyword: str) -> list[str]:
    """抓指定章節下的條列內容。"""
    out, in_target = [], False
    for line in lines:
        if line.startswith("## "):
            in_target = keyword in line
            continue
        if in_target and line.strip().startswith("- "):
            out.append(line.strip()[2:].strip())
    return out


def parse_markdown(path: Path) -> dict:
    lines = path.read_text(encoding="utf-8").splitlines()

    title = path.stem
    m_title = re.search(r"#\s*【(.+?)】", "\n".join(lines[:3]))
    if m_title:
        title = m_title.group(1)

    m_date = re.match(r"(\d{4}-\d{2}-\d{2})", path.name)
    day = m_date.group(1) if m_date else (m_title.group(1) if m_title else "")

    items: list[dict] = []
    topics: list[dict] = []
    current_key = current_name = None

    for line in lines:
        sec = RE_SECTION.match(line)
        if sec:
            heading = sec.group(1)
            current_key = current_name = None
            for kw, (key, name, _icon) in CONTINENTS.items():
                if heading.startswith(kw):
                    current_key, current_name = key, name
                    break
            continue

        mt = RE_TOPIC_ROW.match(line)
        if mt and "筆" in line:
            topics.append({
                "name": mt.group(1).strip(),
                "count": int(mt.group(2)),
                "detail": split_row(line),
            })
            continue

        mr = RE_ROW.match(line)
        if not mr or line.count("|") < 6:
            continue

        cells = split_row(line)
        if len(cells) < 6:
            continue

        item_id, event, place, ts_raw, source, grade = cells[:6]
        cont = current_key or PREFIX_TO_CONTINENT.get(mr.group(1))

        items.append({
            "id": item_id,
            "day": day,
            "continent": cont,
            "continent_name": current_name or "",
            "event": event,
            "place": place,
            "time_raw": ts_raw,
            "sources_raw": source,
            "grade": (grade or "C").strip().upper()[:1],
            # 地點與來源一併帶進時間解析：CST、IST 這類縮寫要靠它們才能定案，
            # 少了線索就只能回報無法判定，不能憑感覺選一個。
            **parse_timestamp(ts_raw, day, place=place, source=source),
            # 來源常附帶註記，例如「Arirang（12:00 KST）」，
            # 列表用清過括號的短名，原始字串仍留在 sources_raw 供查證
            "sources": [clean for clean in
                        (re.sub(r"（.*?）|\(.*?\)", "", s).strip()
                         for s in re.split(r"、|, |;", source)) if clean],
        })

    return {
        "day": day,
        "title": title,
        "file": path.name,
        "summary": parse_bullets(lines, "摘要"),
        "method": parse_bullets(lines, "搜集方法"),
        "topics": topics,
        "items": items,
    }


# ---------------------------------------------------------------- 補強層

def load_enrich(dirs: list[Path], day: str) -> dict:
    """讀取 staging/<日期>.enrich*.json，多檔合併（後檔不覆蓋已存在的 id）。

    允許把補強檔分洲拆開維護，例如：
        2026-12-16.enrich.json            亞洲
        2026-12-16.enrich.europe.json     歐洲

    頂層 "day_en" 放這一天報告層級的英文欄位（標題、一分鐘摘要、方法論）。
    英文放補強層而不放 Markdown：那份檔案的章節結構是每日編輯器與語言閘門
    共同依賴的來源格式，在裡面插入英文章節會同時牽動兩邊；而補強層本來就是
    「中文來源之外補上的東西」該待的地方。
    "day" 維持是日期字串：編輯器拿它核對這一檔屬於哪一天，不能改成別的形式。
    """
    merged: dict = {"stories": {}, "day": {}}
    for d in dirs:
        if not d.is_dir():
            continue
        for f in sorted(d.glob(f"{day}.enrich*.json")):
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
            except json.JSONDecodeError as e:
                print(f"  ✗ 補強檔格式錯誤 {f}: {e}", file=sys.stderr)
                continue
            for sid, st in data.get("stories", {}).items():
                merged["stories"].setdefault(sid, st)
            # 分洲維護時英文可能只寫在其中一檔，所以逐鍵補齊而不整塊覆蓋：
            # 整塊覆蓋的話，後讀到那檔的空日期層會把先讀到的英文摘要抹掉。
            day_en = data.get("day_en")
            if isinstance(day_en, dict):
                for k, v in day_en.items():
                    merged["day"].setdefault(k, v)
    return merged


# 報告層英文欄位。缺了不擋建置：介面照全站既有慣例顯示原文並標示待補，
# 但欄位必須恆在，否則前端每讀一處都要多寫一次缺鍵判斷。
DAY_EN_LIST_FIELDS = ("summary_en", "method_en", "topics_en")


def merge_day_en(day_rec: dict, day_en: dict | None) -> dict:
    """把報告層英文併入這一天，缺的補空值。"""
    src = day_en if isinstance(day_en, dict) else {}
    day_rec["title_en"] = src.get("title_en") or ""
    for k in DAY_EN_LIST_FIELDS:
        v = src.get(k)
        day_rec[k] = v if isinstance(v, list) else []
    return day_rec


# 連結處理政策：只有「明確已移除」才剔除，其餘一律保留並標示。
# 401 是付費牆、403 是擋爬、連不上是網路因素，
# 都不構成「這篇報導不存在」的證據，剔除反而會丟掉正確出處。
LINK_KEEP = {"ok", "blocked", "timeout", "restricted", "unreachable", None}


# ------------------------------------------------------------ 來源中文名對照

SOURCE_NAMES_PATH = Path(__file__).resolve().parent.parent / "data" / "sources-zh.json"

# 對照表缺失時不讓建置失敗：站上沒有中文名的來源照樣顯示原名，
# 只是讀者看到的是外文。缺檔是「資訊還沒查齊」，不是資料損毀。
_source_alias: dict[str, dict] | None = None


def load_source_names(path: Path | None = None) -> dict[str, dict]:
    """建立「小寫別名 → 對照表條目」的查表，含 canonical key 本身。"""
    global _source_alias
    if _source_alias is not None:
        return _source_alias
    p = path or SOURCE_NAMES_PATH
    table: dict[str, dict] = {}
    if p.is_file():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"  ⚠ 來源對照表讀取失敗，改以原名顯示：{exc}", file=sys.stderr)
            _source_alias = {}
            return _source_alias
        for key, entry in data.items():
            if key == "_meta" or not isinstance(entry, dict):
                continue
            names = [key] + [str(a) for a in (entry.get("aliases") or [])]
            for n in names:
                n_l = n.strip().lower()
                if n_l and n_l not in table:      # 先列入者優先，避免別名互相蓋掉
                    table[n_l] = entry
    _source_alias = table
    return table


def name_of(outlet: str) -> dict:
    """把一個來源寫法對應到 {zh, verified, canonical}；查不到時 zh 為空。"""
    table = load_source_names()
    raw = (outlet or "").strip()
    if not raw:
        return {"raw": raw, "zh": "", "verified": None, "canonical": ""}
    # 站上有些 outlet 寫成「路透社（官方）」這種帶註記的形式，
    # 先試原字串，再試去掉括註的核心名，最後試原字串是否被某條別名包含。
    import re as _re
    keys = [raw, _re.sub(r"[（(].*?[）)]", "", raw).strip()]
    for k in keys:
        hit = table.get(k.lower())
        if hit:
            return {"raw": raw, "zh": hit.get("zh") or "",
                    "verified": bool(hit.get("verified", False)),
                    "canonical": hit.get("canonical") or k}
    return {"raw": raw, "zh": "", "verified": None, "canonical": ""}


def apply_source_names(item: dict) -> None:
    """替一則新聞補上三處來源顯示所需的中文欄位（只新增，不改既有欄位語意）。"""
    for lk in item.get("links", []):
        info = name_of(lk.get("outlet", ""))
        lk["outlet_zh"] = info["zh"]
        lk["outlet_verified"] = info["verified"]
    item["coverage_named"] = [name_of(c) if isinstance(c, str) else name_of(str(c))
                              for c in (item.get("coverage") or [])]
    item["sources_named"] = [name_of(s) for s in (item.get("sources") or [])]


def merge_enrich(item: dict, st: dict) -> dict:
    """把補強欄位併入新聞列；沒有補強過的項目維持原樣並標示。"""
    if not st:
        item["enriched"] = False
        item["headline_zh"] = item["headline_en"] = ""
        item["deck_zh"] = item["deck_en"] = ""
        item["coverage"] = []
        item["links"] = []
        item["body_zh"] = item["body_en"] = ""
        item["body_status"] = ""
        return item

    item["enriched"] = True
    for k in ("headline_zh", "headline_en", "deck_zh", "deck_en",
              "body_zh", "body_en", "body_status", "byline", "published"):
        item[k] = st.get(k, item.get(k, ""))
    item["coverage"] = st.get("coverage", [])

    kept, dropped = [], []
    for lk in st.get("links", []):
        if not str(lk.get("url", "")).startswith("http"):
            continue
        if (lk.get("status") or "ok") in LINK_KEEP:
            kept.append(lk)
        else:
            dropped.append(lk)
    item["links"] = kept
    item["dropped_links"] = dropped
    if dropped:
        item["link_note"] = f"{len(dropped)} 條連結已失效並剔除"
    if not kept:
        item["link_note"] = st.get("_連結備註", "連結待補")
    return item


# ---------------------------------------------------------------- 建置報告


def source_name_report(items: list[dict]) -> list[str]:
    """來源中文對照表的命中狀況。

    會把沒對上的來源列出來，是因為「站上還掛著外文原名」這件事如果不顯式報告，
    就會一直沒有人去補對照表，讀者也永遠不知道那是誰。
    """
    table = load_source_names()
    if not table:
        return ["  ⚠ 尚無來源中文對照表（data/sources-zh.json），"
                "來源將一律顯示外文原名"]
    unknown: set[str] = set()
    nozh: set[str] = set()
    named = 0
    total = 0
    for i in items:
        for l in i.get("links", []):
            total += 1
            if l.get("outlet_zh"):
                named += 1
            else:
                info = name_of(l.get("outlet", ""))
                (nozh if info["canonical"] else unknown).add(
                    l.get("outlet", ""))
        for c in i.get("coverage_named", []):
            if c["zh"]:
                continue
            (nozh if c["canonical"] else unknown).add(c["raw"])
    out = [f"  來源對照表：{len(table)} 個別名；連結中文名 {named}/{total} 筆已對應"]
    if nozh:
        out.append(f"  · 表內查無中文譯名 {len(nozh)} 個："
                   + "、".join(sorted(nozh)[:10]) + ("…" if len(nozh) > 10 else ""))
    if unknown:
        out.append(f"  · 尚不在對照表內 {len(unknown)} 個："
                   + "、".join(sorted(unknown)[:10]) + ("…" if len(unknown) > 10 else ""))
    return out


def tz_report(items: list[dict]) -> list[str]:
    """把這一輪的時區判定彙整成幾行輸出，一次列完，不逐則刷訊息。

    為什麼要在這裡彙總：時區判定的失敗（縮寫查不到、或多地區共用又沒有地點線索）
    原本是靜默的——當成 UTC 照樣排序、照樣發布，沒人知道哪幾筆的時序是錯的。
    """
    lines: list[str] = []
    st = tz_resolve.tzdata_status()
    if not st["available"]:
        lines.append(f"  ✗ 時區：{st['error']}")
        lines.append("    本次改用寫死的對照表換算，夏令與多地區縮寫無法處理，"
                     "排序可能有 1～14 小時誤差。")
        return lines

    with_tz = [i for i in items if i.get("tz_status")]
    ok = [i for i in with_tz if i["tz_status"] in TZ_STATUS_OK]
    evi = [i for i in ok if "→" in (i.get("tz_note") or "")]
    dst = [i for i in ok if i["tz_status"] == "dst-assumed"]
    utc_guess = [i for i in with_tz if i["tz_status"] == "assumed-utc"]
    fallback = [i for i in with_tz if i["tz_status"] == "fallback-tzoffset"]
    bad_date = [i for i in with_tz if i["tz_status"] == "bad-date"]
    bad = [i for i in with_tz if i["tz_status"] not in TZ_STATUS_OK
           and i["tz_status"] not in ("assumed-utc", "fallback-tzoffset", "bad-date")]

    lines.append(f"  時區：以系統 IANA 資料庫換算 {len(with_tz)} 筆"
                 f"（{st['dir']}，{st['count']} 個時區）")
    if evi:
        lines.append(f"    · 依地點／來源線索消歧 {len(evi)} 筆："
                     + "；".join(f"{i['id']} {i['tz']}→{i['tz_zone']}" for i in evi[:8])
                     + ("…" if len(evi) > 8 else ""))
    if dst:
        lines.append(f"    · 來源沿用冬令標籤、已按該日實際偏移換算 {len(dst)} 筆："
                     + "；".join(f"{i['id']} {i['tz']}（{i['tz_zone']}）" for i in dst[:8])
                     + ("…" if len(dst) > 8 else ""))
    if fallback:
        lines.append(f"    ⚠ {len(fallback)} 筆退回寫死的對照表："
                     + "、".join(i["id"] for i in fallback[:10]))
    if utc_guess:
        lines.append(f"    · 來源只有時刻、未附時區縮寫 {len(utc_guess)} 筆，"
                     f"依慣例視為 UTC（待人工確認）："
                     + "、".join(i["id"] for i in utc_guess[:12])
                     + ("…" if len(utc_guess) > 12 else ""))
    if bad_date:
        lines.append(f"    ⚠ 日期欄不合法、無法換算 {len(bad_date)} 筆："
                     + "、".join(f"{i['id']}「{i['time_raw']}」" for i in bad_date[:6]))
    if bad:
        lines.append(f"    ⚠ 時區無法判定 {len(bad)} 筆，已退回以日期排序"
                     f"（不假裝是 UTC）：")
        for i in bad:
            lines.append(f"        {i['id']}「{i['time_raw']}」地點「{i['place']}」"
                         f"→ {i['tz_note']}")
    return lines


# ---------------------------------------------------------------- 主流程

def collect_files(dirs: list[Path]) -> list[Path]:
    """彙整各目錄的 Markdown，同名檔案以先出現的目錄為準。"""
    found: dict[str, Path] = {}
    for d in dirs:
        if not d.is_dir():
            continue
        for f in sorted(d.glob("*.md")):
            found.setdefault(f.name, f)
    return sorted(found.values(), key=lambda p: p.name)


def _rel(p: Path, root: Path) -> str:
    """換成相對專案根的路徑；根目錄之外的東西保留原樣但標記。"""
    p = Path(p)
    try:
        return str(p.relative_to(root)) or "."
    except ValueError:
        return f"<專案外>{p}"


def main() -> int:
    here = Path(__file__).resolve().parent.parent
    ap = argparse.ArgumentParser(description="建立新聞網站資料檔")
    ap.add_argument("staging", nargs="?", default=None,
                    help="只使用這個目錄作為來源；不給則用專案內的 staging/")
    ap.add_argument("--extra-staging", action="append", default=[],
                    metavar="目錄", dest="extra",
                    help="額外的來源目錄，可重覆給；擱檔在專案外時用這個指定")
    ap.add_argument("-o", "--outdir", default=str(here / "data"),
                    help="輸出目錄，預設 <專案>/data")
    args = ap.parse_args()

    # 預設只掃專案內的 staging/。先前它還偷偷把擱檔目錄列為來源，後果有兩個：
    # 一是從版控 clone 出來的建置跟本機的建置掃到不同目錄，二是產出的資料檔
    # 裡會出現本機絕對路徑。要掃專案外的目錄請明確給 --extra-staging。
    dirs = [Path(args.staging)] if args.staging else [here / "staging"]
    dirs += [Path(p) for p in args.extra]
    files = collect_files(dirs)
    if not files:
        print("✗ 沒有找到任何 Markdown："
              + "、".join(str(d) for d in dirs), file=sys.stderr)
        return 1

    days = sorted((parse_markdown(f) for f in files), key=lambda d: d["day"])

    # 併入補強層（連結、雙語標題、跨源報導、全文）與報告層英文（封面摘要）
    enrich_days = 0
    day_en_days = 0
    for d in days:
        en = load_enrich(dirs, d["day"])
        stories = en.get("stories", {})
        if stories:
            enrich_days += 1
        d["items"] = [merge_enrich(i, stories.get(i["id"])) for i in d["items"]]
        merge_day_en(d, en.get("day"))
        if d["summary_en"]:
            day_en_days += 1

    all_items = [i for d in days for i in d["items"]]
    for i in all_items:
        apply_source_names(i)

    used = {i["continent"] for i in all_items}
    payload = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        # 寫相對路徑：產出檔會被公開且會進版控，絕對路徑一方面洩漏本機目錄，
        # 另一方面讓每次在不同機器上建置都產生無意義的 diff。
        "source_dirs": [_rel(d, here) for d in dirs if d.is_dir()],
        "continents": [
            {"key": key, "name": name, "name_en": CONTINENT_NAMES_EN.get(key, name),
             "icon": icon,
             "scope": CONTINENT_SCOPE.get(key, ""),
             "count": sum(1 for i in all_items if i["continent"] == key)}
            for key, name, icon in CONTINENTS.values() if key in used
        ],
        "grades": GRADES,
        "days": days,
        "items": all_items,
    }

    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    (outdir / "news.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    (outdir / "news.js").write_text(
        "window.NEWS_DATA = "
        + json.dumps(payload, ensure_ascii=False) + ";\n", encoding="utf-8")

    exact = sum(1 for i in all_items if i["has_exact_time"])
    enriched = sum(1 for i in all_items if i["enriched"])
    withlink = sum(1 for i in all_items if i["links"])
    withbody = sum(1 for i in all_items if i["body_zh"])
    no_cont = [i["id"] for i in all_items if not i["continent"]]

    print(f"✓ 讀取 {len(files)} 個檔案 → {len(all_items)} 則新聞、{len(days)} 個日期")
    for d in dirs:
        if d.is_dir():
            print(f"    來源 {d}（{len(list(d.glob('*.md')))} 個 Markdown）")
    print(f"  有精確時刻 {exact} 筆／僅日期 {len(all_items) - exact} 筆")
    print(f"  補強層：{enrich_days} 個日期檔，已補 {enriched}/{len(all_items)} 筆"
          f"（有可用連結 {withlink}、有全文 {withbody}）")
    # 封面的一分鐘摘要是頭版內容，英文缺席會直接掛在讀者眼前，
    # 所以像補強進度一樣回報，不要讓它變成只有翻資料檔才發現的缺口。
    print(f"  報告層英文：摘要已補 {day_en_days}/{len(days)} 日"
          + ("，封面英文完整" if day_en_days == len(days)
             else "，缺者封面以中文呈現並標示「英文摘要待補」"))
    for line in source_name_report(all_items):
        print(line)
    if len(all_items) - enriched:
        print(f"  ⚠ 尚未補強 {len(all_items) - enriched} 筆，"
              f"介面上會顯示「標題與連結待補」")
    for line in tz_report(all_items):
        print(line)
    if no_cont:
        print(f"  ⚠ 無法判定洲別：{', '.join(no_cont)}")
    print(f"→ {outdir / 'news.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
