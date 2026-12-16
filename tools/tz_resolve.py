#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""時區縮寫解析：把來源自報的縮寫換算成偏移小時，數值一律取自系統的 IANA 時區資料庫。

為什麼要換掉寫死的對照表
------------------------
本模組接手「縮寫 → 偏移小時」這段邏輯，數值改由 zoneinfo 計算；
舊的寫死對照表仍留在 build_data.TZ_OFFSET，只在查不到時區資料庫時當 fallback。
寫死小時數有三個會實際錯到新聞排序上的問題，2026-12-16 逐條比對 tzdata 後確認：

1. 表外的縮寫無處可查。`WAT`、`PGT`、`ALMT`、`GET`、`SAST`、`FJT` 這類真實存在的
   時區，舊表一筆都沒有；呼叫端把它們當成 +0，排序偏 1～13 小時，而且不留痕跡。
   本模組查不到時一律回報失敗，不假裝是 UTC。
2. 同一縮寫屬於好幾個地區（tzdata 歸納結果）：
   `CST` 中國／臺灣 +8、北美中部 −6、古巴 −5，極差 14 小時；
   `PST` 北美太平洋 −8／−7，但也指菲律賓 +8，極差 16 小時；
   `BST` 在 tzdata 只剩英國夏令 +1（孟加拉 +6 已不用 BST 標籤，布干維爾另有 +11）；
   `IST` 印度 5.5、以色列 2／3、愛爾蘭 0／1；
   `AST` 阿拉伯 +3 與加勒比海 −4；`GST` 海灣 +4 與南喬治亞 −2；
   `ACT` 巴西阿克里 −5 與澳洲首都領地；`EST` 北美 −5（澳洲東部舊稱 EST 是 +10，
   tzdata 現行標籤為 AEST，故必須由地點而不是由縮寫判斷）。
   武斷選一個必然錯一批，所以消歧要靠地點與來源線索。
3. 固定小時數表達不了日光節約時間。`AEST` 寫死 10，但澳洲東南部在夏令期間該日
   實際是 +11；`CET`／`CEST`、`EET`／`EEST`、`NZST`／`NZDT`、`CLT`（智利 1 月是
   −3 而非 −4）、`AKST` 同理。偏移必須由「該則新聞的那一天」決定。

判定順序（resolve）
-------------------
1. 先收齊候選解讀：策展對照表 ∪ 掃描 tzdata 實際標籤。兩邊都查不到 → 回報失敗。
2. 有地點或來源線索時，用它把候選收斂成唯一一個 IANA zone。線索只用來**在候選中
   擇一**，不會推翻單一解讀的縮寫（`AEDT` 不會因為地點寫邁阿密就被當成美國時區）。
   地點線索分兩級：地名直接對應的區（強）、國名對應的國別（次）。
3. 沒有線索且只有一個解讀 → 用該解讀的主要參考區。
4. 沒有線索且有多個解讀，但它們在該日的偏移一致 → 照樣採用（例：`KST` 首爾與
   平壤都是 +9，選錯沒有後果，不必佔用警告清單）。
5. 其餘一律視為無法判定，回傳候選清單給建置端列進警告。
   理由是選錯會產生 14 小時的錯，不知道只讓排序退化成日期，前者會誤導讀者。

偏移一律呼叫 zoneinfo 取得，本模組不保存任何小時數；對照表只有區名與解讀標籤。

已知的侷限（不假裝沒有）
------------------------
· 系統 tzdata 已把許多地區的標籤改成數字式（`+07`、`+10`），因此 `ICT`、`SGT`、
  `MYT`、`PHT`、`PGT`、`ALMT`、`GET` 等縮寫掃不出來，要靠策展對照表列出區名；
  掃描只保證「未來出現的新縮寫」有機會被查見，不保證涵蓋所有慣用寫法。
· 完全沒有縮寫的時刻（例：「2026-12-16 05:31（轉述）」）本模組回傳 no-abbr；
  是否沿用「未標時區即視為 UTC」的專案慣例，交由呼叫端決定並回報。
· 本機沒有 Python 的 tzdata 套件，用的是系統 /usr/share/zoneinfo。換機器或換
  tzdata 版本時結果可能不同，自測會把資料庫路徑與時區數印出來供核對。

用法
    python3 tools/tz_resolve.py            # 印出解析表、歧義清單與自測
    from tz_resolve import resolve
    resolve("AEST", when=datetime(2026, 1, 15, 11, 11), place="雪梨").offset_hours
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import TZPATH, ZoneInfo, ZoneInfoNotFoundError, available_timezones

# 未給日期時，自測與僅有日期的新聞要用一個參考年份。年份不影響「冬令偏移」
# 的取值（取全年最小值），只影響掃描到的標籤樣本，所以固定寫死讓結果可重覆。
REFERENCE_YEAR = 2026

# ---------------------------------------------------------------- tzdata 可用性

_status: dict | None = None


def tzdata_status() -> dict:
    """回報系統 IANA 資料庫是否可用，以及實際讀的是哪個目錄。

    查不到時不擲例外、也不假裝成功：呼叫端要能把原因印給使用者看。
    """
    global _status
    if _status is not None:
        return _status
    dirs = [Path(p) for p in TZPATH if p]
    for extra in ("/usr/share/zoneinfo", "/usr/lib/zoneinfo", "/usr/share/lib/zoneinfo"):
        p = Path(extra)
        if p not in dirs:
            dirs.append(p)
    found = [d for d in dirs if d.is_dir() and (d / "UTC").is_file()]
    if not found:
        _status = {"available": False, "dir": None, "count": 0,
                   "error": "找不到 IANA 時區資料庫（已試 "
                            + "、".join(str(d) for d in dirs)
                            + "）。請安裝系統 tzdata 或 Python tzdata 套件。"}
        return _status
    try:
        zones = sorted(available_timezones())
    except Exception as exc:                                  # noqa: BLE001
        _status = {"available": False, "dir": str(found[0]), "count": 0,
                   "error": f"讀取時區清單失敗：{exc}"}
        return _status
    _status = {"available": True, "dir": str(found[0]), "count": len(zones), "error": ""}
    return _status


def available() -> bool:
    return tzdata_status()["available"]


def zone_info(key: str):
    """取 ZoneInfo，失敗回傳 None，讓呼叫端能區分「查無」與「壞掉」。"""
    if not available():
        return None
    try:
        return ZoneInfo(key)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return None


# ---------------------------------------------------------------- 正統 zone 清單
#
# available_timezones() 混著舊連結（US/Eastern、PST8PDT）與 Etc/* 這類非地名區，
# 直接當候選會讓同一縮寫冒出一堆重複解讀。zone.tab 列的是各區的主體代表點，
# 而且附帶 ISO 國家碼 —— 國別正是「這幾個候選是不是同一國」的判定依據。
# 缺檔時退回路徑前綴過濾（至少排掉 Etc/、right/ 這類）。

_LEGACY_PREFIX = ("Etc/", "right/", "posix/", "SystemV/")
_canon_cache: dict | None = None


def canonical_zones() -> dict[str, str]:
    """{正統 zone 名稱: ISO 國家碼}，國碼取不到時為空字串。結果快取。"""
    global _canon_cache
    if _canon_cache is not None:
        return _canon_cache
    out: dict[str, str] = {}
    bases = [Path(p) for p in TZPATH if p] + [Path("/usr/share/zoneinfo")]
    for tab in ("zone.tab", "zone1970.tab"):
        for base in bases:
            f = base / tab
            if not f.is_file():
                continue
            for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
                if not line.strip() or line.startswith("#"):
                    continue
                cols = line.split("\t")
                if len(cols) < 3:
                    continue
                codes = cols[0].strip().upper().split(",")
                # zone1970.tab 的國碼欄可能寫 "CN,TW"（爭議地區），這種就不記國別，
                # 寧可少一級線索，也不要讓同一個區同時代表兩個國家。
                out.setdefault(cols[2].strip(), codes[0] if len(codes) == 1 else "")
            if out:
                _canon_cache = out
                return out
    if available():
        for z in sorted(available_timezones()):
            if "/" in z and not z.startswith(_LEGACY_PREFIX):
                out[z] = ""
    _canon_cache = out
    return out


def country_of(zone: str) -> str:
    return canonical_zones().get(zone, "")


# ---------------------------------------------------------------- 縮寫掃描索引
#
# 掃正統區在 1 月與 7 月實際使用的 tzname，得到「這個縮寫有哪些區在用」。
# 這是「以 tzdata 為準」的具體做法：未來冒出來的縮寫不必先改程式就有機會被解析。

_scan_cache: dict[int, dict[str, set[str]]] = {}


def scan_index(year: int = REFERENCE_YEAR) -> dict[str, set[str]]:
    """{縮寫: 該年任何時候用過此縮寫的正統 zone}。"""
    if year in _scan_cache:
        return _scan_cache[year]
    idx: dict[str, set[str]] = {}
    if available():
        for z in canonical_zones():
            zi = zone_info(z)
            if zi is None:
                continue
            for m in (1, 7):
                idx.setdefault(zi.tzname(datetime(year, m, 15, 12)), set()).add(z)
    _scan_cache[year] = idx
    return idx


# ---------------------------------------------------------------- 線索對照表
#
# 地點與來源是消歧的唯一正當依據，所以線索要寫成可查、可核對的資料。
# 地名以繁體中文為主（記錄層的地點欄是中文），並收 IANA 路徑裡的英文城市名，
# 讓來源欄的英文媒體名也能提供線索。比對時：ASCII 詞走字界、中文詞走子字串。

ZONE_PLACES: dict[str, tuple[str, ...]] = {
    # 東亞
    "Asia/Taipei": ("台北", "臺灣", "台灣", "中華民國", "taipei", "taiwan"),
    "Asia/Shanghai": ("北京", "上海", "中國", "shanghai", "beijing", "china"),
    "Asia/Hong_Kong": ("香港", "hong kong", "hongkong"),
    "Asia/Macau": ("澳門", "macau"),
    "Asia/Seoul": ("首爾", "漢城", "南韓", "韓國", "seoul", "korea", "korean"),
    "Asia/Pyongyang": ("平壤", "北韓", "北朝鮮", "pyongyang"),
    "Asia/Tokyo": ("東京", "大阪", "京都", "日本", "tokyo", "japan", "osaka"),
    # 東南亞
    "Asia/Bangkok": ("曼谷", "泰國", "bangkok", "thailand", "thai"),
    "Asia/Jakarta": ("雅加達", "印尼", "爪哇", "jakarta", "indonesia"),
    "Asia/Pontianak": ("坤甸", "pontianak"),
    "Asia/Makassar": ("望加錫", "makassar", "sulawesi"),
    "Asia/Jayapura": ("查亞普拉", "jayapura", "papua"),
    "Asia/Singapore": ("新加坡", "singapore"),
    "Asia/Kuala_Lumpur": ("吉隆坡", "馬來西亞", "kuala lumpur", "malaysia"),
    "Asia/Brunei": ("斯里巴加灣", "汶萊", "brunei"),
    "Asia/Manila": ("馬尼拉", "菲律賓", "manila", "philippines", "philippine"),
    "Asia/Ho_Chi_Minh": ("胡志明市", "河內", "越南", "ho chi minh", "vietnam", "hanoi"),
    "Asia/Phnom_Penh": ("金邊", "柬埔寨", "phnom penh", "cambodia"),
    "Asia/Vientiane": ("永珍", "寮國", "vientiane", "laos"),
    "Asia/Yangon": ("仰光", "緬甸", "yangon", "myanmar"),
    # 南亞
    "Asia/Kathmandu": ("加德滿都", "尼泊爾", "kathmandu", "nepal"),
    "Asia/Karachi": ("喀拉蚩", "帕斯尼", "俾路支", "巴基斯坦", "karachi", "pakistan",
                     "balochistan"),
    "Asia/Kolkata": ("新德里", "德里", "印度", "孟買", "kolkata", "delhi", "india",
                     "mumbai"),
    "Asia/Colombo": ("可倫坡", "斯里蘭卡", "colombo", "sri lanka"),
    "Asia/Dhaka": ("達卡", "孟加拉", "dhaka", "bangladesh"),
    "Asia/Kabul": ("喀布爾", "阿富汗", "kabul", "afghanistan"),
    "Indian/Maldives": ("馬列", "馬爾地夫", "maldives"),
    # 西亞與中東
    "Asia/Tehran": ("德黑蘭", "伊朗", "tehran", "iran", "iranian"),
    "Asia/Baghdad": ("巴格達", "伊拉克", "baghdad", "iraq"),
    "Asia/Jerusalem": ("耶路撒冷", "以色列", "特拉維夫", "jerusalem", "israel"),
    "Asia/Riyadh": ("利雅得", "沙烏地", "麥加", "riyadh", "saudi"),
    "Asia/Qatar": ("杜哈", "卡達", "doha", "qatar"),
    "Asia/Bahrain": ("麥納瑪", "巴林", "bahrain", "manama"),
    "Asia/Dubai": ("杜拜", "阿聯", "迪拜", "dubai", "emirates"),
    "Asia/Muscat": ("馬斯喀特", "阿曼", "muscat", "oman"),
    "Asia/Aden": ("薩那", "葉門", "荷台達", "aden", "sanaa", "yemen", "hodeidah"),
    "Asia/Beirut": ("貝魯特", "黎巴嫩", "beirut", "lebanon"),
    "Asia/Damascus": ("大馬士革", "敘利亞", "damascus", "syria"),
    "Asia/Amman": ("安曼", "約旦", "amman", "jordan"),
    "Asia/Nicosia": ("尼科西亞", "塞浦路斯", "nicosia", "cyprus"),
    "Asia/Famagusta": ("法馬古斯塔", "famagusta", "northern cyprus"),
    "Asia/Gaza": ("加薩", "gaza", "palestine", "巴勒斯坦"),
    "Asia/Baku": ("巴庫", "亞塞拜然", "baku", "azerbaijan"),
    "Asia/Tbilisi": ("第比力希", "喬治亞", "tbilisi", "georgia"),
    "Asia/Yerevan": ("葉里溫", "亞美尼亞", "yerevan", "armenia"),
    "Asia/Almaty": ("阿拉木圖", "哈薩克", "almaty", "kazakhstan"),
    "Asia/Bishkek": ("比什凱克", "吉爾吉斯", "bishkek", "kyrgyz"),
    "Asia/Tashkent": ("塔什干", "烏茲別克", "tashkent", "uzbekistan"),
    "Asia/Dushanbe": ("杜尚別", "塔吉克", "dushanbe", "tajik"),
    "Asia/Ashgabat": ("阿什哈巴德", "土庫曼", "ashgabat", "turkmen"),
    "Europe/Istanbul": ("伊斯坦堡", "土耳其", "ankara", "istanbul", "turkey", "turkish"),
    # 俄羅斯、白俄與東歐
    "Europe/Moscow": ("莫斯科", "俄羅斯", "moscow", "russia", "russian", "kremlin"),
    "Europe/Kyiv": ("基輔", "烏克蘭", "kyiv", "ukraine", "ukrainian"),
    "Europe/Vilnius": ("維爾紐斯", "立陶宛", "vilnius", "lithuania"),
    "Europe/Riga": ("里加", "拉脫維亞", "riga", "latvia"),
    "Europe/Tallinn": ("塔林", "愛沙尼亞", "tallinn", "estonia"),
    "Europe/Minsk": ("明斯克", "白俄羅斯", "minsk", "belarus", "戈梅爾", "gomel"),
    "Europe/Chisinau": ("基希訥烏", "摩爾多瓦", "chisinau", "moldova"),
    "Europe/Kaliningrad": ("加里寧格勒", "kaliningrad"),
    "Europe/Samara": ("薩馬拉", "samara"),
    "Asia/Vladivostok": ("海參崴", "vladivostok"),
    "Asia/Yakutsk": ("雅庫茨克", "yakutsk"),
    "Asia/Irkutsk": ("伊爾庫茨克", "irkutsk"),
    "Asia/Magadan": ("馬加丹", "magadan"),
    "Asia/Novosibirsk": ("新西伯利亞", "novosibirsk"),
    "Asia/Omsk": ("鄂木斯克", "omsk"),
    "Asia/Yekaterinburg": ("葉卡捷琳堡", "yekaterinburg"),
    "Europe/Warsaw": ("華沙", "波蘭", "warsaw", "poland"),
    "Europe/Prague": ("布拉格", "捷克", "prague", "czech"),
    "Europe/Budapest": ("布達佩斯", "匈牙利", "budapest", "hungary"),
    "Europe/Bucharest": ("布加勒斯特", "羅馬尼亞", "bucharest", "romania"),
    "Europe/Sofia": ("索非亞", "保加利亞", "sofia", "bulgaria"),
    "Europe/Athens": ("雅典", "希臘", "athens", "greece", "greek"),
    "Europe/Tirane": ("地拉那", "阿爾巴尼亞", "tirane", "albania"),
    "Europe/Belgrade": ("貝爾格萊德", "塞爾維亞", "belgrade", "serbia"),
    "Europe/Zagreb": ("札格瑞布", "克羅埃西亞", "zagreb", "croatia"),
    "Europe/Sarajevo": ("塞拉耶佛", "波士尼亞", "sarajevo", "bosnia"),
    "Europe/Skopje": ("史高比耶", "馬其頓", "skopje"),
    "Europe/Podgorica": ("波德戈里察", "蒙特內哥羅", "podgorica", "montenegro"),
    "Europe/Ljubljana": ("盧布爾雅那", "斯洛文尼亞", "ljubljana"),
    "Europe/Bratislava": ("布拉提斯拉瓦", "斯洛伐克", "bratislava", "slovak"),
    # 西歐
    "Europe/London": ("倫敦", "英國", "英格蘭", "伯明罕", "london", "britain", "british"),
    "Europe/Dublin": ("都柏林", "愛爾蘭", "dublin", "ireland", "irish"),
    "Europe/Lisbon": ("里斯本", "葡萄牙", "lisbon", "portugal"),
    "Atlantic/Azores": ("亞速爾", "azores"),
    "Atlantic/Canary": ("加那利", "canary"),
    "Atlantic/Faroe": ("法羅", "faroe"),
    "Europe/Paris": ("巴黎", "法國", "馬賽", "paris", "france", "french"),
    "Europe/Berlin": ("柏林", "德國", "法蘭克福", "曼漢姆", "慕尼黑", "berlin", "germany",
                      "german", "frankfurt", "mannheim", "munich"),
    "Europe/Madrid": ("馬德里", "西班牙", "巴塞隆納", "madrid", "spain", "spanish"),
    "Europe/Rome": ("羅馬", "義大利", "米蘭", "威尼斯", "rome", "italy", "italian",
                    "milan", "venice", "vatican"),
    "Europe/Amsterdam": ("阿姆斯特丹", "荷蘭", "海牙", "amsterdam", "netherlands",
                         "dutch", "hague"),
    "Europe/Brussels": ("布魯塞爾", "比利時", "布魯塞", "brussels", "belgium", "belgian"),
    "Europe/Vienna": ("維也納", "奧地利", "vienna", "austria"),
    "Europe/Zurich": ("蘇黎世", "日內瓦", "瑞士", "zurich", "geneva", "switzerland",
                      "swiss"),
    "Europe/Copenhagen": ("哥本哈根", "丹麥", "copenhagen", "denmark", "danish"),
    "Europe/Stockholm": ("斯德哥爾摩", "瑞典", "stockholm", "sweden", "swedish"),
    "Europe/Oslo": ("奧斯陸", "挪威", "oslo", "norway", "norwegian"),
    "Europe/Helsinki": ("赫爾辛基", "芬蘭", "helsinki", "finland", "finnish"),
    "Europe/Mariehamn": ("瑪麗港", "mariehamn", "aland"),
    "Africa/Ceuta": ("休達", "ceuta"),
    "Africa/Algiers": ("阿爾及爾", "阿爾及利亞", "algeria", "algiers", "algerian"),
    "Africa/Tunis": ("突尼市", "突尼西亞", "tunis", "tunisia"),
    "Africa/Casablanca": ("卡薩布蘭卡", "摩洛哥", "casablanca", "morocco"),
    "Arctic/Longyearbyen": ("朗伊爾城", "longyearbyen", "svalbard"),
    # 非洲
    "Africa/Cairo": ("開羅", "埃及", "cairo", "egypt", "egyptian"),
    "Africa/Tripoli": ("的黎波里", "利比亞", "tripoli", "libya"),
    "Africa/Lagos": ("拉哥斯", "奈及利亞", "阿布札", "阿布賈", "lagos", "nigeria", "abuja"),
    "Africa/Accra": ("阿克拉", "迦納", "約貝", "accra", "ghana"),
    "Africa/Nairobi": ("奈洛比", "肯亞", "nairobi", "kenya", "kenyan"),
    "Africa/Addis_Ababa": ("阿迪斯阿貝巴", "衣索比亞", "addis", "ethiopia"),
    "Africa/Khartoum": ("喀土穆", "蘇丹", "khartoum", "sudan", "sudanese"),
    "Africa/Johannesburg": ("約翰尼斯堡", "南非", "普托麗亞", "johannesburg", "pretoria",
                            "south africa"),
    "Africa/Kinshasa": ("金夏沙", "剛果", "kinshasa", "congo"),
    "Africa/Lubumbashi": ("盧本巴希", "lubumbashi"),
    "Africa/Luanda": ("羅安達市", "安哥拉", "luanda", "angola"),
    "Africa/Maputo": ("馬布多", "莫三比克", "maputo", "mozambique"),
    "Africa/Lusaka": ("盧薩卡", "尚比亞", "lusaka", "zambia"),
    "Africa/Harare": ("哈拉雷", "辛巴威", "harare", "zimbabwe"),
    "Africa/Gaborone": ("哈博羅內", "波札那", "gaborone", "botswana"),
    "Africa/Windhoek": ("溫得和克", "納米比亞", "windhoek", "namibia"),
    "Africa/Kigali": ("基加力", "盧安達", "kigali", "rwanda"),
    "Africa/Bujumbura": ("布祖姆拉", "蒲隆地", "bujumbura", "burundi"),
    "Africa/Blantyre": ("布蘭太爾", "馬拉威", "blantyre", "malawi"),
    "Africa/Juba": ("朱巴", "南蘇丹", "juba", "south sudan"),
    "Africa/Dakar": ("達卡爾", "塞內加爾", "dakar", "senegal"),
    "Africa/Bamako": ("巴馬科", "馬利", "bamako", "mali"),
    "Africa/Ouagadougou": ("瓦加杜古", "布基納法索", "ouagadougou", "burkina"),
    "Africa/Niamey": ("尼阿美", "尼日", "niamey", "niger"),
    "Africa/Ndjamena": ("恩賈梅納", "查德", "ndjamena", "chad"),
    "Africa/Bangui": ("班基", "中非", "bangui"),
    "Africa/Brazzaville": ("布拉薩市", "brazzaville"),
    "Africa/Douala": ("杜阿拉", "喀麥隆", "雅溫得", "douala", "yaounde", "cameroon"),
    "Africa/Libreville": ("自由市", "加彭", "libreville", "gabon"),
    "Africa/Malabo": ("馬拉博", "赤道幾內亞", "malabo"),
    "Africa/Asmara": ("阿斯馬拉", "厄利垂亞", "asmara", "eritrea"),
    "Africa/Dar_es_Salaam": ("達累斯薩拉姆", "坦尚尼亞", "dar es salaam", "tanzania"),
    "Africa/Kampala": ("坎帕拉", "烏干達", "kampala", "uganda"),
    "Africa/Djibouti": ("吉布第", "吉布提", "djibouti"),
    "Africa/Mogadishu": ("摩加迪休", "索馬利亞", "mogadishu", "somalia"),
    "Africa/Maseru": ("馬塞魯", "賴索托", "maseru", "lesotho"),
    "Africa/Mbabane": ("姆巴巴內", "史瓦帝尼", "mbabane", "eswatini"),
    "Indian/Antananarivo": ("塔那那利佛", "馬達加斯加", "antananarivo", "madagascar"),
    # 北美與加勒比海
    "America/New_York": ("紐約", "曼哈頓", "華府", "華盛頓", "多拉爾", "邁阿密", "佛羅里達",
                         "波士頓", "費城", "亞特蘭大", "喬治亞州", "new york", "manhattan",
                         "washington", "miami", "doral", "florida", "boston",
                         "philadelphia", "atlanta"),
    "America/Chicago": ("芝加哥", "休士頓", "達拉斯", "聖路易斯", "明尼阿波利斯", "堪薩斯",
                        "密西根州", "德州", "chicago", "houston", "dallas", "texas",
                        "illinois", "minneapolis", "st louis", "michigan"),
    "America/Denver": ("丹佛", "鹽湖城", "阿爾伯克基", "柯林斯堡", "夏延",
                       "denver", "salt lake", "colorado", "new mexico", "utah",
                       "albuquerque", "cheyenne"),
    "America/Phoenix": ("鳳凰城", "亞利桑那", "圖森", "梅薩", "phoenix", "arizona",
                        "tuscon", "tucson", "mesa"),
    "America/Los_Angeles": ("洛杉磯", "舊金山", "矽谷", "西雅圖", "聖塔克拉拉", "帕羅奧圖",
                            "好萊塢", "加州", "los angeles", "san francisco",
                            "silicon valley", "seattle", "santa clara", "hollywood",
                            "california", "palo alto"),
    "America/Anchorage": ("安克拉治", "阿拉斯加", "anchorage", "alaska"),
    "America/Adak": ("阿達克", "adak", "aleutian"),
    "Pacific/Honolulu": ("檀香山", "珍珠港", "夏威夷", "honolulu", "hawaii",
                         "pearl harbor"),
    "America/Toronto": ("多倫多", "加拿大", "渥太華", "蒙特婁", "toronto", "ottawa",
                        "montreal", "canada", "canadian"),
    "America/Vancouver": ("溫哥華", "vancouver"),
    "America/Mexico_City": ("墨西哥市", "墨西哥", "mexico city", "mexico", "mexican"),
    "America/Merida": ("梅里達", "merida"),
    "America/Monterrey": ("蒙特雷", "monterrey"),
    "America/Havana": ("哈瓦那", "古巴", "關塔那摩", "havana", "cuba", "cuban",
                       "guantanamo"),
    "America/Port-au-Prince": ("太子港", "海地", "haiti", "haitian"),
    "America/Santo_Domingo": ("聖多明哥", "多明尼加", "santo domingo", "dominican"),
    "America/Puerto_Rico": ("波多黎各", "聖胡安", "puerto rico", "san juan"),
    "America/Jamaica": ("牙買加", "金士頓", "jamaica"),
    "America/Panama": ("巴拿馬市", "巴拿馬", "panama"),
    "America/Bogota": ("波哥大", "哥倫比亞", "考卡", "阿勞卡", "麥德林", "bogota",
                       "colombia", "colombian", "medellin"),
    "America/Caracas": ("卡拉卡斯", "委內瑞拉", "caracas", "venezuela", "venezuelan"),
    "America/Guayaquil": ("瓜雅基爾", "厄瓜多", "guayaquil", "ecuador"),
    "America/Lima": ("利馬", "秘魯", "lima", "peru", "peruvian"),
    "America/Santiago": ("聖地牙哥", "智利", "santiago", "chile", "chilean", "valparaiso"),
    "America/Argentina/Buenos_Aires": ("布宜諾斯艾利斯", "阿根廷", "內烏肯省", "內烏肯",
                                       "巴塔哥尼亞", "buenos aires", "argentina",
                                       "argentine", "patagonia", "neuquen"),
    "America/Montevideo": ("蒙得維的亞", "烏拉圭", "montevideo", "uruguay"),
    "America/Asuncion": ("亞松森", "巴拉圭", "asuncion", "paraguay"),
    "America/Argentina/Cordoba": ("科爾多瓦", "羅薩里奧", "波薩達斯", "米西奧內斯",
                                  "cordoba", "rosario", "misiones"),
    "America/La_Paz": ("拉巴斯", "玻利維亞", "la paz", "bolivia"),
    "America/Sao_Paulo": ("聖保羅", "巴西利亞", "里約熱內盧", "亞馬遜", "sao paulo",
                          "brasilia", "rio de janeiro", "brazil", "brazilian", "amazon"),
    "America/Belem": ("貝倫", "貝倫市", "belem"),
    "America/Manaus": ("馬瑙斯", "manaus"),
    "America/Rio_Branco": ("里約布蘭科", "阿克里", "rio branco", "acre"),
    "America/Paramaribo": ("巴拉馬利波", "蘇利南", "paramaribo"),
    "America/Guyana": ("佐治頓", "蓋亞那", "georgetown", "guyana"),
    # 大洋洲與太平洋
    "Australia/Sydney": ("雪梨", "悉尼", "紐卡斯爾", "新南威爾斯", "堪培拉", "墨爾本",
                         "澳洲", "圖馬特", "富林德斯島", "sydney", "melbourne", "canberra",
                         "australia", "australian", "tumut"),
    "Australia/Brisbane": ("布里斯本", "昆士蘭", "凱恩斯", "黃金海岸", "brisbane",
                           "queensland", "cairns"),
    "Australia/Adelaide": ("阿德雷德", "阿德萊德", "adelaide"),
    "Australia/Darwin": ("達爾文", "北領地", "darwin"),
    "Australia/Perth": ("柏斯", "珀斯", "西澳", "perth"),
    "Australia/Hobart": ("荷巴特", "塔斯馬尼亞", "hobart", "tasmania"),
    "Australia/Lord_Howe": ("豪勳爵島", "lord howe"),
    "Pacific/Auckland": ("威靈頓", "奧克蘭", "紐西蘭", "格雷茅斯", "基督城", "new zealand",
                         "auckland", "wellington", "greymouth", "christchurch"),
    "Pacific/Port_Moresby": ("莫士比港", "巴布亞紐幾內亞", "port moresby",
                             "papua new guinea"),
    "Pacific/Bougainville": ("布干維爾", "bougainville"),
    "Pacific/Fiji": ("蘇瓦", "斐濟", "suva", "fiji"),
    "Pacific/Guadalcanal": ("奧基亞", "霍尼亞拉", "索羅門", "guadalcanal", "honiara",
                            "solomon"),
    "Pacific/Efate": ("維拉港", "萬那杜", "port vila", "vanuatu"),
    "Pacific/Noumea": ("努美阿", "新喀里多尼亞", "noumea"),
    "Pacific/Nauru": ("諾魯", "nauru", "yaren"),
    "Pacific/Tarawa": ("塔拉瓦", "吉里巴斯", "tarawa", "kiribati"),
    "Pacific/Majuro": ("馬朱羅", "馬紹爾", "majuro", "marshall"),
    "Pacific/Pohnpei": ("波納佩", "帕利基爾", "pohnpei", "ponape"),
    "Pacific/Chuuk": ("楚克", "chuuk", "truk"),
    "Pacific/Kosrae": ("科斯雷", "kosrae"),
    "Pacific/Palau": ("柯羅", "帛琉", "koror", "palau"),
    "Pacific/Chatham": ("查塔姆", "chatham"),
    "Pacific/Tongatapu": ("努瓜亞法", "東加", "tonga"),
    "Pacific/Apia": ("阿皮亞", "薩摩亞", "apia", "samoa"),
    "Pacific/Pago_Pago": ("帕果帕果", "美屬薩摩亞", "pago pago"),
    "Pacific/Tahiti": ("大溪地", "塔希提", "tahiti"),
    "Pacific/Marquesas": ("馬克薩斯", "marquesas"),
    "Pacific/Rarotonga": ("拉羅東加", "庫克群島", "rarotonga", "cook islands"),
    "Pacific/Niue": ("紐埃", "niue"),
    "Pacific/Kanton": ("鳳凰群島", "坎頓島", "kanton", "canton"),
    "Pacific/Fakaofo": ("法考福", "托克勞", "fakaofo", "tokelau"),
    "Antarctica/McMurdo": ("麥墨多", "mcmurdo"),
    "Antarctica/Macquarie": ("macquarie",),
    # 其他
    "Atlantic/Reykjavik": ("雷克雅維克", "冰島", "reykjavik", "iceland", "icelandic"),
    "Etc/GMT": (),
    "Etc/UTC": (),
}

# 國家層級的次要線索：地名不在上表時，還可用國別把候選收斂到同一國的解讀。
COUNTRY_PLACES: dict[str, tuple[str, ...]] = {
    "TW": ("臺灣", "台灣", "中華民國"),
    "CN": ("中國", "北京", "中方", "china", "chinese", "xinhua"),
    "HK": ("香港",), "MO": ("澳門",),
    "KR": ("南韓", "韓國", "首爾", "korea", "korean"),
    "KP": ("北韓", "北朝鮮", "平壤"),
    "JP": ("日本", "東京", "japan", "japanese"),
    "TH": ("泰國", "曼谷", "thailand", "thai"),
    "ID": ("印尼", "雅加達", "indonesia"),
    "SG": ("新加坡", "singapore"), "MY": ("馬來西亞", "吉隆坡", "malaysia"),
    "PH": ("菲律賓", "馬尼拉", "philippines"), "VN": ("越南", "vietnam"),
    "KH": ("柬埔寨", "cambodia"), "LA": ("寮國", "laos"), "MM": ("緬甸", "myanmar"),
    "BN": ("汶萊", "brunei"),
    "NP": ("尼泊爾", "nepal"), "PK": ("巴基斯坦", "pakistan"),
    "IN": ("印度", "新德里", "india", "indian"), "BD": ("孟加拉", "達卡", "bangladesh"),
    "AF": ("阿富汗", "afghanistan"), "LK": ("斯里蘭卡", "sri lanka"),
    "MV": ("馬爾地夫", "maldives"),
    "IR": ("伊朗", "德黑蘭", "iran", "iranian"), "IQ": ("伊拉克", "iraq"),
    "IL": ("以色列", "耶路撒冷", "israel", "israeli"),
    "SA": ("沙烏地", "利雅得", "saudi"), "QA": ("卡達", "杜哈", "qatar"),
    "AE": ("阿聯", "杜拜", "emirates"), "OM": ("阿曼", "oman"),
    "BH": ("巴林", "bahrain"), "YE": ("葉門", "薩那", "yemen"),
    "LB": ("黎巴嫩", "lebanon", "hezbollah"), "SY": ("敘利亞", "syria"),
    "JO": ("約旦", "jordan"), "CY": ("塞浦路斯", "cyprus"),
    "PS": ("加薩", "巴勒斯坦", "palestine"),
    "AZ": ("亞塞拜然", "azerbaijan"), "GE": ("喬治亞", "georgia"),
    "AM": ("亞美尼亞", "armenia"), "KZ": ("哈薩克", "kazakhstan"),
    "KG": ("吉爾吉斯", "kyrgyz"), "UZ": ("烏茲別克", "uzbekistan"),
    "TJ": ("塔吉克", "tajik"), "TM": ("土庫曼", "turkmen"),
    "TR": ("土耳其", "turkey", "turkish"),
    "UA": ("烏克蘭", "基輔", "ukraine"), "RU": ("俄羅斯", "莫斯科", "russia", "kremlin"),
    "BY": ("白俄羅斯", "戈梅爾", "belarus"), "MD": ("摩爾多瓦", "moldova"),
    "PL": ("波蘭", "poland"), "CZ": ("捷克", "布拉格", "czech"),
    "SK": ("斯洛伐克", "slovak"), "HU": ("匈牙利", "hungary"),
    "RO": ("羅馬尼亞", "romania"), "BG": ("保加利亞", "bulgaria"),
    "GR": ("希臘", "greece"), "AL": ("阿爾巴尼亞", "albania"),
    "RS": ("塞爾維亞", "serbia"), "HR": ("克羅埃西亞", "croatia"),
    "BA": ("波士尼亞", "bosnia"), "ME": ("蒙特內哥羅", "montenegro"),
    "MK": ("馬其頓",), "SI": ("斯洛文尼亞",),
    "EE": ("愛沙尼亞", "estonia"), "LV": ("拉脫維亞", "latvia"),
    "LT": ("立陶宛", "lithuania"),
    "GB": ("英國", "倫敦", "英格蘭", "britain", "british", "uk"),
    "IE": ("愛爾蘭", "都柏林", "ireland", "irish"),
    "PT": ("葡萄牙", "portugal"), "ES": ("西班牙", "馬德里", "spain", "spanish"),
    "FR": ("法國", "巴黎", "france", "french"),
    "DE": ("德國", "柏林", "germany", "german"),
    "IT": ("義大利", "羅馬", "italy", "italian"),
    "NL": ("荷蘭", "海牙", "netherlands", "dutch"),
    "BE": ("比利時", "布魯塞爾", "belgium", "belgian"),
    "CH": ("瑞士", "日內瓦", "switzerland", "swiss"),
    "AT": ("奧地利", "維也納", "austria"), "SE": ("瑞典", "sweden"),
    "NO": ("挪威", "norway"), "DK": ("丹麥", "denmark"), "FI": ("芬蘭", "finland"),
    "IS": ("冰島", "iceland"),
    "EG": ("埃及", "開羅", "egypt"), "LY": ("利比亞", "libya"),
    "NG": ("奈及利亞", "阿布札", "nigeria"), "KE": ("肯亞", "奈洛比", "kenya"),
    "ET": ("衣索比亞", "阿迪斯阿貝巴", "ethiopia"), "SD": ("蘇丹", "喀土穆", "sudan"),
    "SS": ("南蘇丹", "south sudan"), "ZA": ("南非", "約翰尼斯堡", "south africa"),
    "CD": ("剛果", "金夏沙", "congo"), "AO": ("安哥拉", "angola"),
    "MZ": ("莫三比克", "mozambique"), "ZM": ("尚比亞", "zambia"),
    "ZW": ("辛巴威", "zimbabwe"), "BW": ("波札那", "botswana"),
    "NA": ("納米比亞", "namibia"), "RW": ("盧安達", "rwanda"),
    "BI": ("蒲隆地", "burundi"), "MW": ("馬拉威", "malawi"),
    "GH": ("迦納", "阿克拉", "ghana"), "ML": ("馬利", "mali"),
    "BF": ("布基納法索", "burkina"), "NE": ("尼日", "niger"), "TD": ("查德", "chad"),
    "CF": ("中非",), "CG": ("剛果布拉薩",), "CM": ("喀麥隆", "cameroon"),
    "GA": ("加彭", "gabon"), "GQ": ("赤道幾內亞",), "MG": ("馬達加斯加", "madagascar"),
    "ER": ("厄利垂亞", "eritrea"), "TZ": ("坦尚尼亞", "tanzania"),
    "UG": ("烏干達", "uganda"), "DJ": ("吉布提", "djibouti"),
    "SO": ("索馬利亞", "somalia"), "LS": ("賴索托", "lesotho"),
    "SZ": ("史瓦帝尼", "eswatini"),
    "US": ("美國", "白宮", "華府", "華盛頓", "new york", "washington", "united states"),
    "CA": ("加拿大", "渥太華", "多倫多", "canada", "canadian"),
    "MX": ("墨西哥", "mexico"), "CU": ("古巴", "哈瓦那", "cuba"),
    "HT": ("海地", "haiti"), "DO": ("多明尼加", "dominican"),
    "JM": ("牙買加", "jamaica"), "PR": ("波多黎各", "puerto rico"),
    "PA": ("巴拿馬", "panama"), "CO": ("哥倫比亞", "波哥大", "colombia"),
    "VE": ("委內瑞拉", "venezuela"), "EC": ("厄瓜多", "ecuador"),
    "PE": ("秘魯", "peru"), "CL": ("智利", "聖地牙哥", "chile"),
    "AR": ("阿根廷", "布宜諾斯艾利斯", "argentina"),
    "UY": ("烏拉圭", "蒙得維的亞", "uruguay"), "PY": ("巴拉圭", "paraguay"),
    "BO": ("玻利維亞", "bolivia"), "BR": ("巴西", "巴西利亞", "聖保羅", "brazil"),
    "GY": ("蓋亞那", "guyana"), "SR": ("蘇利南", "suriname"),
    "AU": ("澳洲", "雪梨", "堪培拉", "墨爾本", "australia"),
    "NZ": ("紐西蘭", "威靈頓", "new zealand"), "FJ": ("斐濟", "fiji"),
    "PG": ("巴布亞紐幾內亞", "papua new guinea"), "SB": ("索羅門", "solomon islands"),
    "VU": ("萬那杜", "vanuatu"), "TO": ("東加", "tonga"), "NR": ("諾魯", "nauru"),
    "KI": ("吉里巴斯", "kiribati"), "MH": ("馬紹爾", "marshall"),
    "PW": ("帛琉", "palau"), "FM": ("密克羅尼西亞", "micronesia"),
    "WS": ("薩摩亞", "samoa"), "TV": ("吐瓦魯", "tuvalu"),
    "TK": ("托克勞", "tokelau"), "CK": ("庫克群島", "cook islands"),
    "NU": ("紐埃", "niue"), "NC": ("新喀里多尼亞", "new caledonia"),
    "PF": ("法屬波里尼西亞", "french polynesia"),
}

# 來源媒體名 → 國家碼：地點欄給不出結論時的次要依據。
# 只收「媒體本身所在國」明確者。跨國通訊社（Reuters、AP、AFP、France 24）刻意不收：
# 它們的稿子可能出自任何分社，拿它當時區依據比不用更容易錯。
SOURCE_COUNTRIES: dict[str, str] = {
    "yonhap": "KR", "arirang": "KR", "sbs news": "KR", "sbs": "KR", "kbs": "KR",
    "jtbc": "KR", "joongang": "KR", "korea herald": "KR", "koreaherald": "KR",
    "asiatoday": "KR", "yna": "KR",
    "kyodo": "JP", "jiji": "JP", "nhk": "JP", "nikkei": "JP", "asahi": "JP",
    "yomiuri": "JP",
    "xinhua": "CN", "cctv": "CN", "global times": "CN", "peoples daily": "CN",
    "cgtn": "CN", "chinadaily": "CN", "china daily": "CN",
    "kcna": "KP", "nk news": "KP", "nknews": "KP",
    "ukrinform": "UA", "tass": "RU", "interfax": "RU", "ria": "RU",
    "anadolu": "TR", "trt": "TR", "cnn turk": "TR", "ntv": "TR", "turkish minute": "TR",
    "press tv": "IR", "irna": "IR", "tasnim": "IR", "mehr": "IR",
    "iran international": "IR", "iranwire": "IR",
    "al arabia": "SA", "arabian business": "SA", "saudia gazette": "SA",
    "dawn": "PK", "geo news": "PK", "ary news": "PK",
    "the hindu": "IN", "ndtv": "IN", "times of india": "IN",
    "prothom alo": "BD", "daily star": "BD", "bdnews": "BD",
    "bangkok post": "TH", "the nation": "TH", "tna": "TH",
    "jakarta post": "ID", "antaranews": "ID", "kompas": "ID", "detik": "ID",
    "manila bulletin": "PH", "inquirer": "PH", "gmanetwork": "PH", "philstar": "PH",
    "straitstimes": "SG", "channel newsasia": "SG", "cna": "SG", "bernama": "MY",
    "thestar": "MY", "malaymail": "MY",
    "vietnam news": "VN", "vneconomy": "VN", "vnexpress": "VN", "vtv": "LA",
    "phnom penh post": "KH", "khmer times": "KH", "irrawaddy": "MM",
    "kathmandu post": "NP", "kathmandu times": "NP", "setopati": "NP",
    "bbc": "GB", "guardian": "GB", "sky news": "GB", "telegraph": "GB",
    "independent": "GB", "times of london": "GB", "london evening": "GB",
    "radiocor": "IT", "ansa": "IT", "il post": "IT", "corriere": "IT",
    "le monde": "FR", "le figaro": "FR", "franceinfo": "FR", "liberation": "FR",
    "dw": "DE", "spiegel": "DE", "handelsblatt": "DE", "bild": "DE",
    "belganews": "BE", "de tijd": "BE", "de standaard": "BE",
    "rte": "IE", "irish times": "IE", "irishtimes": "IE", "irish examiner": "IE",
    "svt": "SE", "dn.se": "SE", "nrk": "NO", "ritzau": "DK", "yle": "FI",
    "mercopress": "UY", "buenos aires herald": "AR", "buenos aires times": "AR",
    "tn.com.ar": "AR", "clarin": "AR", "lanacion": "AR",
    "the rio times": "BR", "latam daily": "BR", "agencia brasil": "BR",
    "g1 globo": "BR", "folha": "BR", "estadao": "BR",
    "colombia one": "CO", "eltiempo": "CO", "latin times": "CL", "emol": "CL",
    "latercera": "CL", "peru21": "PE", "el comercio": "PE",
    "venezuela analysis": "VE", "elnacional": "VE",
    "pacnews": "FJ", "fiji times": "FJ", "fiji sun": "FJ",
    "rnz": "NZ", "nzherald": "NZ", "stuff.co.nz": "NZ", "odt.co.nz": "NZ",
    "abc australia": "AU", "smh.com.au": "AU", "the age": "AU",
    "australian broadcasting": "AU", "abf news": "AU", "news.com.au": "AU",
    "cbc": "CA", "globe and mail": "CA", "ctv": "CA", "cp24": "CA",
    "cnn": "US", "nbc": "US", "cbs": "US", "fox news": "US", "npr": "US",
    "new york times": "US", "wsj": "US", "wall street journal": "US",
    "bloomberg": "US", "politico": "US", "axios": "US", "usatoday": "US",
    "usa today": "US", "miami herald": "US",
    "new york post": "US", "the hill": "US", "business insider": "US",
    "egypt today": "EG", "ahram": "EG", "al ahram": "EG",
    "citizen digital": "KE", "daily nation": "KE",
    "sabc": "ZA", "news24": "ZA", "business tech": "ZA", "dailymaverick": "ZA",
    "new arab": "QA", "middle east eye": "QA", "al jazeera": "QA",
    "times of israel": "IL", "ynet": "IL", "jerusalem post": "IL",
    "haaretz": "IL", "israel national news": "IL", "the natal mercury": "ZA",
}


# ---------------------------------------------------------------- 解讀對照表


@dataclass(frozen=True)
class Reading:
    """一種「這個縮寫指的是哪個地區」的解讀。

    zone 是主要參考區（沒有地點線索時用它算當日偏移），zones 是同一解讀涵蓋的
    其他區（地點線索可以指到這裡面）。表裡刻意不含任何小時數：數值歸 tzdata。
    """
    label: str
    zone: str
    zones: tuple[str, ...] = ()

    def all_zones(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys((self.zone,) + self.zones))


_AU_EAST = ("Australia/Melbourne", "Australia/Hobart", "Australia/Brisbane",
            "Australia/Lindeman", "Antarctica/Macquarie")
_EET_ZONES = ("Europe/Bucharest", "Europe/Athens", "Europe/Sofia", "Europe/Helsinki",
              "Europe/Vilnius", "Europe/Riga", "Europe/Tallinn", "Europe/Chisinau",
              "Europe/Mariehamn", "Europe/Kaliningrad", "Asia/Beirut", "Asia/Nicosia",
              "Asia/Famagusta", "Asia/Gaza", "Africa/Cairo", "Africa/Tripoli")
_CET_ZONES = ("Europe/Paris", "Europe/Rome", "Europe/Madrid", "Europe/Amsterdam",
              "Europe/Brussels", "Europe/Vienna", "Europe/Prague", "Europe/Warsaw",
              "Europe/Budapest", "Europe/Stockholm", "Europe/Oslo", "Europe/Copenhagen",
              "Europe/Zurich", "Europe/Dublin", "Africa/Algiers", "Africa/Tunis",
              "Africa/Ceuta", "Arctic/Longyearbyen")
_US_EAST = ("America/Toronto", "America/Detroit", "America/Panama", "America/Jamaica",
            "America/Cancun", "America/Port-au-Prince", "America/Nassau",
            "America/Atikokan", "America/Grand_Turk", "America/Indiana/Indianapolis",
            "Atlantic/Bermuda")
_US_CENTRAL = ("America/Winnipeg", "America/Mexico_City", "America/Monterrey",
               "America/Merida", "America/Regina", "America/Swift_Current",
               "America/Belize", "America/Guatemala", "America/Tegucigalpa",
               "America/Managua", "America/Costa_Rica", "America/El_Salvador",
               "America/Menominee", "America/Indiana/Knox", "America/Bahia_Banderas",
               "America/Ojinaga", "America/Matamoros")
_US_MOUNTAIN = ("America/Edmonton", "America/Phoenix", "America/Boise", "America/Creston",
                "America/Dawson_Creek", "America/Fort_Nelson", "America/Mazatlan",
                "America/Hermosillo", "America/Chihuahua", "America/Cambridge_Bay",
                "America/Whitehorse", "America/Dawson", "America/Inuvik")
_US_PACIFIC = ("America/Vancouver", "America/Tijuana")
_NZ_ZONES = ("Antarctica/McMurdo",)

# 對照表寫成「清單」而不是「直排表」，是因為直排表寫重覆鍵時 Python 只留最後
# 一筆，等於在檔案裡埋一個看不出來的漏字洞；清單加建立期檢查會直接炸給你看。
# 舊表的 39 個縮寫全數保留（數值改由 tzdata 決定），另補本次點名者與本專案
# 分洲範圍會遇到的縮寫。
_READINGS_SRC: tuple[tuple[str, tuple[Reading, ...]], ...] = (
    # 東亞、東南亞、南亞
    ("KST", (Reading("朝鮮半島時間", "Asia/Seoul", ("Asia/Pyongyang",)),)),
    ("JST", (Reading("日本標準時間", "Asia/Tokyo"),)),
    ("ICT", (Reading("中南半島時間", "Asia/Bangkok",
                     ("Asia/Ho_Chi_Minh", "Asia/Phnom_Penh", "Asia/Vientiane")),)),
    ("MYT", (Reading("馬來西亞時間", "Asia/Kuala_Lumpur"),)),
    ("SGT", (Reading("新加坡標準時間", "Asia/Singapore"),)),
    ("BNT", (Reading("汶萊時間", "Asia/Brunei"),)),
    ("WIB", (Reading("印尼西部時間", "Asia/Jakarta", ("Asia/Pontianak",)),)),
    ("WITA", (Reading("印尼中部時間", "Asia/Makassar"),)),
    ("WIT", (Reading("印尼東部時間", "Asia/Jayapura"),)),
    ("PHT", (Reading("菲律賓時間", "Asia/Manila"),)),
    ("HKT", (Reading("香港時間", "Asia/Hong_Kong"),)),
    ("IST", (Reading("印度標準時間", "Asia/Kolkata"),
             Reading("以色列時間", "Asia/Jerusalem"),
             Reading("愛爾蘭時間", "Europe/Dublin"))),
    ("IDT", (Reading("以色列夏令時間", "Asia/Jerusalem"),)),
    ("NPT", (Reading("尼泊爾時間", "Asia/Kathmandu"),)),
    ("PKT", (Reading("巴基斯坦時間", "Asia/Karachi"),)),
    ("BST", (Reading("英國夏令時間", "Europe/London"),
             Reading("孟加拉標準時間", "Asia/Dhaka"),
             Reading("布干維爾時間", "Pacific/Bougainville"))),
    ("AFT", (Reading("阿富汗時間", "Asia/Kabul"),)),
    ("MVT", (Reading("馬爾地夫時間", "Indian/Maldives"),)),
    # 西亞與中東
    ("AST", (Reading("阿拉伯標準時間", "Asia/Riyadh",
                     ("Asia/Qatar", "Asia/Aden", "Asia/Bahrain")),
             Reading("大西洋標準時間", "America/Puerto_Rico",
                     ("America/Halifax", "America/Santo_Domingo", "America/Barbados",
                      "America/Blanc-Sablon", "America/Martinique", "Atlantic/Bermuda")))),
    ("GST", (Reading("海灣標準時間", "Asia/Dubai", ("Asia/Muscat",)),
             Reading("南喬治亞時間", "Atlantic/South_Georgia"))),
    ("GET", (Reading("格魯吉亞時間", "Asia/Tbilisi"),)),
    ("AMT", (Reading("亞美尼亞時間", "Asia/Yerevan"),
             Reading("巴西亞馬遜時間", "America/Manaus"))),
    ("ALMT", (Reading("中亞時間", "Asia/Almaty", ("Asia/Bishkek",)),)),
    ("KGT", (Reading("吉爾吉斯時間", "Asia/Bishkek"),)),
    ("UZT", (Reading("烏茲別克時間", "Asia/Tashkent"),)),
    ("TJT", (Reading("塔吉克時間", "Asia/Dushanbe"),)),
    ("TMT", (Reading("土庫曼時間", "Asia/Ashgabat"),)),
    # 歐洲、俄羅斯
    ("EET", (Reading("東歐時間", "Europe/Kyiv", _EET_ZONES),)),
    ("EEST", (Reading("東歐夏令時間", "Europe/Kyiv", _EET_ZONES),)),
    ("CET", (Reading("中歐時間", "Europe/Berlin", _CET_ZONES),)),
    ("CEST", (Reading("中歐夏令時間", "Europe/Berlin", _CET_ZONES),)),
    ("WET", (Reading("西歐時間", "Europe/Lisbon",
                     ("Atlantic/Canary", "Atlantic/Faroe", "Atlantic/Madeira")),)),
    ("WEST", (Reading("西歐夏令時間", "Europe/Lisbon",
                      ("Atlantic/Canary", "Atlantic/Faroe", "Atlantic/Madeira")),)),
    ("AZOT", (Reading("亞速爾時間", "Atlantic/Azores"),)),
    ("AZOST", (Reading("亞速爾夏令時間", "Atlantic/Azores"),)),
    ("MSK", (Reading("莫斯科時間", "Europe/Moscow",
                     ("Europe/Simferopol", "Europe/Volgograd", "Europe/Kirov")),)),
    ("FET", (Reading("加里寧格勒時間", "Europe/Kaliningrad"),)),
    ("SAMT", (Reading("薩馬拉時間", "Europe/Samara"),)),
    ("URCT", (Reading("葉卡捷琳堡時間", "Asia/Yekaterinburg"),)),
    ("OMST", (Reading("鄂木斯克時間", "Asia/Omsk"),)),
    ("NOVT", (Reading("新西伯利亞時間", "Asia/Novosibirsk"),)),
    ("IRKT", (Reading("伊爾庫茨克時間", "Asia/Irkutsk"),)),
    ("YAKT", (Reading("雅庫茨克時間", "Asia/Yakutsk"),)),
    ("VLAT", (Reading("海參崴時間", "Asia/Vladivostok"),)),
    ("MAGT", (Reading("馬加丹時間", "Asia/Magadan"),)),
    # 北美
    ("EST", (Reading("北美東部時間", "America/New_York", _US_EAST),)),
    ("EDT", (Reading("北美東部夏令時間", "America/New_York", _US_EAST),)),
    ("CST", (Reading("中國標準時間", "Asia/Shanghai", ("Asia/Taipei", "Asia/Macau")),
             Reading("北美中部時間", "America/Chicago", _US_CENTRAL),
             Reading("古巴標準時間", "America/Havana"))),
    ("CDT", (Reading("北美中部夏令時間", "America/Chicago", _US_CENTRAL),
             Reading("古巴夏令時間", "America/Havana"))),
    ("MST", (Reading("北美山地時間", "America/Denver", _US_MOUNTAIN),)),
    ("MDT", (Reading("北美山地夏令時間", "America/Denver", _US_MOUNTAIN),)),
    ("PST", (Reading("北美太平洋時間", "America/Los_Angeles", _US_PACIFIC),
             Reading("菲律賓時間", "Asia/Manila"))),
    ("PDT", (Reading("北美太平洋夏令時間", "America/Los_Angeles", _US_PACIFIC),)),
    ("AKST", (Reading("阿拉斯加時間", "America/Anchorage",
                      ("America/Juneau", "America/Nome", "America/Sitka",
                       "America/Yakutat", "America/Metlakatla")),)),
    ("AKDT", (Reading("阿拉斯加夏令時間", "America/Anchorage"),)),
    ("HST", (Reading("夏威夷標準時間", "Pacific/Honolulu", ("America/Adak",)),)),
    ("HDT", (Reading("阿留申夏令時間", "America/Adak"),)),
    # 中南美
    ("BRT", (Reading("巴西時間", "America/Sao_Paulo",
                     ("America/Belem", "America/Manaus", "America/Boa_Vista")),)),
    ("ART", (Reading("阿根廷時間", "America/Argentina/Buenos_Aires",
                     ("America/Argentina/Cordoba", "America/Argentina/Mendoza")),)),
    ("CLT", (Reading("智利時間", "America/Santiago"),)),
    ("CLST", (Reading("智利夏令時間", "America/Santiago"),)),
    ("COT", (Reading("哥倫比亞時間", "America/Bogota"),)),
    ("PET", (Reading("秘魯時間", "America/Lima"),)),
    ("VET", (Reading("委內瑞拉時間", "America/Caracas"),)),
    ("ECT", (Reading("厄瓜多時間", "America/Guayaquil"),)),
    ("BOT", (Reading("玻利維亞時間", "America/La_Paz"),)),
    ("PYT", (Reading("巴拉圭時間", "America/Asuncion"),)),
    ("SRT", (Reading("蘇利南時間", "America/Paramaribo"),)),
    ("GYT", (Reading("蓋亞那時間", "America/Guyana"),)),
    ("ACT", (Reading("巴西阿克里時間", "America/Rio_Branco", ("America/Porto_Velho",)),
             Reading("澳洲首都領地時間", "Australia/Sydney"))),
    ("GALT", (Reading("加拉巴哥時間", "Pacific/Galapagos"),)),
    ("EASST", (Reading("復活節島夏令時間", "Pacific/Easter"),)),
    # 非洲
    ("WAT", (Reading("西非時間", "Africa/Lagos",
                     ("Africa/Kinshasa", "Africa/Bangui", "Africa/Brazzaville",
                      "Africa/Douala", "Africa/Libreville", "Africa/Luanda")),)),
    ("CAT", (Reading("中非時間", "Africa/Maputo",
                     ("Africa/Khartoum", "Africa/Juba", "Africa/Kigali",
                      "Africa/Bujumbura", "Africa/Lusaka", "Africa/Blantyre",
                      "Africa/Harare", "Africa/Gaborone", "Africa/Windhoek")),)),
    ("EAT", (Reading("東非時間", "Africa/Nairobi",
                     ("Africa/Addis_Ababa", "Africa/Dar_es_Salaam", "Africa/Kampala",
                      "Africa/Djibouti", "Africa/Asmara", "Africa/Mogadishu",
                      "Indian/Antananarivo")),)),
    ("SAST", (Reading("南部非洲時間", "Africa/Johannesburg",
                      ("Africa/Maseru", "Africa/Mbabane")),)),
    # 大洋洲與太平洋
    ("AEST", (Reading("澳洲東部時間", "Australia/Sydney", _AU_EAST),)),
    ("AEDT", (Reading("澳洲東部夏令時間", "Australia/Sydney", _AU_EAST),)),
    ("ACST", (Reading("澳洲中部時間", "Australia/Adelaide",
                      ("Australia/Darwin", "Australia/Broken_Hill")),)),
    ("ACDT", (Reading("澳洲中部夏令時間", "Australia/Adelaide",
                      ("Australia/Broken_Hill",)),)),
    ("AWST", (Reading("澳洲西部時間", "Australia/Perth"),)),
    ("LHST", (Reading("豪勳爵島時間", "Australia/Lord_Howe"),)),
    ("NZST", (Reading("紐西蘭標準時間", "Pacific/Auckland", _NZ_ZONES),)),
    ("NZDT", (Reading("紐西蘭夏令時間", "Pacific/Auckland", _NZ_ZONES),)),
    ("PGT", (Reading("巴布亞紐幾內亞時間", "Pacific/Port_Moresby"),)),
    ("FJT", (Reading("斐濟時間", "Pacific/Fiji"),)),
    ("VUT", (Reading("萬那杜時間", "Pacific/Efate"),)),
    ("SBT", (Reading("索羅門群島時間", "Pacific/Guadalcanal"),)),
    ("NRT", (Reading("諾魯時間", "Pacific/Nauru"),)),
    ("MHT", (Reading("馬紹爾群島時間", "Pacific/Majuro"),)),
    ("PONT", (Reading("波納佩時間", "Pacific/Pohnpei"),)),
    ("CHUT", (Reading("楚克時間", "Pacific/Chuuk"),)),
    ("KOST", (Reading("科斯雷時間", "Pacific/Kosrae"),)),
    ("PWT", (Reading("帛琉時間", "Pacific/Palau"),)),
    ("THT", (Reading("塔希提時間", "Pacific/Tahiti"),)),
    ("MART", (Reading("馬克薩斯時間", "Pacific/Marquesas"),)),
    ("NUT", (Reading("紐埃時間", "Pacific/Niue"),)),
    ("TAHT", (Reading("庫克群島時間", "Pacific/Rarotonga"),)),
    ("PHOT", (Reading("鳳凰群島時間", "Pacific/Kanton"),)),
    ("TKT", (Reading("托克勞時間", "Pacific/Fakaofo"),)),
    ("CHAST", (Reading("查塔姆標準時間", "Pacific/Chatham"),)),
    ("CHADT", (Reading("查塔姆夏令時間", "Pacific/Chatham"),)),
    ("WSST", (Reading("薩摩亞標準時間", "Pacific/Apia"),)),
    ("WSDT", (Reading("薩摩亞夏令時間", "Pacific/Apia"),)),
    # 基準：GMT／UTC／Z 是絕對參考點，不隨地點或季節改變，
    # 所以這三個縮寫刻意不列任何地方區——否則地點寫倫敦時，
    # 7 月的「GMT」會被線索帶到 Europe/London 而換算成 +1，那就不再是 GMT 了。
    ("UTC", (Reading("世界協調時間", "Etc/UTC"),)),
    ("GMT", (Reading("格林威治標準時間", "Etc/GMT"),)),
    ("Z", (Reading("祖魯時間", "Etc/UTC"),)),
)


def _build_readings() -> dict[str, tuple[Reading, ...]]:
    out: dict[str, tuple[Reading, ...]] = {}
    for abbr, readings in _READINGS_SRC:
        if abbr in out:
            raise RuntimeError(f"時區對照表有重覆的縮寫鍵：{abbr}")
        if not abbr.isupper():
            raise RuntimeError(f"縮寫鍵應為大寫：{abbr}")
        out[abbr] = readings
    return out


ABBR_READINGS: dict[str, tuple[Reading, ...]] = _build_readings()


# ---------------------------------------------------------------- 偏移計算


def standard_offset_hours(zone: str, year: int = REFERENCE_YEAR) -> float | None:
    """該區的冬令偏移：取全年 12 個月的最小值，南北半球都成立。"""
    zi = zone_info(zone)
    if zi is None:
        return None
    offs = [zi.utcoffset(datetime(year, m, 15, 1, tzinfo=timezone.utc))
            for m in range(1, 13)]
    valid = [o for o in offs if o is not None]
    return min(valid).total_seconds() / 3600 if valid else None


def offset_hours_for(zone: str, when: datetime | date | None) -> float | None:
    """zone 在 when 當日的實際偏移小時；未給日期時退回冬令值。

    when 是來源自報的牆鐘時間（naive），必須先套上該區再取偏移：
    直接問「現在幾點」會用到錯誤季節的夏令狀態。
    """
    zi = zone_info(zone)
    if zi is None:
        return None
    if when is None:
        return standard_offset_hours(zone)
    if isinstance(when, date) and not isinstance(when, datetime):
        when = datetime(when.year, when.month, when.day, 12)
    localized = when.replace(tzinfo=zi) if when.tzinfo is None else when.astimezone(zi)
    off = localized.utcoffset()
    return off.total_seconds() / 3600 if off is not None else None


def abbr_in_use(zone: str, when: datetime | date | None) -> str | None:
    """該區在 when 當日實際顯示的縮寫；tzdata 已改用數字標籤時回傳 None。"""
    zi = zone_info(zone)
    if zi is None or when is None:
        return None
    if isinstance(when, date) and not isinstance(when, datetime):
        when = datetime(when.year, when.month, when.day, 12)
    if when.tzinfo is None:
        when = when.replace(tzinfo=zi)
    name = zi.tzname(when)
    return name if name and name[0].isalpha() else None


# ---------------------------------------------------------------- 線索比對


def _is_ascii_word(key: str) -> bool:
    return key.isascii()


def _hit(text: str, key: str) -> bool:
    """ASCII 詞要求字界，避免 ap 命中 japan、ft 命中 after 這類假線索；
    中文詞沒有字界可言，用子字串。"""
    if not key:
        return False
    if _is_ascii_word(key):
        return re.search(rf"(?<![a-z0-9]){re.escape(key)}(?![a-z0-9])", text) is not None
    return key in text


_PLACE_SPLIT = re.compile(r"[／/、,;，；]+")


def _evidence(place: str | None, source: str | None) -> list[tuple[str, str, str]]:
    """推出線索，回傳 [("zone"|"cc", 值, 說明)]，依可信度排序（地點優於來源）。

    地點欄常寫「首爾／邁阿密」這種多地名，第一個才是新聞主體，所以逐段嘗試、
    先命中先用，避免被附帶提到的城市帶走。
    """
    hits: list[tuple[str, str, str]] = []
    seen: set[tuple[str, str]] = set()

    def add(kind: str, value: str, why: str) -> None:
        if (kind, value) not in seen:
            seen.add((kind, value))
            hits.append((kind, value, why))

    text_place = (place or "").strip().lower()
    if text_place:
        for token in [t for t in _PLACE_SPLIT.split(text_place) if t]:
            for zone, keys in ZONE_PLACES.items():
                if any(_hit(token, k.lower()) for k in keys):
                    add("zone", zone, f"地點「{token}」→ {zone}")
            for cc, keys in COUNTRY_PLACES.items():
                if any(_hit(token, k.lower()) for k in keys):
                    add("cc", cc, f"地點「{token}」→ 國別 {cc}")
        # 整欄再掃一次：城市名內部含分隔符時仍要能命中
        for zone, keys in ZONE_PLACES.items():
            if any(_hit(text_place, k.lower()) for k in keys):
                add("zone", zone, "地點 → " + zone)

    text_src = (source or "").strip().lower()
    if text_src:
        for media, cc in SOURCE_COUNTRIES.items():
            if _hit(text_src, media.lower()):
                add("cc", cc, f"來源「{media}」→ 國別 {cc}")
    return hits


# ---------------------------------------------------------------- 主解析


@dataclass(frozen=True)
class ResolveResult:
    """一次解析的結果。呼叫端主要看 ok 與 offset_hours，其餘欄位供回報。"""
    abbr: str
    ok: bool
    offset_hours: float | None = None
    zone: str | None = None
    reading: str = ""
    # evidence 依線索定案／single-reading 單一解讀／agree 多解讀但當日偏移一致
    # ambiguous 無法判定／unknown 查無縮寫／no-abbr 沒有縮寫／no-tzdata 缺資料庫
    method: str = ""
    ambiguous: bool = False
    dst_assumed: bool = False   # 來源縮寫與該區當日實際縮寫不同（已按該日換算）
    date_assumed: bool = False  # 未給日期，改以冬令偏移代入
    actual_abbr: str = ""       # 該區當日實際顯示的縮寫，供回報時對照
    candidates: tuple = ()      # ((解讀標籤, zone, 當日偏移), ...)
    evidence: str = ""
    note: str = ""

    @property
    def reason(self) -> str:
        """失敗時的原因；成功時是補充說明，可直接印給人看。"""
        if self.ok:
            return self.note
        return self.note or self.describe()

    def describe(self) -> str:
        """給報告用的一行說明。"""
        if self.ok:
            flags = []
            if self.method == "evidence":
                flags.append("依地點線索")
            if self.dst_assumed:
                flags.append(f"該區當日實際標示 {self.actual_abbr}，已按當日日期換算")
            if self.date_assumed:
                flags.append("未給日期，以冬令偏移代入")
            base = f"{self.abbr} → {self.zone} {self.offset_hours:+g}h"
            return base + (f"（{'，'.join(flags)}）" if flags else "")
        if self.method == "ambiguous":
            opts = "；".join(f"{lab} {zone} {off:+g}h"
                             for lab, zone, off in self.candidates if off is not None)
            return f"{self.abbr} 無法判定，可能為：{opts}"
        if self.method == "unknown":
            return f"{self.abbr} 查無對應時區（tzdata 與對照表都沒有）"
        return f"{self.abbr}：{self.note or self.method}"


def candidate_readings(abbr: str, when=None) -> list[Reading]:
    """策展對照表的解讀，再並入 tzdata 掃描到但對照表未收的縮寫。"""
    key = (abbr or "").strip().upper()
    out = list(ABBR_READINGS.get(key, ()))
    year = getattr(when, "year", REFERENCE_YEAR)
    scanned = scan_index(year).get(key)
    if scanned:
        known = {z for r in out for z in r.all_zones()}
        extra = tuple(sorted(z for z in scanned if z not in known))
        if not out:
            # 對照表沒收：完全照 tzdata 的實際標籤建立解讀，偏移仍由 tzdata 給。
            out.append(Reading(f"tzdata 掃描（{key}）", extra[0], extra[1:8]))
        elif extra:
            # 對照表已收：掃描結果只補齊同一解讀的涵蓋區，不另開新解讀，
            # 否則同一縮寫會冒出半打並存的「解讀」，把歧義清單變成雜訊。
            first = out[0]
            out[0] = Reading(first.label, first.zone,
                             tuple(dict.fromkeys(first.zones + extra))[:20])
    return out


def resolve(abbr: str, when: datetime | date | None = None,
            place: str | None = None, source: str | None = None) -> ResolveResult:
    """解析時區縮寫。

    abbr   來源自報的縮寫（例：CST、AEST）
    when   該則新聞的日期時間，決定當日是否落在夏令；未給則以冬令偏移代入
    place  記錄層的地點欄，消歧的主要依據
    source 記錄層的來源欄，地點無結論時的次要依據
    """
    key = (abbr or "").strip().upper()
    if not key:
        return ResolveResult(abbr="", ok=False, method="no-abbr",
                             note="時間戳沒有時區縮寫")
    st = tzdata_status()
    if not st["available"]:
        return ResolveResult(abbr=key, ok=False, method="no-tzdata", note=st["error"])

    readings = candidate_readings(key, when)
    if not readings:
        return ResolveResult(abbr=key, ok=False, method="unknown",
                             note=f"tzdata 與對照表都查不到 {key}")

    all_zones = [z for r in readings for z in r.all_zones()]
    label_of: dict[str, str] = {}
    for r in readings:
        for z in r.all_zones():
            label_of.setdefault(z, r.label)
    date_assumed = when is None

    # 1. 線索：先試地名直接對應的區，再試國別對應到該國的解讀主要區
    for kind, value, why in _evidence(place, source):
        zone = None
        if kind == "zone" and value in all_zones:
            zone = value
        elif kind == "cc":
            for r in readings:
                if country_of(r.zone) == value and r.zone in all_zones:
                    zone = r.zone          # 該國的主要區，報出來才是人看得懂的地名
                    break
            if zone is None:
                zone = next((z for z in all_zones if country_of(z) == value), None)
        if zone is None:
            continue
        off = offset_hours_for(zone, when)
        if off is None:
            continue
        return _finish(ResolveResult(key, True, off, zone, label_of.get(zone, ""),
                                     method="evidence", evidence=why,
                                     candidates=_candidates(readings, when),
                                     date_assumed=date_assumed), when)

    # 2. 單解讀：沒有線索也要給出該區當日的偏移（含夏令）
    if len(readings) == 1:
        zone = readings[0].zone
        off = offset_hours_for(zone, when)
        if off is None:
            return ResolveResult(key, False, method="unknown",
                                 note=f"對照表指向的 {zone} 在本機時區資料庫查不到")
        return _finish(ResolveResult(key, True, off, zone, readings[0].label,
                                     method="single-reading",
                                     date_assumed=date_assumed), when)

    cands = _candidates(readings, when)
    offs = {o for _l, _z, o in cands if o is not None}

    # 3. 多解讀但該日偏移一致：選錯也沒有後果，不佔用警告清單
    if len(offs) == 1 and offs:
        lab, zone, off = cands[0]
        return _finish(ResolveResult(key, True, off, zone, lab, method="agree",
                                     candidates=cands,
                                     evidence="；".join(c[0] for c in cands),
                                     date_assumed=date_assumed), when)

    # 4. 真歧義：不猜，把候選帶回去讓建置端列進警告
    return ResolveResult(key, False, method="ambiguous", ambiguous=True,
                         candidates=cands,
                         note="多個地區共用此縮寫且無地點線索")


def _candidates(readings, when) -> tuple:
    return tuple((r.label, r.zone, offset_hours_for(r.zone, when)) for r in readings)


def _finish(res: ResolveResult, when) -> ResolveResult:
    """標記「來源縮寫 vs 該區當日實際縮寫」的落差。

    落差有兩種：來源沿用冬令標籤寫夏令日期（換算後仍正確），或該縮寫其實是
    另一區的慣用寫法。兩者數值都由 tzdata 負責，但都必須在建置輸出裡看得見，
    否則下一個讀到 news.json 的人無從知道這裡有假設。
    """
    if when is None or not res.ok or not res.zone:
        return res
    actual = abbr_in_use(res.zone, when)
    if not actual or actual == res.abbr:
        return res
    note = (f"{res.abbr} 不是 {res.zone} 在該日使用的縮寫（該日為 {actual}），"
            f"偏移已依當日日期換算")
    return ResolveResult(**{**res.__dict__, "dst_assumed": True,
                            "actual_abbr": actual, "note": note})


# ---------------------------------------------------------------- 自測與報告


def self_test() -> tuple[list[str], list[str]]:
    """確認對照表與線索表引用的區在本機 tzdata 真的存在。"""
    errors: list[str] = []
    warnings: list[str] = []
    st = tzdata_status()
    if not st["available"]:
        return [f"tzdata 不可用：{st['error']}"], warnings
    known = set(available_timezones())
    canon = canonical_zones()
    for zone in sorted({z for rs in ABBR_READINGS.values()
                        for r in rs for z in r.all_zones()}):
        if zone not in known:
            errors.append(f"對照表指向的區在本機 tzdata 不存在：{zone}")
        elif canon and zone not in canon and not zone.startswith("Etc/"):
            warnings.append(f"{zone} 不是 zone.tab 的正統代表區（仍可用，建議改主名）")
    for zone in sorted(ZONE_PLACES):
        if zone not in known:
            errors.append(f"線索表指向的區在本機 tzdata 不存在：{zone}")
    for zone, keys in ZONE_PLACES.items():
        for k in keys:
            if k != k.strip():
                warnings.append(f"線索詞前後有空白：{zone} → {k!r}")
            if k.isascii() and k.lower() != k:
                warnings.append(f"ASCII 線索詞應小寫：{zone} → {k!r}")
            if k.isascii() and len(k) < 4:
                warnings.append(f"ASCII 線索詞過短、容易誤命中：{zone} → {k!r}")
    for cc in COUNTRY_PLACES:
        if cc not in set(canon.values()):
            warnings.append(f"國碼 {cc} 在本機 zone.tab 沒有對應區")
    return errors, warnings


def _fmt(off: float | None) -> str:
    if off is None:
        return "—"
    return f"{'+' if off >= 0 else '-'}{abs(off):g}"


def _row(abbr: str, month: int, place: str | None = None) -> str:
    r = resolve(abbr, when=datetime(REFERENCE_YEAR, month, 15, 12), place=place)
    return _fmt(r.offset_hours) if r.ok else "無法判定"


def print_report() -> int:
    st = tzdata_status()
    print("tz_resolve 自測報告")
    if not st["available"]:
        print(f"✗ {st['error']}")
        print("  此時 resolve() 一律回報失敗，不會假裝是 UTC。")
        return 1
    print(f"  系統時區資料庫：{st['dir']}（{st['count']} 個區，"
          f"zone.tab 正統代表區 {len(canonical_zones())} 個）")
    print(f"  參考年份 {REFERENCE_YEAR}（未給日期時改用冬令偏移代入）")
    print(f"  Python tzdata 套件：不需要（走系統目錄）\n")

    errors, warnings = self_test()
    for w in warnings:
        print(f"  ⚠ {w}")
    for e in errors:
        print(f"  ✗ {e}")

    print(f"縮寫對照表（{len(ABBR_READINGS)} 個縮寫；小時數一律由 tzdata 依日期算出）\n")
    print(f"  {'縮寫':<6} {'1 月':>6} {'7 月':>6}  解讀與主要參考區")
    print("  " + "-" * 92)
    multi: list[str] = []
    for abbr in sorted(ABBR_READINGS):
        rs = ABBR_READINGS[abbr]
        if len(rs) > 1:
            multi.append(abbr)
        extra = len(rs[0].zones)
        labs = "、".join(r.label for r in rs)
        zones = "／".join(r.zone for r in rs)
        print(f"  {abbr:<6} {_row(abbr, 1):>6} {_row(abbr, 7):>6}  {labs}"
              f"\n{'':<21}{zones}{f'（同解讀另 {extra} 區）' if extra else ''}")

    print("\n歧義縮寫：無地點線索時的處理結果\n")
    for abbr in multi:
        for r in ABBR_READINGS[abbr]:
            print(f"  {abbr} {r.label:<14}{r.zone:<28}"
                  f"1 月 {_fmt(offset_hours_for(r.zone, datetime(REFERENCE_YEAR, 1, 15, 12)))}"
                  f"／7 月 "
                  f"{_fmt(offset_hours_for(r.zone, datetime(REFERENCE_YEAR, 7, 15, 12)))}")
        got = resolve(abbr, when=datetime(REFERENCE_YEAR, 1, 15, 12))
        print(f"      → {got.describe()}\n")

    print("同一縮寫依地點線索定案（實例）\n")
    for abbr, places in (("CST", ("北京", "上海", "芝加哥", "哈瓦那", "墨西哥市")),
                         ("IST", ("新德里", "耶路撒冷", "都柏林")),
                         ("BST", ("倫敦", "達卡")),
                         ("PST", ("洛杉磯", "馬尼拉")),
                         ("AST", ("利雅得", "聖胡安")),
                         ("GST", ("杜拜",)),
                         ("ACT", ("里約布蘭科", "堪培拉")),
                         ("AEST", ("雪梨", "布里斯本")),
                         ("CET", ("羅馬", "阿爾及爾市"))):
        for p in places:
            r = resolve(abbr, when=datetime(REFERENCE_YEAR, 1, 15, 12), place=p)
            print(f"  {abbr:<5}{p:<8}→ {r.describe()}")
    print()

    print("依日期換算夏令（同一區、不同月份）\n")
    for abbr, place in (("AEST", "雪梨"), ("AEDT", "雪梨"), ("CET", "羅馬"),
                        ("CEST", "羅馬"), ("EET", "基輔"), ("NZST", "威靈頓"),
                        ("CLT", "聖地牙哥"), ("AKST", "安克拉治"), ("MST", "丹佛"),
                        ("PST", "洛杉磯"), ("AZOT", "亞速爾")):
        print(f"  {abbr:<5}{place:<6}1 月 {_row(abbr, 1, place):>5}／7 月 "
              f"{_row(abbr, 7, place):>5}  "
              f"{resolve(abbr, when=datetime(REFERENCE_YEAR, 1, 15, 12), place=place).zone}")
    print()

    print("查不到與無縮寫（必須回報，不得當成 UTC）\n")
    for abbr in ("XYZ", "QQQ", "WAT", "PGT", "ALMT", "GET", "SAST", "FJT", ""):
        r = resolve(abbr or None, when=datetime(2026, 12, 16, 9), place="拉哥斯")
        print(f"  {(abbr or '（空）'):<5}→ {r.describe()}")

    print(f"\n自測：{'✗ ' + str(len(errors)) + ' 項錯誤' if errors else '✓ 對照表引用的區全部存在'}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(print_report())
