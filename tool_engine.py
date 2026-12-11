"""소장·반장용 무료 툴 엔진.

카톡·밴드 구인글을 붙여넣으면
  1) 공유용 구인 카드(텍스트)
  2) 출역 체크표
  3) 공수·노임 계산표
를 만든다. 여기에 '공개 게시 동의'를 체크하면 같은 공고가 근로자 검색에 바로 노출된다.
"""

from __future__ import annotations

import re
from datetime import date

import geo
import taxonomy

PHONE_RE = re.compile(r"01[016789][-\s.]?\d{3,4}[-\s.]?\d{4}")


def _pick_date(text: str, today: date | None = None) -> str:
    return taxonomy.kakao_date(text, today or taxonomy.today_kst())


def parse_recruit_text(text: str, today: date | None = None) -> dict:
    raw = (text or "").strip()
    flat = re.sub(r"\s+", " ", raw)

    work_date = _pick_date(flat, today)
    region = ""
    region_detail = ""
    hit = geo.match_region(flat)
    if hit:
        region = hit["name"]
        if hit.get("kind") in ("neighborhood", "station") and hit.get("alias"):
            region_detail = hit["alias"].replace("역", "")
        elif hit.get("kind") == "district" and " " in hit["name"]:
            region_detail = hit["name"].split()[-1].replace("구", "").replace("시", "")

    trade = taxonomy.detect_trade(flat)

    headcount = 1
    m = re.search(r"(\d{1,3})\s*(명|분|사람|인)\b", flat)
    if m:
        headcount = int(m.group(1))

    pay = None
    m = re.search(r"일당\s*([\d,]+)\s*(만)?\s*원?", flat)
    if m:
        value = int(m.group(1).replace(",", ""))
        pay = value * 10_000 if m.group(2) or value <= 100 else value
    if pay is None:
        m = re.search(r"(\d{1,3}(?:\.\d)?)\s*만\s*원", flat)
        if m:
            pay = int(float(m.group(1)) * 10_000)
    if pay is None:
        m = re.search(r"(\d{5,7})\s*원", flat)
        if m:
            pay = int(m.group(1))

    pay_type = "일급"
    if re.search(r"시급|시간당", flat):
        pay_type = "시급"

    start_time = ""
    m = re.search(r"(\d{1,2})\s*[:시]\s*(\d{2})?", flat)
    if m:
        hour = int(m.group(1))
        minute = m.group(2) or "00"
        if 0 <= hour <= 23:
            start_time = f"{hour:02d}:{minute}"

    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    meeting = ""
    for line in lines:
        if "집합" not in line and "모임" not in line:
            continue
        head, _, tail = line.partition("집합")
        if not _:
            head, _, tail = line.partition("모임")
        tail = tail.strip(" :,-")
        candidates = [tail.split("/")[0], head.split("/")[-1]]
        for chunk in candidates:
            tm = re.search(r"\d{1,2}\s*[:시]\s*\d{0,2}\s*(반)?\s*(까지|부터)?", chunk)
            if tm and len(chunk[tm.end():].strip(" :,-/")) >= 2:
                chunk = chunk[tm.end():]
            chunk = re.sub(r"\d{1,2}\s*[:시]\s*\d{0,2}\s*(반)?\s*(까지|부터)?", "", chunk)
            chunk = re.split(r"일당|현장|준비물|연락|010-|문의", chunk)[0]
            chunk = chunk.strip(" :,-/")
            if len(chunk) >= 2:
                meeting = chunk
                break
        break

    supplies = ""
    for line in lines:
        if "준비물" in line:
            supplies = line.split("준비물", 1)[1].strip(" :,-")
            break

    contact = ""
    m = PHONE_RE.search(flat)
    if m:
        contact = re.sub(r"[-\s.]", "-", m.group(0))

    company = ""
    for line in lines:
        if "현장" in line or "공구" in line:
            company = re.split(r"(현장|공구)\s*[:\-]?", line, maxsplit=1)[-1].strip(" :,-")
            company = re.split(r"연락|문의|전화|010-", company)[0].strip(" ,-/")
            break

    place = region_detail or (region.split()[-1] if region else "")
    title_bits = [place or region or "현장", taxonomy.trade_label(trade) if trade != "기타" else "", f"{headcount}명"]
    title = " ".join(b for b in title_bits if b).strip()

    hourly = None
    if pay:
        hourly = round(pay / 8) if pay_type == "일급" else pay

    minwage_ok = pay is None or (hourly is not None and hourly >= taxonomy.MIN_WAGE_2026)
    wage_name = taxonomy.TRADE_WAGE_NAME.get(trade, "보통인부")
    market = taxonomy.WAGE_TABLE.get(wage_name)

    missing = [label for label, value in [
        ("날짜", work_date), ("지역", region), ("일당", pay), ("연락처", contact),
    ] if not value]

    return {
        "raw": raw,
        "title": title,
        "work_date": work_date,
        "region": region,
        "region_detail": region_detail,
        "trade": trade,
        "trade_label": taxonomy.trade_label(trade) if trade != "기타" else "",
        "headcount": headcount,
        "pay": pay,
        "pay_type": pay_type,
        "hourly": hourly,
        "minwage_ok": minwage_ok,
        "start_time": start_time,
        "meeting": meeting,
        "supplies": supplies,
        "contact": contact,
        "company": company,
        "market_wage": market,
        "market_wage_name": wage_name,
        "missing": missing,
    }


def apply_overrides(p: dict, overrides: dict) -> dict:
    """툴 화면에서 고친 값을 파싱 결과에 덮어쓴다."""
    out = dict(p)
    for key in ["title", "region", "trade", "work_date", "headcount", "pay", "pay_type", "contact", "company"]:
        if key in overrides and overrides[key] not in (None, ""):
            out[key] = overrides[key]
    try:
        out["headcount"] = int(out.get("headcount") or 1)
    except (TypeError, ValueError):
        out["headcount"] = 1
    try:
        out["pay"] = int(str(out.get("pay")).replace(",", "")) if out.get("pay") else None
    except (TypeError, ValueError):
        out["pay"] = p.get("pay")
    if out.get("pay"):
        out["hourly"] = round(out["pay"] / 8) if out.get("pay_type", "일급") == "일급" else int(out["pay"])
        out["minwage_ok"] = out["hourly"] >= taxonomy.MIN_WAGE_2026
    out["trade_label"] = taxonomy.trade_label(out.get("trade") or "")
    out["market_wage_name"] = taxonomy.TRADE_WAGE_NAME.get(out.get("trade") or "기타", "보통인부")
    out["market_wage"] = taxonomy.WAGE_TABLE.get(out["market_wage_name"])
    return out


def fmt_date(iso_date: str) -> str:
    if not iso_date:
        return ""
    try:
        d = date.fromisoformat(iso_date)
    except ValueError:
        return iso_date
    return f"{d.month}/{d.day}({'월화수목금토일'[d.weekday()]})"


def build_card(p: dict, poster: str = "") -> str:
    head = f"[{p['region_detail'] or p['region'].split()[-1] if p['region'] else '현장'}] {p['trade_label'] or '일용'} {p['headcount']}명"
    lines = [head]
    if p["work_date"]:
        lines.append(f"· 날짜 {fmt_date(p['work_date'])}" + (f" {p['start_time']} 시작" if p["start_time"] else ""))
    if p["pay"]:
        unit = "일당" if p["pay_type"] == "일급" else "시급"
        lines.append(f"· {unit} {p['pay']:,}원" + (" (8시간 기준)" if p["pay_type"] == "일급" else ""))
    if p["meeting"]:
        lines.append(f"· 집합 {p['meeting']}")
    if p["supplies"]:
        lines.append(f"· 준비물 {p['supplies']}")
    if p["work_date"] or p["region"]:
        pass
    if p["pay"] and p.get("pay_type") == "일급":
        t = daily_tax(p["pay"])
        if t["total_tax"]:
            lines.append(f"· 세후 {t['net']:,}원 (소득세·지방세 {t['total_tax']:,}원)")
    if p["contact"]:
        lines.append(f"· 문의 {p['contact']}")
    if poster:
        lines.append(f"· 올린 곳 {poster}")
    lines.append("")
    lines.append("출처: 크루패스에서 만든 카드")
    return "\n".join(lines)


def checklist_rows(p: dict) -> list[dict]:
    n = max(int(p.get("headcount") or 1), 1)
    return [
        {"no": i + 1, "name": "", "phone": "", "attended": "☐", "hours": "", "sign": ""}
        for i in range(n)
    ]


def payroll(p: dict, crew: list[dict] | None = None) -> dict:
    pay = int(p.get("pay") or 0)
    headcount = int(p.get("headcount") or 1)
    rows = []
    total_man = 0.0
    total_pay = 0
    crew = crew or [{"name": "", "gongsu": 1.0} for _ in range(headcount)]
    for i, person in enumerate(crew, start=1):
        gongsu = float(person.get("gongsu", 1.0) or 0)
        amount = int(round(pay * gongsu))
        total_man += gongsu
        total_pay += amount
        rows.append({"no": i, "name": person.get("name", ""), "gongsu": gongsu, "amount": amount})
    market = int(p.get("market_wage") or 0)
    total_income_tax = total_local_tax = total_net = 0
    for row in rows:
        t = daily_tax(round(pay * row["gongsu"]))
        row["income_tax"] = t["income_tax"]
        row["local_tax"] = t["local_tax"]
        row["net"] = t["net"]
        total_income_tax += t["income_tax"]
        total_local_tax += t["local_tax"]
        total_net += t["net"]
    day_tax = daily_tax(pay)
    return {
        "rows": rows,
        "tax": day_tax,
        "total_income_tax": total_income_tax,
        "total_local_tax": total_local_tax,
        "total_net": total_net,
        "total_gongsu": round(total_man, 2),
        "total_pay": total_pay,
        "per_day": pay,
        "headcount": headcount,
        "market_wage": market,
        "market_wage_name": p.get("market_wage_name", ""),
        "market_diff": (pay - market) if (market and pay) else None,
        "market_pct": round(pay / market * 100) if (market and pay) else None,
        "minwage_hourly": taxonomy.MIN_WAGE_2026,
        "minwage_day": taxonomy.MIN_DAILY_8H,
        "minwage_ok": p.get("minwage_ok", True),
    }


# ---------------------------------------------------------------------------
# 일용근로소득 세후 실수령액 (소득세법 제47조·제59조, 소액부징수)
# ---------------------------------------------------------------------------

DAILY_DEDUCTION = 150_000      # 일용근로소득공제 (1일 15만원)
DAILY_TAX_RATE = 0.06          # 기본세율 6%
EARNED_TAX_CREDIT = 0.55       # 근로소득세액공제 55%
LOCAL_TAX_RATE = 0.10          # 지방소득세 = 소득세의 10%
SMALL_AMOUNT = 1_000           # 1,000원 미만 소득세는 징수하지 않음


def daily_tax(day_pay: int | None) -> dict:
    """일당 → {taxable, income_tax, local_tax, net, rate}.

    일용근로소득은 (일급 - 15만원) × 6% × 45%(근로소득세액공제 55% 반영)를
    1,000원 단위로 절사하고, 1,000원 미만이면 소득세를 떼지 않는다.
    지방소득세는 소득세의 10%다.
    """
    pay = int(day_pay or 0)
    taxable = max(0, pay - DAILY_DEDUCTION)
    gross = taxable * DAILY_TAX_RATE
    income_tax = int(gross * (1 - EARNED_TAX_CREDIT)) // SMALL_AMOUNT * SMALL_AMOUNT
    if income_tax < SMALL_AMOUNT:
        income_tax = 0
    local_tax = int(income_tax * LOCAL_TAX_RATE)
    net = pay - income_tax - local_tax
    rate = round((income_tax + local_tax) / pay * 100, 2) if pay else 0.0
    return {
        "day_pay": pay,
        "taxable": taxable,
        "income_tax": income_tax,
        "local_tax": local_tax,
        "total_tax": income_tax + local_tax,
        "net": net,
        "rate": rate,
        "deduction": DAILY_DEDUCTION,
    }


def receipt_text(p: dict, crew: list[dict] | None = None) -> str:
    """현장에서 바로 붙여넣을 수 있는 일용 노임 지급 명세서(텍스트)."""
    pr = payroll(p, crew)
    tax = daily_tax(pr["per_day"])
    lines = [f"[일용 노임 지급 명세] {fmt_date(p.get('work_date', ''))} {p.get('region') or ''} {p.get('trade_label') or '일용'}".strip()]
    if p.get("company"):
        lines.append(f"현장: {p['company']}")
    lines.append("")
    lines.append("번호 | 이름 | 공수 | 일당 | 지급액(세전) | 소득세 | 지방소득세 | 실수령")
    for row in pr["rows"]:
        t = daily_tax(round(pr["per_day"] * row["gongsu"]))
        lines.append(f"{row['no']} | {row.get('name') or ''} | {row['gongsu']} | {pr['per_day']:,} | "
                     f"{row['amount']:,} | {t['income_tax']:,} | {t['local_tax']:,} | {t['net']:,}")
    lines.append("")
    lines.append(f"합계: {len(pr['rows'])}명 / {pr['total_gongsu']}공수 / 세전 {pr['total_pay']:,}원")
    lines.append(f"세후 예상: {pr['total_net']:,}원 (소득세 {pr['total_income_tax']:,} + 지방소득세 {pr['total_local_tax']:,})")
    lines.append("")
    lines.append("* 일용근로소득: (일급-15만원)×6%×45%, 1,000원 미만 절사 · 지방소득세 10%")
    lines.append("* 예상 금액입니다. 실제 공제는 신고 내용에 따라 달라질 수 있습니다.")
    return "\n".join(lines)


def to_inbound(p: dict, form: dict | None = None) -> dict:
    """툴 결과 → 게시용 레코드. 등록자가 고친 값이 있으면 그것을 우선한다."""
    form = form or {}

    def pick(key, default):
        v = form.get(key)
        return v if v not in (None, "") else default

    pay = pick("pay", p.get("pay"))
    try:
        pay = int(str(pay).replace(",", "").replace("원", "")) if pay else None
    except ValueError:
        pay = p.get("pay")
    headcount = pick("headcount", p.get("headcount"))
    try:
        headcount = int(headcount) if headcount else p.get("headcount")
    except (TypeError, ValueError):
        headcount = p.get("headcount")

    return {
        "title": pick("title", p.get("title")) or "현장 인력 모집",
        "region": pick("region", p.get("region")) or "",
        "trade": pick("trade", p.get("trade")) or "기타",
        "work_date": pick("work_date", p.get("work_date")) or "",
        "headcount": headcount,
        "pay": pay,
        "pay_type": pick("pay_type", p.get("pay_type")) or "일급",
        "contact": pick("contact", p.get("contact")) or "",
        "company": form.get("company") or p.get("company") or "",
        "note": form.get("note") or "",
        "meeting": p.get("meeting") or "",
        "supplies": p.get("supplies") or "",
        "filled": 0,
    }
