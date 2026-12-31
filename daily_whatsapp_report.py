import json
import os
import re
import tempfile
from collections import defaultdict
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import requests
from fpdf import FPDF


MONTHS_DE = {
    1: "Januar",
    2: "Februar",
    3: "März",
    4: "April",
    5: "Mai",
    6: "Juni",
    7: "Juli",
    8: "August",
    9: "September",
    10: "Oktober",
    11: "November",
    12: "Dezember",
}

DEFAULT_ALLOWED_CITIES: list[str] = [
    "Salzburg",
    "Wien",
    "Kärnten",
    "Saalfelden",
]


def get_env(name: str, required: bool = True) -> str:
  val = os.environ.get(name, "").strip()
  if required and not val:
    raise RuntimeError(f"المتغير البيئي {name} مفقود أو فارغ.")
  return val


def parse_allowed_cities() -> set[str]:
  raw = get_env("REPORT_CITIES", required=False)
  if raw:
    parts = re.split(r"[,،;\n]+", raw)
    return {p.strip().lower() for p in parts if p.strip()}
  return {c.strip().lower() for c in DEFAULT_ALLOWED_CITIES if c.strip()}


def parse_recipients(raw: str) -> list[str]:
  parts = re.split(r"[,،\n;]+", raw or "")
  numbers: list[str] = []
  for p in parts:
    cleaned = re.sub(r"[^\d]", "", p.strip())
    if cleaned:
      numbers.append(cleaned)
  if not numbers:
    raise RuntimeError("لم يتم تحديد أي رقم صالح في MANAGER_WHATSAPP.")
  return numbers


def to_float(val) -> float:
  if val is None:
    return 0.0
  s = str(val).strip()
  if not s or s.lower() in ("nan", "none", "-", "null"):
    return 0.0
  try:
    return float(s.replace(",", "."))
  except ValueError:
    return 0.0


def clean_str(val) -> str:
  if val is None:
    return ""
  s = str(val).strip()
  if not s or s.lower() in ("nan", "none", "null", "-"):
    return ""
  return s


def parse_time_diff_hours(start_val, end_val) -> tuple[float, bool]:
  s_str = clean_str(start_val)
  e_str = clean_str(end_val)
  has_s = bool(s_str)
  has_e = bool(e_str)

  if not has_s and not has_e:
    return 0.0, False
  if has_s != has_e:
    return 0.0, True

  for fmt in ("%H:%M", "%H.%M", "%H"):
    try:
      t1 = datetime.strptime(s_str.replace(".", ":"), fmt)
      t2 = datetime.strptime(e_str.replace(".", ":"), fmt)
      if t2 < t1:
        t2 += timedelta(days=1)
      diff = (t2 - t1).total_seconds() / 3600.0
      if diff <= 0:
        return 0.0, True
      return diff, False
    except ValueError:
      continue
  return 0.0, True


def parse_content_rows(raw_content) -> list[dict]:
  if not raw_content:
    return []
  parsed = json.loads(raw_content) if isinstance(raw_content, str) else raw_content
  if isinstance(parsed, list):
    return [r for r in parsed if isinstance(r, dict)]
  if isinstance(parsed, dict):
    keys = list(parsed.keys())
    max_len = max(
        (len(v) for v in parsed.values() if isinstance(v, list)), default=0
    )
    out = []
    for i in range(max_len):
      item = {}
      for k in keys:
        vals = parsed.get(k)
        if isinstance(vals, list) and i < len(vals):
          item[k] = vals[i]
      out.append(item)
    return out
  return []


def supabase_get(url: str, key: str, table: str, params: dict) -> list[dict]:
  endpoint = f"{url.rstrip('/')}/rest/v1/{table}"
  headers = {
      "apikey": key,
      "Authorization": f"Bearer {key}",
      "Accept": "application/json",
  }
  resp = requests.get(endpoint, headers=headers, params=params, timeout=30)
  if not resp.ok:
    raise RuntimeError(
        f"فشل قراءة {table} (HTTP {resp.status_code}): {resp.text}"
    )
  data = resp.json()
  return data if isinstance(data, list) else []


def safe_supabase_get(
    url: str, key: str, table: str, params: dict
) -> list[dict]:
  try:
    return supabase_get(url, key, table, params)
  except Exception as exc:
    print(f"تنبيه أثناء قراءة {table}: {exc}")
    return []


def build_place_to_city_map(url: str, key: str) -> dict[str, str]:
  place_city: dict[str, str] = {}
  for tbl in ("city_places", "places_cities", "cities_places", "ort_stadt"):
    rows = safe_supabase_get(url, key, tbl, {"select": "*"})
    for r in rows:
      city = clean_str(
          r.get("city") or r.get("stadt") or r.get("city_name")
      )
      place = clean_str(
          r.get("place")
          or r.get("ort")
          or r.get("place_name")
          or r.get("name")
      )
      if city and place:
        place_city[place.lower()] = city
  return place_city


def build_emp_info_maps(url: str, key: str) -> tuple[dict[str, str], set[str]]:
  emp_city: dict[str, str] = {}
  former_emps: set[str] = set()
  for tbl in ("employees", "mitarbeiter", "emp_cities", "employee_cities"):
    rows = safe_supabase_get(url, key, tbl, {"select": "*"})
    for r in rows:
      emp = clean_str(
          r.get("emp")
          or r.get("emp_name")
          or r.get("name")
          or r.get("mitarbeiter")
      )
      city = clean_str(
          r.get("city") or r.get("stadt") or r.get("city_name")
      )
      status = clean_str(r.get("status")).lower()
      if emp and city:
        emp_city[emp.lower()] = city
      if emp and status in ("ehemalig", "former", "inactive"):
        former_emps.add(emp.lower())
  return emp_city, former_emps


def fetch_max_hours_map(
    url: str, key: str, month_de: str, year_int: int
) -> dict[str, float]:
  rows = safe_supabase_get(
      url,
      key,
      "employee_monthly_hours",
      {
          "month": f"eq.{month_de}",
          "year": f"eq.{year_int}",
          "select": "emp_name,max_hours",
      },
  )
  limits: dict[str, float] = {}
  for r in rows:
    name = clean_str(r.get("emp_name"))
    val = to_float(r.get("max_hours"))
    if name and val > 0:
      limits[name] = val
  return limits


def collect_month_records(
    url: str, key: str, table: str, month_de: str, year_int: int
) -> list[tuple[str, dict]]:
  rows = safe_supabase_get(
      url,
      key,
      table,
      {
          "month": f"eq.{month_de}",
          "year": f"eq.{year_int}",
          "select": "emp,content",
      },
  )
  collected: list[tuple[str, dict]] = []
  for row in rows:
    emp = clean_str(row.get("emp"))
    if not emp:
      continue
    for rec in parse_content_rows(row.get("content")):
      day_str = clean_str(rec.get("Datum")).split(".")[0].strip()
      if day_str.isdigit():
        rec["_day"] = int(day_str)
        collected.append((emp, rec))
  return collected


def build_report_data(yesterday_dt: datetime, allowed_cities: set[str]) -> dict:
  url = get_env("SUPABASE_URL")
  key = get_env("SUPABASE_KEY")

  y_day = yesterday_dt.day
  y_month_int = yesterday_dt.month
  y_year = yesterday_dt.year
  y_month_de = MONTHS_DE[y_month_int]
  y_date_str = yesterday_dt.strftime("%d.%m.%Y")

  daily_month_recs = collect_month_records(
      url, key, "daily_hours", y_month_de, y_year
  )
  trains_month_recs = collect_month_records(
      url, key, "trains_data", y_month_de, y_year
  )
  max_hours_map = fetch_max_hours_map(url, key, y_month_de, y_year)
  place_to_city = build_place_to_city_map(url, key)
  emp_to_city, former_emps = build_emp_info_maps(url, key)

  def is_city_allowed(city_name: str) -> bool:
    if not allowed_cities:
      return True
    return clean_str(city_name).lower() in allowed_cities

  def get_emp_city(emp_name: str) -> str:
    return emp_to_city.get(clean_str(emp_name).lower(), "")

  def is_former_emp(emp_name: str) -> bool:
    return clean_str(emp_name).lower() in former_emps

  allowed_emps: set[str] = set()

  prev_month_recs_daily: list[tuple[str, dict]] = []
  prev_month_recs_trains: list[tuple[str, dict]] = []
  if y_day <= 14:
    first_of_y_month = yesterday_dt.replace(day=1)
    prev_month_last_day = first_of_y_month - timedelta(days=1)
    pm_de = MONTHS_DE[prev_month_last_day.month]
    pm_year = prev_month_last_day.year
    prev_month_recs_daily = collect_month_records(
        url, key, "daily_hours", pm_de, pm_year
    )
    prev_month_recs_trains = collect_month_records(
        url, key, "trains_data", pm_de, pm_year
    )

  emp_y_daily = defaultdict(float)
  emp_y_trains = defaultdict(float)
  emp_m_daily = defaultdict(float)
  emp_m_trains = defaultdict(float)

  place_y_hours = defaultdict(float)
  city_y_hours = defaultdict(float)

  y_trains_count = 0
  y_trains_hours = 0.0

  incomplete_issues: list[str] = []
  anomalies: list[str] = []

  for emp, rec in daily_month_recs:
    if is_former_emp(emp):
      continue

    d_num = rec["_day"]
    is_yesterday = d_num == y_day

    row_total_allowed = 0.0
    has_any_slot = False
    emp_base_city = get_emp_city(emp)

    for slot in range(1, 5):
      ort = clean_str(rec.get(f"Ort {slot}"))
      b_val = rec.get(f"Beginn {slot}")
      e_val = rec.get(f"Ende {slot}")
      p_raw = clean_str(rec.get(f"Pause {slot}"))

      slot_hrs, time_err = parse_time_diff_hours(b_val, e_val)
      pause_hrs = to_float(p_raw)
      net_slot = (
          max(0.0, round(slot_hrs - pause_hrs, 2)) if slot_hrs > 0 else 0.0
      )

      has_b = bool(clean_str(b_val))
      has_e = bool(clean_str(e_val))
      has_p = bool(p_raw)

      if ort or has_b or has_e or has_p:
        has_any_slot = True

      place_label = ort if ort else "Ort nicht angegeben"
      mapped_city = (
          place_to_city.get(place_label.lower())
          or emp_base_city
          or "Nicht angegeben"
      )

      if not is_city_allowed(mapped_city):
        continue

      allowed_emps.add(emp)

      if is_yesterday:
        if time_err:
          incomplete_issues.append(
              f"{emp} (Täglich/Block {slot}): Fehler bei Beginn/Ende"
          )
        if (has_b or has_e) and not ort:
          incomplete_issues.append(
              f"{emp} (Täglich/Block {slot}): Stunden ohne Ort/Hotel"
          )
        if ort and not (has_b and has_e):
          incomplete_issues.append(
              f"{emp} (Täglich/Block {slot}): '{ort}' ohne Beginn/Ende"
          )
        if has_p and not (has_b and has_e):
          incomplete_issues.append(
              f"{emp} (Täglich/Block {slot}): Pause ohne Zeiten"
          )

        if net_slot > 0:
          place_y_hours[place_label] = round(
              place_y_hours[place_label] + net_slot, 2
          )
          city_y_hours[mapped_city] = round(
              city_y_hours[mapped_city] + net_slot, 2
          )

      row_total_allowed += net_slot

    fallback_total = to_float(rec.get("Gesamtstunden"))
    emp_city_fallback = emp_base_city or "Nicht angegeben"
    if (
        not has_any_slot
        and fallback_total > 0
        and is_city_allowed(emp_city_fallback)
    ):
      allowed_emps.add(emp)
      row_total_allowed = round(fallback_total, 2)
      if is_yesterday:
        place_y_hours["Ort nicht angegeben"] = round(
            place_y_hours["Ort nicht angegeben"] + fallback_total, 2
        )
        city_y_hours[emp_city_fallback] = round(
            city_y_hours[emp_city_fallback] + fallback_total, 2
        )

    if row_total_allowed > 0:
      emp_m_daily[emp] = round(emp_m_daily[emp] + row_total_allowed, 2)
      if is_yesterday:
        emp_y_daily[emp] = round(emp_y_daily[emp] + row_total_allowed, 2)

  for emp, rec in trains_month_recs:
    if is_former_emp(emp):
      continue

    emp_city = get_emp_city(emp)
    mapped_city = emp_city or "Nicht angegeben"
    if emp_city and not is_city_allowed(emp_city):
      continue

    allowed_emps.add(emp)
    d_num = rec["_day"]
    is_yesterday = d_num == y_day
      
    row_train_hrs = 0.0
    for slot in range(1, 6):
      zug = clean_str(rec.get(f"Zug {slot}"))
      v_val = rec.get(f"Von {slot}")
      b_val = rec.get(f"Bis {slot}")

      slot_hrs, time_err = parse_time_diff_hours(v_val, b_val)
      has_v = bool(clean_str(v_val))
      has_b = bool(clean_str(b_val))

      if is_yesterday:
        if zug:
          y_trains_count += 1
          if not (has_v and has_b):
            incomplete_issues.append(
                f"{emp} (Zug/{zug}): angegeben ohne Von/Bis"
            )
        elif has_v or has_b:
          y_trains_count += 1
          incomplete_issues.append(
              f"{emp} (Zug/Block {slot}): Zeiten ohne Zugnamen"
          )

        if time_err:
          incomplete_issues.append(
              f"{emp} (Zug/Block {slot}): Fehler bei Von/Bis"
          )

        if slot_hrs > 0:
          y_trains_hours = round(y_trains_hours + slot_hrs, 2)
          city_y_hours[mapped_city] = round(
              city_y_hours[mapped_city] + slot_hrs, 2
          )

      row_train_hrs += slot_hrs

    fallback_zug = to_float(rec.get("Gesamtstunden"))
    effective_zug_hrs = round(
        row_train_hrs if row_train_hrs > 0 else fallback_zug, 2
    )

    if effective_zug_hrs > 0:
      emp_m_trains[emp] = round(emp_m_trains[emp] + effective_zug_hrs, 2)
      if is_yesterday:
        emp_y_trains[emp] = round(emp_y_trains[emp] + effective_zug_hrs, 2)

  candidate_emps = (
      set(emp_y_daily.keys())
      | set(emp_y_trains.keys())
      | set(emp_m_daily.keys())
      | set(emp_m_trains.keys())
      | set(max_hours_map.keys())
  )
  all_emps = sorted(
      e
      for e in candidate_emps
      if not is_former_emp(e)
      and (e in allowed_emps or is_city_allowed(get_emp_city(e)))
  )

  y_active_emps: list[tuple[str, float]] = []
  emp_month_totals: dict[str, float] = {}

  for emp in all_emps:
    y_tot = round(
        emp_y_daily.get(emp, 0.0) + emp_y_trains.get(emp, 0.0), 2
    )
    m_tot = round(
        emp_m_daily.get(emp, 0.0) + emp_m_trains.get(emp, 0.0), 2
    )
    emp_month_totals[emp] = m_tot
    if y_tot > 0:
      y_active_emps.append((emp, y_tot))

  y_company_hours = round(sum(h for _, h in y_active_emps), 2)
  m_company_hours = round(sum(emp_month_totals.values()), 2)

  def sum_date_range(start_dt: datetime, end_dt: datetime) -> float:
    total = 0.0
    cur = start_dt
    while cur <= end_dt:
      if cur.year == y_year and cur.month == y_month_int:
        for emp_n, r in daily_month_recs:
          if r["_day"] == cur.day and emp_n in all_emps:
            total += to_float(r.get("Gesamtstunden"))
        for emp_n, r in trains_month_recs:
          if r["_day"] == cur.day and emp_n in all_emps:
            total += to_float(r.get("Gesamtstunden"))
      else:
        for emp_n, r in prev_month_recs_daily:
          if r["_day"] == cur.day and not is_former_emp(emp_n) and is_city_allowed(get_emp_city(emp_n)):
            total += to_float(r.get("Gesamtstunden"))
        for emp_n, r in prev_month_recs_trains:
          if r["_day"] == cur.day and not is_former_emp(emp_n) and is_city_allowed(get_emp_city(emp_n)):
            total += to_float(r.get("Gesamtstunden"))
      cur += timedelta(days=1)
    return round(total, 2)

  last_7_end = yesterday_dt
  last_7_start = yesterday_dt - timedelta(days=6)
  prev_7_end = last_7_start - timedelta(days=1)
  prev_7_start = prev_7_end - timedelta(days=6)

  last_7_hours = sum_date_range(last_7_start, last_7_end)
  prev_7_hours = sum_date_range(prev_7_start, prev_7_end)
  week_diff = round(last_7_hours - prev_7_hours, 2)

  low_or_over_emp_notes: list[str] = []
  for emp in all_emps:
    y_h = round(
        emp_y_daily.get(emp, 0.0) + emp_y_trains.get(emp, 0.0), 2
    )
    m_h = emp_month_totals[emp]
    limit_h = max_hours_map.get(emp, 0.0)

    if limit_h > 0:
      rem = round(limit_h - m_h, 2)
      if rem < 0:
        low_or_over_emp_notes.append(
            f"{emp}: Limit überschritten ({m_h:.2f}/{limit_h:.2f}h,"
            f" +{abs(rem):.2f}h)"
        )
        anomalies.append(
            f"Monatslimit überschritten bei {emp} um +{abs(rem):.2f}h"
        )
      elif rem <= 15:
        low_or_over_emp_notes.append(
            f"{emp}: Reststunden gering ({rem:.2f}h von {limit_h:.2f}h)"
        )

    if 0 < y_h < 3.0:
      low_or_over_emp_notes.append(
          f"{emp}: Wenige Stunden gestern ({y_h:.2f}h)"
      )
    if y_h > 10.5:
      anomalies.append(f"Hohe Stunden gestern bei {emp}: {y_h:.2f}h")

  if prev_7_hours > 0:
    pct_change = ((last_7_hours - prev_7_hours) / prev_7_hours) * 100.0
    if abs(pct_change) >= 25.0:
      anomalies.append(
          f"Deutliche Wochenänderung ({pct_change:+.1f}%) im Vergleich zur"
          " Vorwoche"
      )

  if yesterday_dt.weekday() == 6 and y_company_hours > 0:
    anomalies.append(f"Arbeit am Sonntag erfasst ({y_company_hours:.2f}h)")

  return {
      "y_date_str": y_date_str,
      "y_month_de": y_month_de,
      "y_year": y_year,
      "active_count": len(y_active_emps),
      "y_company_hours": y_company_hours,
      "m_company_hours": m_company_hours,
      "city_y_hours": dict(sorted(city_y_hours.items())),
      "place_y_hours": dict(sorted(place_y_hours.items())),
      "y_trains_count": y_trains_count,
      "y_trains_hours": y_trains_hours,
      "y_active_emps": y_active_emps,
      "emp_month_totals": emp_month_totals,
      "low_or_over_emp_notes": low_or_over_emp_notes,
      "incomplete_issues": incomplete_issues,
      "last_7_hours": last_7_hours,
      "prev_7_hours": prev_7_hours,
      "week_diff": week_diff,
      "anomalies": anomalies,
  }


def _find_arabic_font() -> str | None:
  candidates = [
      "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf",
      "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf",
      "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
  ]
  for path in candidates:
    if os.path.exists(path):
      return path
  return None


def generate_pdf_report(data: dict, output_path: str) -> str:
  pdf = FPDF(orientation="P", unit="mm", format="A4")
  pdf.set_auto_page_break(auto=True, margin=14)
  pdf.add_page()

  font_path = _find_arabic_font()
  font_family = "ReportFont" if font_path else "Helvetica"
  if font_path:
    pdf.add_font(font_family, "", font_path)

  usable_w = pdf.w - pdf.l_margin - pdf.r_margin

  def add_section(title: str, items: list[str]) -> None:
    pdf.set_x(pdf.l_margin)
    pdf.set_font(font_family, "", 12)
    pdf.set_fill_color(230, 238, 248)
    pdf.cell(
        usable_w, 8, title, new_x="LMARGIN", new_y="NEXT", fill=True
    )

    pdf.set_font(font_family, "", 10.5)
    for line in items:
      safe_line = str(line).replace("،", "، ").replace("|", " | ")
      while "  " in safe_line:
        safe_line = safe_line.replace("  ", " ")
      pdf.set_x(pdf.l_margin)
      pdf.multi_cell(
          usable_w, 6, f"• {safe_line}", new_x="LMARGIN", new_y="NEXT"
      )
    pdf.ln(2)

  pdf.set_x(pdf.l_margin)
  pdf.set_font(font_family, "", 14)
  pdf.cell(
      usable_w,
      10,
      f"Clean and Care GmbH - Tagesbericht ({data['y_date_str']})",
      new_x="LMARGIN",
      new_y="NEXT",
  )
  pdf.ln(2)

  add_section(
      "1. Übersicht Mitarbeiter & Unternehmensstunden (Gestern & Monat)",
      [
          f"Anzahl aktiver Mitarbeiter gestern: {data['active_count']}",
          f"Unternehmensstunden gestern: {data['y_company_hours']:.2f} h",
          (
              f"Unternehmensstunden Monat ({data['y_month_de']}"
              f" {data['y_year']}): {data['m_company_hours']:.2f} h"
          ),
      ],
  )

  cities_items = (
      [f"{c}: {h:.2f} h" for c, h in data["city_y_hours"].items()]
      if data["city_y_hours"]
      else ["Keine Städtedaten für gestern"]
  )
  add_section("2. Stunden pro Stadt (Gestern)", cities_items)

  places_items = (
      [f"{p}: {h:.2f} h" for p, h in data["place_y_hours"].items()]
      if data["place_y_hours"]
      else ["Keine Hotel-/Objektstunden für gestern"]
  )
  add_section("3. Stunden pro Hotel & Objekt (Gestern)", places_items)

  add_section(
      "4. Züge / Reinigung (Gestern)",
      [
          f"Anzahl Züge gestern: {data['y_trains_count']}",
          f"Reinigungsstunden Züge gestern: {data['y_trains_hours']:.2f} h",
      ],
  )

  emp_items = (
      [
          (
              f"{emp}: Gestern {y_h:.2f} h | Monat"
              f" {data['emp_month_totals'].get(emp, 0.0):.2f} h"
          )
          for emp, y_h in data["y_active_emps"]
      ]
      if data["y_active_emps"]
      else ["Keine aktiven Mitarbeiter gestern"]
  )
  add_section("5. Stunden pro Mitarbeiter (Gestern & Monat)", emp_items)

  add_section(
      "6. Wenige oder überhöhte Stunden",
      (
          data["low_or_over_emp_notes"]
          if data["low_or_over_emp_notes"]
          else ["Keine Auffälligkeiten"]
      ),
  )

  add_section(
      "7. Fehlende Stunden / Unvollständige Einträge",
      (
          data["incomplete_issues"]
          if data["incomplete_issues"]
          else ["Keine unvollständigen Einträge"]
      ),
  )

  add_section(
      "8. Wochenvergleich & 9. Anomalien",
      [
          (
              f"Letzte 7 Tage: {data['last_7_hours']:.2f} h vs. Vorwoche:"
              f" {data['prev_7_hours']:.2f} h (Differenz:"
              f" {data['week_diff']:+.2f} h)"
          ),
          *(
              data["anomalies"]
              if data["anomalies"]
              else ["Keine ungewöhnlichen Abweichungen"]
          ),
      ],
  )

  pdf.output(output_path)
  return output_path


def upload_pdf_to_whatsapp(phone_id: str, token: str, pdf_path: str) -> str:
  url = f"https://graph.facebook.com/v21.0/{phone_id}/media"
  headers = {"Authorization": f"Bearer {token}"}
  with open(pdf_path, "rb") as f:
    files = {"file": (os.path.basename(pdf_path), f, "application/pdf")}
    data = {"messaging_product": "whatsapp", "type": "application/pdf"}
    resp = requests.post(
        url, headers=headers, data=data, files=files, timeout=60
    )

  if not resp.ok:
    raise RuntimeError(
        f"فشل رفع ملف PDF إلى واتساب (HTTP {resp.status_code}): {resp.text}"
    )

  media_id = str(resp.json().get("id") or "").strip()
  if not media_id:
    raise RuntimeError(f"لم يتم استلام media_id: {resp.text}")
  return media_id


def send_whatsapp_pdf_template(
    phone_id: str,
    token: str,
    recipients: list[str],
    pdf_path: str,
    template_name: str,
    lang_code: str,
    date_param: str,
    summary_param: str,
) -> None:
  media_id = upload_pdf_to_whatsapp(
      phone_id=phone_id, token=token, pdf_path=pdf_path
  )
  filename = os.path.basename(pdf_path)
  url = f"https://graph.facebook.com/v21.0/{phone_id}/messages"
  headers = {
      "Authorization": f"Bearer {token}",
      "Content-Type": "application/json",
  }

  template_name = (
      get_env("WHATSAPP_TEMPLATE_NAME", required=False)
      or "daily_clean_care_pdf_report"
  )
  body_params_count = int(
      get_env("WHATSAPP_BODY_PARAMS_COUNT", required=False) or "0"
  )
  include_header = (
      get_env("WHATSAPP_INCLUDE_HEADER", required=False) or "true"
  ).lower() == "true"

  components: list[dict] = []
  if include_header:
    components.append({
        "type": "header",
        "parameters": [{
            "type": "document",
            "document": {
                "id": media_id,
                "filename": filename,
            },
        }],
    })

  if body_params_count == 1:
    components.append({
        "type": "body",
        "parameters": [{"type": "text", "text": date_param}],
    })
  elif body_params_count >= 2:
    components.append({
        "type": "body",
        "parameters": [
            {"type": "text", "text": date_param},
            {"type": "text", "text": summary_param[:900]},
        ],
    })

  for to_num in recipients:
    payload = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": to_num,
        "type": "template",
        "template": {
            "name": template_name,
            "language": {"code": lang_code},
            "components": components,
        },
    }
    resp = requests.post(url, headers=headers, json=payload, timeout=30)
    if not resp.ok:
      raise RuntimeError(
          f"فشل إرسال PDF إلى {to_num} (HTTP {resp.status_code})"
          f" [body_params={body_params_count}, header={include_header}]:"
          f" {resp.text}"
      )
    print(f"تم إرسال ملف PDF ({filename}) إلى {to_num} بنجاح.")


def main() -> None:
  berlin_tz = ZoneInfo("Europe/Berlin")
  now_berlin = datetime.now(berlin_tz)

  force_send = get_env("FORCE_SEND", required=False).lower() == "true"
  if not force_send and now_berlin.hour != 9:
    print(
        f"الوقت الحالي في Europe/Berlin هو {now_berlin.strftime('%Y-%m-%d %H:%M')}"
        "  .سيتم الإرسال تلقائياً بين الساعة 09:00 و 10:00 صباحاً (09:xx)."
    )
    return

  allowed_cities = parse_allowed_cities()
  yesterday_dt = now_berlin - timedelta(days=1)
  data = build_report_data(yesterday_dt, allowed_cities)

  summary_txt = (
      f"Mitarbeiter gestern: {data['active_count']} | Unternehmensstunden"
      f" gestern: {data['y_company_hours']:.2f}h (Monat:"
      f" {data['m_company_hours']:.2f}h) | Züge: {data['y_trains_count']}"
      f" ({data['y_trains_hours']:.2f}h) | Woche:"
      f" {data['last_7_hours']:.2f}h vs. {data['prev_7_hours']:.2f}h"
  )

  phone_id = get_env("WHATSAPP_PHONE_ID")
  token = get_env("WHATSAPP_TOKEN")
  recipients = parse_recipients(get_env("MANAGER_WHATSAPP"))
  template_name = (
      get_env("WHATSAPP_TEMPLATE_NAME", required=False)
      or "daily_clean_care_report"
  )
  lang_code = get_env("WHATSAPP_TEMPLATE_LANG", required=False) or "ar"

  pdf_filename = f"Tagesbericht_CleanAndCare_{data['y_date_str']}.pdf"
  with tempfile.TemporaryDirectory() as tmpdir:
    pdf_path = os.path.join(tmpdir, pdf_filename)
    generate_pdf_report(data, pdf_path)
    send_whatsapp_pdf_template(
        phone_id=phone_id,
        token=token,
        recipients=recipients,
        pdf_path=pdf_path,
        template_name=template_name,
        lang_code=lang_code,
        date_param=data["y_date_str"],
        summary_param=summary_txt,
    )


if __name__ == "__main__":
  main()
