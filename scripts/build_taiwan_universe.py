"""Build the embedded universe from locally saved official TWSE/TPEx JSON.

This is a maintenance tool, never imported by the app. It makes no network calls.
"""
import argparse
from collections import Counter
from datetime import date
import json
import math
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]
SOURCES = {
    "上市行情": "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL",
    "上市公司": "https://openapi.twse.com.tw/v1/opendata/t187ap03_L",
    "上櫃行情": "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes",
    "上櫃公司": "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O",
}
INDUSTRIES = dict(zip(
    ("01", "02", "03", "04", "05", "06", "07", "08", "09", "10", "11", "12", "13", "14", "15", "16", "17", "18", "19", "20", "21", "22", "23", "24", "25", "26", "27", "28", "29", "30", "31", "32", "33", "34", "35", "36", "37", "38"),
    ("水泥", "食品", "塑化", "紡織", "電機機械", "電器電纜", "化學", "玻璃陶瓷", "造紙", "鋼鐵", "橡膠", "汽車", "電子", "建材營造", "航運", "觀光餐旅", "金融", "貿易百貨", "綜合", "其他", "化學", "生技醫療", "油電燃氣", "半導體", "電腦週邊", "光電", "通信網路", "電子零組件", "電子通路", "資訊服務", "其他電子", "文化創意", "農業科技", "電子商務", "綠能環保", "數位雲端", "運動休閒", "居家生活"),
))


def number(value):
    try:
        result = float(str(value).replace(",", "").strip())
        return result if math.isfinite(result) and result > 0 else None
    except (ValueError, TypeError):
        return None


def iso(value):
    value = str(value).replace("/", "").replace("-", "")
    year = int(value[:-4]) + (1911 if len(value) == 7 else 0)
    return date(year, int(value[-4:-2]), int(value[-2:])).isoformat()


def build(raw, old_reference):
    read = lambda path: json.loads(path.read_text(encoding="utf-8-sig"))
    import sys
    sys.path.insert(0, str(ROOT))
    # Import only for the stable identifiers and the old, explicitly synthetic baskets.
    from market import EXPANDED_INSTRUMENTS
    existing = {s.code: s for s in EXPANDED_INSTRUMENTS}
    companies, quotes, dates = {}, {}, {}
    for exchange, prefix in (("上市", "twse"), ("上櫃", "tpex")):
        for row in read(raw / f"{prefix}_companies.json"):
            code = row.get("公司代號", row.get("SecuritiesCompanyCode"))
            companies[code] = {
                "name": row.get("公司簡稱", row.get("CompanyAbbreviation")),
                "sector": INDUSTRIES.get(row.get("產業別", row.get("SecuritiesIndustryCode")), "其他"),
                "exchange": exchange,
            }
        rows = read(raw / f"{prefix}_quotes.json")
        dates[exchange] = max(iso(r["Date"]) for r in rows)
        for row in rows:
            code = row.get("Code", row.get("SecuritiesCompanyCode"))
            if code in companies or code.startswith("00") or re.fullmatch(r"[1-9]\d{3}[A-Z]?|91\d{4}", code):
                quotes[code] = {
                    "name": row.get("Name", row.get("CompanyName")),
                    "exchange": exchange, "price_asof": iso(row["Date"]),
                    "close": number(row.get("ClosingPrice", row.get("Close"))),
                    "reference": number(row.get("NextReferencePrice")),
                    "volume": number(row.get("TradeVolume", row.get("TradingShares"))) or 0,
                    "source": SOURCES[f"{exchange}行情"],
                }
    weights = read(old_reference / "parsed_weights.json")
    old_prices = {}
    for i, offset in ((0, 8), (1, 2)):
        saved = read(old_reference / f"close_20261102_{i}.json")
        for table in saved["tables"]:
            for row in table.get("data", []):
                if len(row) > offset and number(row[offset]) and str(row[0]) in companies:
                    old_prices[str(row[0])] = number(row[offset])
    daytrade = read(raw / "twse_daytrade.json")
    eligible = {r["Code"] for r in daytrade if not r.get("Suspension")}
    daytrade_date = max(iso(r["Date"]) for r in daytrade)
    rows, excluded = [], []
    next_id = max(int(s.symbol[2:]) for s in existing.values()) + 1
    for code in sorted(companies.keys() | quotes.keys()):
        quote, company, old = quotes.get(code, {}), companies.get(code, {}), existing.get(code)
        name = quote.get("name") or company["name"]
        if "\ufffd" in name:
            raise ValueError(f"Invalid Unicode in {code}")
        is_etf = code.startswith("00")
        if is_etf and name.startswith("期"):
            excluded.append({"code": code, "name": name, "reason": "期貨型 ETF 暫不納入"})
            continue
        exchange = quote.get("exchange", company.get("exchange"))
        price = quote.get("close") or quote.get("reference")
        basis = "官方收盤" if quote.get("close") else "官方次日參考價" if price else "無有效行情"
        asof = quote.get("price_asof", dates[exchange])
        if price is None and code in old_prices:
            price, asof, basis = old_prices[code], "2026-11-02", "歷史官方收盤（本期無有效價）"
        currency = "USD" if re.search(r"\+(?:櫃)?U$", name) else "CNY" if name.endswith("+R") else "TWD"
        tradable = price is not None and currency == "TWD"
        active = is_etf and (name.startswith("主動") or code.endswith(("A", "D")))
        treasury = is_etf and ("美債" in name or "美國公債" in name or "美國政府" in name)
        bond = is_etf and (code.endswith(("B", "D")) or treasury)
        kind = "美債ETF" if treasury else "債券ETF" if bond else "股票ETF" if is_etf else "股票"
        if is_etf:
            sector = "美債ETF" if treasury else "債券ETF" if bond else "ETF"
            volatility = 0.25 if bond else 0.5
            if code.endswith(("L", "R")):
                volatility *= 2
            tag = "主動式ETF" if active else kind
        else:
            sector = company.get("sector", old.sector if old else "其他")
            volatility = old.volatility if old else 1.5
            tag = old.tag if old else "一般"
        symbol = old.symbol if old else f"AF{next_id}"
        next_id += old is None
        weight = weights.get(code, {}).get("weight", 0) if exchange == "上市" and not is_etf and re.fullmatch(r"\d{4}", code) else 0
        rows.append({
            "symbol": symbol, "code": code, "name": name, "exchange": exchange,
            "sector": sector, "initial_price": price or 1.0, "volatility": volatility,
            "liquidity": old.liquidity if old else 1.0, "tag": tag,
            "taiwan_weight_pct": weight, "asset_type": "ETF" if is_etf else "股票",
            "fund_type": kind if is_etf else "", "active_fund": active,
            "price_asof": asof, "price_basis": basis, "price_source": quote.get("source", SOURCES[f"{exchange}公司"]),
            "tradable": tradable, "currency": currency,
            "day_trade_verified": exchange == "上市" and code in eligible,
            "day_trade_asof": daytrade_date if exchange == "上市" else "",
            "day_trade_source": "https://openapi.twse.com.tw/v1/exchangeReport/TWTB4U" if exchange == "上市" else "",
        })
    # Preserve AF01 as the initial observation; ordinary markets precede basket ETFs.
    rows.sort(key=lambda r: int(r["symbol"][2:]))
    assert len({r["code"] for r in rows}) == len(rows)
    assert set(companies) <= {r["code"] for r in rows}
    index = read(raw / "twse_index.json")[-1]
    result = {
        "schema": 1, "built_on": "2026-11-26", "quote_dates": dates,
        "baseline_date": max(dates.values()), "index_asof": iso(index["Date"]),
        "index_close": number(index["ClosingIndex"]), "sources": SOURCES,
        "weight_asof": "2026-10-30", "day_trade_asof": daytrade_date,
        "scope": "台灣上市、上櫃股票（含特別股、TDR）與 ETF；不含興櫃、權證、ETN、REIT、期貨及期貨型 ETF。",
        "pricing": "每檔保留實際快照日期；無成交時使用官方參考價或明示歷史收盤。完全無有效價格者只列名，不開放模擬交易。ETF 為獨立離線價格模型，不宣稱重現真實成分股、淨值或配息。上櫃當沖資格未在本次核對，不套用當沖稅率優惠。",
        "excluded": excluded, "instruments": rows,
        "counts": dict(Counter(r["asset_type"] for r in rows)),
    }
    target = ROOT / "data" / "taiwan_universe.json"
    target.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"total": len(rows), **result["counts"], "fund_types": dict(Counter(r["fund_type"] for r in rows if r["asset_type"] == "ETF")), "active_etfs": sum(r["active_fund"] for r in rows), "unpriced": [r["code"] for r in rows if not r["tradable"]], "quote_dates": dates, "excluded_futures_etfs": len(excluded)}, ensure_ascii=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw-dir", type=Path, required=True)
    parser.add_argument("--old-reference-dir", type=Path, required=True)
    args = parser.parse_args()
    build(args.raw_dir, args.old_reference_dir)
