from datetime import date, datetime, timedelta
import json
import os
from zoneinfo import ZoneInfo
import pandas as pd
import requests
from supabase import Client, create_client

DEFAULT_SUPABASE_URL = "https://knzrtbjwqqhxghtfasvy.supabase.co"
SUPABASE_URL = os.environ.get("SUPABASE_URL", "").strip()
if not SUPABASE_URL.startswith("https://"):
  SUPABASE_URL = DEFAULT_SUPABASE_URL
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "").strip()

WHATSAPP_TOKEN = os.environ.get("WHATSAPP_TOKEN", "").strip()
WHATSAPP_PHONE_ID = os.environ.get("WHATSAPP_PHONE_ID", "").strip()
MANAGER_WHATSAPP = os.environ.get("MANAGER_WHATSAPP", "").strip()

MONTHS_DE = [
    "Januar",
    "Februar",
    "März",
    "April",
    "Mai",
    "Juni",
    "Juli",
    "August",
    "September",
    "Oktober",
    "November",
    "Dezember",
]

HOTEL_KEYWORDS = (
    "hotel",
    "limehome",
    "motel",
    "resort",
    "pension",
    "hostel",
    "apartment",
    "appartement",
    "suites",
    "residence",
)


def init_supabase() -> Client:
  if not SUPABASE_URL or not SUPABASE_KEY:
    raise ValueError(
        "SUPABASE_URL أو SUPABASE_KEY مفقود في متغيرات البيئة (GitHub Secrets)."
    )
  return create_client(SUPABASE_URL, SUPABASE_KEY)


def parse_time_diff_hours(start_val, end_val) -> float:
  s_str = str(start_val or "").strip()
  e_str = str(end_val or "").strip()
  if not s_str or not e_str or s_str.lower() in ("nan", "none") or e_str.lower() in ("nan", "none"):
    return 0.0
  for fmt in ("%H:%M", "%H.%M", "%H"):
    try:
      t1 = datetime.strptime(s_str.replace(".", ":"), fmt)
      t2 = datetime.strptime(e_str.replace(".", ":"), fmt)
      if t2 < t1:
        t2 += timedelta(days=1)
      diff = (t2 - t1).total_seconds() / 3600.0
      return diff if diff > 0 else 0.0
    except Exception:
      continue
  return 0.0


def parse_break_hours(break_val) -> float:
  p_str = str(break_val or "").strip()
  if not p_str or p_str.lower() in ("nan", "none", ""):
    return 0.0
  try:
    val = float(p_str.replace(",", "."))
    return val if val > 0 else 0.0
  except Exception:
    return 0.0


def parse_content_df(raw_content) -> pd.DataFrame:
  if not raw_content:
    return pd.DataFrame()
  try:
    data = json.loads(raw_content) if isinstance(raw_content, str) else raw_content
    if isinstance(data, dict):
      return pd.DataFrame(data)
    if isinstance(data, list):
      return pd.DataFrame(data)
  except Exception:
    pass
  return pd.DataFrame()


def is_hotel_location(place_name: str) -> bool:
  low = (place_name or "").strip().lower()
  return any(k in low for k in HOTEL_KEYWORDS)


def fetch_table_rows(supabase: Client, table_name: str, month_str: str, year_int: int):
  try:
    res = (
        supabase.table(table_name)
        .select("*")
        .eq("month", month_str)
        .eq("year", year_int)
        .execute()
    )
    return res.data if res.data else []
  except Exception as e:
    print(f"Warning fetching {table_name} ({month_str} {year_int}): {e}")
    return []


def fetch_employee_cities(supabase: Client) -> dict:
  emp_city = {}
  try:
    res = supabase.table("employee_cities").select("employee, city").execute()
    for r in res.data or []:
      emp = str(r.get("employee") or "").strip()
      city = str(r.get("city") or "").strip()
      if emp and city:
        emp_city[emp] = city
  except Exception:
    pass
  return emp_city


def fetch_city_places(supabase: Client) -> dict:
  place_city = {}
  try:
    res = supabase.table("city_places").select("city, place").execute()
    for r in res.data or []:
      place = str(r.get("place") or "").strip()
      city = str(r.get("city") or "").strip()
      if place and city and place.lower() not in place_city:
        place_city[place.lower()] = city
  except Exception:
    pass
  return place_city


def fetch_month_max_hours(supabase: Client, month_str: str, year_int: int) -> dict:
  max_map = {}
  try:
    res = (
        supabase.table("employee_monthly_hours")
        .select("emp_name, max_hours")
        .eq("month", month_str)
        .eq("year", year_int)
        .execute()
    )
    for r in res.data or []:
      emp = str(r.get("emp_name") or "").strip()
      val = r.get("max_hours")
      if emp and val is not None:
        max_map[emp] = float(val)
  except Exception:
    pass

  try:
    res_emp = supabase.table("employees").select("name, max_hours").execute()
    for r in res_emp.data or []:
      emp = str(r.get("name") or "").strip()
      val = r.get("max_hours")
      if emp and emp not in max_map and val is not None:
        max_map[emp] = float(val)
  except Exception:
    pass

  return max_map


def analyze_daily_row(row: dict, emp_name: str, default_city: str, place_city_map: dict):
  """
  تحليل سطر يوم واحد من جدول daily_hours.
  يرجع:
    net_hrs, slot_details, incomplete_issues
  """
  net_hrs = 0.0
  slot_details = []  # (place, city, hrs)
  incomplete_issues = []

  for i in range(1, 5):
    place = str(row.get(f"Ort {i}", "") or "").strip()
    b_val = str(row.get(f"Beginn {i}", "") or "").strip()
    e_val = str(row.get(f"Ende {i}", "") or "").strip()
    p_val = str(row.get(f"Pause {i}", "") or "").strip()

    has_place = bool(place and place.lower() not in ("nan", "none"))
    has_b = bool(b_val and b_val.lower() not in ("nan", "none"))
    has_e = bool(e_val and e_val.lower() not in ("nan", "none"))
    has_p = bool(p_val and p_val.lower() not in ("nan", "none"))

    if has_b and has_e:
      raw_h = parse_time_diff_hours(b_val, e_val)
      brk_h = parse_break_hours(p_val)
      slot_h = max(0.0, raw_h - brk_h)
      if raw_h <= 0:
        incomplete_issues.append(f"{emp_name}: Beginn/Ende غير صالح ({b_val} - {e_val}) في خانة {i}")
      if brk_h > raw_h and raw_h > 0:
        incomplete_issues.append(f"{emp_name}: Pause ({brk_h}h) أكبر من وقت العمل ({raw_h:.2f}h) في خانة {i}")
      if not has_place:
        incomplete_issues.append(f"{emp_name}: ساعات مسجلة ({slot_h:.2f}h) بدون تحديد Ort {i}")

      net_hrs += slot_h
      place_label = place if has_place else "غير محدد"
      city_label = place_city_map.get(place_label.lower(), default_city or "غير محدد")
      slot_details.append((place_label, city_label, slot_h))
    elif has_b or has_e or has_p or has_place:
      if has_b and not has_e:
        incomplete_issues.append(f"{emp_name}: Beginn ({b_val}) موجود بدون Ende في خانة {i}")
      elif has_e and not has_b:
        incomplete_issues.append(f"{emp_name}: Ende ({e_val}) موجود بدون Beginn في خانة {i}")
      elif has_place and not has_b and not has_e:
        incomplete_issues.append(f"{emp_name}: Ort ({place}) محدد بدون Beginn/Ende في خانة {i}")

  return round(net_hrs, 2), slot_details, incomplete_issues


def analyze_train_row(row: dict, emp_name: str, default_city: str):
  """
  تحليل سطر يوم واحد من جدول trains_data.
  يرجع:
    train_hrs, train_count, incomplete_issues
  """
  train_hrs = 0.0
  train_count = 0
  incomplete_issues = []

  for i in range(1, 6):
    z_val = str(row.get(f"Zug {i}", "") or "").strip()
    v_val = str(row.get(f"Von {i}", "") or "").strip()
    b_val = str(row.get(f"Bis {i}", "") or "").strip()

    has_z = bool(z_val and z_val.lower() not in ("nan", "none"))
    has_v = bool(v_val and v_val.lower() not in ("nan", "none"))
    has_b = bool(b_val and b_val.lower() not in ("nan", "none"))

    if has_v and has_b:
      slot_h = parse_time_diff_hours(v_val, b_val)
      if slot_h <= 0:
        incomplete_issues.append(f"{emp_name} [Zug]: Von/Bis غير صالح ({v_val} - {b_val}) في خانة {i}")
      train_hrs += slot_h
      train_count += 1 if has_z else 1
      if not has_z:
        incomplete_issues.append(f"{emp_name} [Zug]: وقت قطار ({slot_h:.2f}h) بدون اختيار Zug {i}")
    elif has_z or has_v or has_b:
      if has_v and not has_b:
        incomplete_issues.append(f"{emp_name} [Zug]: Von ({v_val}) موجود بدون Bis في خانة {i}")
      elif has_b and not has_v:
        incomplete_issues.append(f"{emp_name} [Zug]: Bis ({b_val}) موجود بدون Von في خانة {i}")
      elif has_z:
        incomplete_issues.append(f"{emp_name} [Zug]: {z_val} محدد بدون Von/Bis في خانة {i}")

  return round(train_hrs, 2), train_count, incomplete_issues


def sum_day_in_month(supabase: Client, target_date: date, emp_city_map: dict, place_city_map: dict):
  """
  حساب ساعات يوم معين عبر كافة الموظفين (daily_hours + trains_data).
  """
  m_str = MONTHS_DE[target_date.month - 1]
  y_int = target_date.year
  day_str = str(target_date.day)

  daily_rows = fetch_table_rows(supabase, "daily_hours", m_str, y_int)
  train_rows = fetch_table_rows(supabase, "trains_data", m_str, y_int)

  total_hrs = 0.0
  for r in daily_rows:
    emp = str(r.get("emp") or "").strip()
    df = parse_content_df(r.get("content"))
    if df.empty or "Datum" not in df.columns:
      continue
    matched = df[df["Datum"].astype(str).str.strip() == day_str]
    for _, day_r in matched.iterrows():
      h, _, _ = analyze_daily_row(day_r.to_dict(), emp, emp_city_map.get(emp, "Salzburg"), place_city_map)
      total_hrs += h

  for r in train_rows:
    emp = str(r.get("emp") or "").strip()
    df = parse_content_df(r.get("content"))
    if df.empty or "Datum" not in df.columns:
      continue
    matched = df[df["Datum"].astype(str).str.strip() == day_str]
    for _, day_r in matched.iterrows():
      th, _, _ = analyze_train_row(day_r.to_dict(), emp, emp_city_map.get(emp, "Salzburg"))
      total_hrs += th

  return round(total_hrs, 2)


def build_report(supabase: Client, target_date: date) -> str:
  y_month_str = MONTHS_DE[target_date.month - 1]
  y_year_int = target_date.year
  y_day_str = str(target_date.day)

  emp_city_map = fetch_employee_cities(supabase)
  place_city_map = fetch_city_places(supabase)
  max_hours_map = fetch_month_max_hours(supabase, y_month_str, y_year_int)

  daily_rows = fetch_table_rows(supabase, "daily_hours", y_month_str, y_year_int)
  train_rows = fetch_table_rows(supabase, "trains_data", y_month_str, y_year_int)

  # تجميع الساعات الشهرية واليومية لكل عامل
  emp_daily_yesterday = {}
  emp_train_yesterday = {}
  emp_train_count_yesterday = {}
  emp_month_total = {}
  incomplete_notes = []

  city_yesterday_hrs = {}
  place_yesterday_hrs = {}
  hotel_yesterday_hrs = {}
  object_yesterday_hrs = {}
  total_trains_yesterday_hrs = 0.0
  total_trains_yesterday_count = 0

  # 1) معالجة daily_hours
  for r in daily_rows:
    emp = str(r.get("emp") or "").strip()
    if not emp:
      continue
    emp_city = emp_city_map.get(emp, "Salzburg")
    df = parse_content_df(r.get("content"))
    if df.empty:
      continue

    for _, day_r in df.iterrows():
      row_dict = day_r.to_dict()
      d_str = str(row_dict.get("Datum", "")).strip()
      net_h, slots, issues = analyze_daily_row(row_dict, emp, emp_city, place_city_map)

      if net_h > 0:
        emp_month_total[emp] = round(emp_month_total.get(emp, 0.0) + net_h, 2)

      if d_str == y_day_str:
        incomplete_notes.extend(issues)
        if net_h > 0:
          emp_daily_yesterday[emp] = round(emp_daily_yesterday.get(emp, 0.0) + net_h, 2)

        for p_name, p_city, s_h in slots:
          if s_h <= 0:
            continue
          city_yesterday_hrs[p_city] = round(city_yesterday_hrs.get(p_city, 0.0) + s_h, 2)
          place_yesterday_hrs[p_name] = round(place_yesterday_hrs.get(p_name, 0.0) + s_h, 2)
          if is_hotel_location(p_name):
            hotel_yesterday_hrs[p_name] = round(hotel_yesterday_hrs.get(p_name, 0.0) + s_h, 2)
          else:
            object_yesterday_hrs[p_name] = round(object_yesterday_hrs.get(p_name, 0.0) + s_h, 2)

  # 2) معالجة trains_data
  for r in train_rows:
    emp = str(r.get("emp") or "").strip()
    if not emp:
      continue
    emp_city = emp_city_map.get(emp, "Salzburg")
    df = parse_content_df(r.get("content"))
    if df.empty:
      continue

    for _, day_r in df.iterrows():
      row_dict = day_r.to_dict()
      d_str = str(row_dict.get("Datum", "")).strip()
      t_hrs, t_cnt, t_issues = analyze_train_row(row_dict, emp, emp_city)

      if t_hrs > 0:
        emp_month_total[emp] = round(emp_month_total.get(emp, 0.0) + t_hrs, 2)

      if d_str == y_day_str:
        incomplete_notes.extend(t_issues)
        if t_hrs > 0 or t_cnt > 0:
          emp_train_yesterday[emp] = round(emp_train_yesterday.get(emp, 0.0) + t_hrs, 2)
          emp_train_count_yesterday[emp] = emp_train_count_yesterday.get(emp, 0) + t_cnt
          total_trains_yesterday_hrs = round(total_trains_yesterday_hrs + t_hrs, 2)
          total_trains_yesterday_count += t_cnt
          city_yesterday_hrs[emp_city] = round(city_yesterday_hrs.get(emp_city, 0.0) + t_hrs, 2)

  # العمال الذين اشتغلوا أمس
  active_yesterday_emps = sorted(
      set(list(emp_daily_yesterday.keys()) + list(emp_train_yesterday.keys()))
  )

  company_yesterday_hrs = round(
      sum(emp_daily_yesterday.values()) + sum(emp_train_yesterday.values()), 2
  )
  company_month_hrs = round(sum(emp_month_total.values()), 2)

  # مقارنة الأسبوع السابق (نفس اليوم من الأسبوع الماضي -7 أيام، ومجموع آخر 7 أيام مقابل الـ 7 أيام السابقة)
  prev_week_same_day = target_date - timedelta(days=7)
  prev_week_same_day_hrs = sum_day_in_month(
      supabase, prev_week_same_day, emp_city_map, place_city_map
  )

  last_7_days_hrs = 0.0
  prior_7_days_hrs = 0.0
  for offset in range(1, 8):
    last_7_days_hrs += sum_day_in_month(
        supabase, target_date - timedelta(days=offset), emp_city_map, place_city_map
    )
  for offset in range(8, 15):
    prior_7_days_hrs += sum_day_in_month(
        supabase, target_date - timedelta(days=offset), emp_city_map, place_city_map
    )
  last_7_days_hrs = round(last_7_days_hrs, 2)
  prior_7_days_hrs = round(prior_7_days_hrs, 2)

  # تصنيف العمال حسب الساعات (قليلة أو زائدة)
  low_hours_emps = []
  high_hours_emps = []
  anomalies = []

  for emp in active_yesterday_emps:
    y_total = round(emp_daily_yesterday.get(emp, 0.0) + emp_train_yesterday.get(emp, 0.0), 2)
    m_total = emp_month_total.get(emp, 0.0)
    max_lim = max_hours_map.get(emp)

    if y_total < 4.0:
      low_hours_emps.append(f"• {emp}: {y_total:.2f} St. (أقل من 4h)")
      anomalies.append(f"ساعات يومية قليلة جداً لـ {emp}: {y_total:.2f} St.")
    elif y_total > 10.0:
      high_hours_emps.append(f"• {emp}: {y_total:.2f} St. (أعلى من 10h)")
      anomalies.append(f"ساعات يومية مرتفعة لـ {emp}: {y_total:.2f} St.")

    if max_lim and max_lim > 0:
      if m_total > max_lim:
        anomalies.append(
            f"تجاوز الحد الشهري لـ {emp}: {m_total:.2f} / {max_lim:.2f} St."
        )
      elif (max_lim - m_total) <= 10.0:
        anomalies.append(
            f"اقتراب من الحد الشهري لـ {emp}: متبقي {(max_lim - m_total):.2f} St."
        )

  if prev_week_same_day_hrs > 0:
    diff_pct = ((company_yesterday_hrs - prev_week_same_day_hrs) / prev_week_same_day_hrs) * 100
    if abs(diff_pct) >= 30.0:
      anomalies.append(
          f"تغير كبير مقارنة بنفس يوم الأسبوع الماضي ({prev_week_same_day.strftime('%d.%m')}): "
          f"{company_yesterday_hrs:.2f} St. مقابل {prev_week_same_day_hrs:.2f} St. ({diff_pct:+.1f}%)"
      )

  # بناء نص التقرير
  lines = []
  lines.append("📊 *Clean & Care GmbH - التقرير اليومي*")
  lines.append(f"📅 تاريخ اليوم المشمول: *{target_date.strftime('%d.%m.%Y')}* ({y_month_str} {y_year_int})")
  lines.append("────────────────────")

  lines.append("👥 *الملخص العام:*")
  lines.append(f"• عدد العمال الذين اشتغلوا: *{len(active_yesterday_emps)}*")
  lines.append(f"• مجموع ساعات الشركة (اليوم): *{company_yesterday_hrs:.2f} St.*")
  lines.append(f"• مجموع ساعات الشركة ({y_month_str}): *{company_month_hrs:.2f} St.*")
  lines.append("")

  lines.append("🏙️ *ساعات كل مدينة (اليوم):*")
  if city_yesterday_hrs:
    for c_name, c_hrs in sorted(city_yesterday_hrs.items(), key=lambda x: -x[1]):
      lines.append(f"• {c_name}: *{c_hrs:.2f} St.*")
  else:
    lines.append("• لا توجد ساعات مسجلة.")
  lines.append("")

  lines.append("🏨 *ساعات الفنادق (اليوم):*")
  if hotel_yesterday_hrs:
    for h_name, h_hrs in sorted(hotel_yesterday_hrs.items(), key=lambda x: -x[1]):
      lines.append(f"• {h_name}: *{h_hrs:.2f} St.*")
  else:
    lines.append("• لا توجد ساعات فنادق مسجلة.")

  lines.append("🏢 *ساعات باقي الأماكن / Objekte (اليوم):*")
  if object_yesterday_hrs:
    for o_name, o_hrs in sorted(object_yesterday_hrs.items(), key=lambda x: -x[1]):
      lines.append(f"• {o_name}: *{o_hrs:.2f} St.*")
  else:
    lines.append("• لا توجد ساعات Objekte أخرى مسجلة.")
  lines.append("")

  lines.append("🚆 *القطارات (اليوم):*")
  lines.append(f"• عدد القطارات/الفترات: *{total_trains_yesterday_count}*")
  lines.append(f"• ساعات تنظيف القطارات: *{total_trains_yesterday_hrs:.2f} St.*")
  lines.append("")

  lines.append("🧑‍💼 *ساعات كل عامل (اليوم / الشهر):*")
  if active_yesterday_emps:
    for emp in active_yesterday_emps:
      y_h = round(emp_daily_yesterday.get(emp, 0.0) + emp_train_yesterday.get(emp, 0.0), 2)
      m_h = emp_month_total.get(emp, 0.0)
      max_lim = max_hours_map.get(emp)
      lim_txt = f" / حد {max_lim:.0f}h" if max_lim and max_lim > 0 else ""
      lines.append(f"• {emp}: *{y_h:.2f} St.* (الشهر: {m_h:.2f} St.{lim_txt})")
  else:
    lines.append("• لم يسجل أي عامل ساعات عمل في هذا اليوم.")
  lines.append("")

  lines.append("⚖️ *ساعات قليلة أو زائدة (اليوم):*")
  if low_hours_emps:
    lines.append("*ساعات قليلة:*")
    lines.extend(low_hours_emps)
  if high_hours_emps:
    lines.append("*ساعات زائدة:*")
    lines.extend(high_hours_emps)
  if not low_hours_emps and not high_hours_emps:
    lines.append("• ضمن المعدل الطبيعي.")
  lines.append("")

  lines.append("📝 *الساعات الناقصة والتسجيلات غير المكتملة:*")
  if incomplete_notes:
    for note in incomplete_notes[:15]:
      lines.append(f"• {note}")
    if len(incomplete_notes) > 15:
      lines.append(f"• ... و {len(incomplete_notes) - 15} ملاحظات إضافية.")
  else:
    lines.append("• لا توجد تسجيلات ناقصة أو غير مكتملة.")
  lines.append("")

  lines.append("📈 *مقارنة بالأسبوع السابق:*")
  lines.append(
      f"• نفس اليوم الأسبوع الماضي ({prev_week_same_day.strftime('%d.%m')}): "
      f"*{prev_week_same_day_hrs:.2f} St.* مقابل *{company_yesterday_hrs:.2f} St.*"
  )
  diff_7d = round(last_7_days_hrs - prior_7_days_hrs, 2)
  lines.append(
      f"• آخر 7 أيام: *{last_7_days_hrs:.2f} St.* مقابل الـ 7 أيام السابقة: "
      f"*{prior_7_days_hrs:.2f} St.* (الفرق: {diff_7d:+.2f} St.)"
  )
  lines.append("")

  lines.append("🚨 *تنبيهات الاختلافات غير الطبيعية:*")
  if anomalies:
    for a in anomalies[:15]:
      lines.append(f"• {a}")
  else:
    lines.append("• لا توجد تنبيهات غير طبيعية.")

  return "\n".join(lines)


def split_message(text: str, max_len: int = 3800) -> list:
  if len(text) <= max_len:
    return [text]
  chunks = []
  current = []
  current_len = 0
  for line in text.split("\n"):
    line_len = len(line) + 1
    if current_len + line_len > max_len and current:
      chunks.append("\n".join(current))
      current = [line]
      current_len = line_len
    else:
      current.append(line)
      current_len += line_len
  if current:
    chunks.append("\n".join(current))
  return chunks


def send_whatsapp_text(message: str):
  if not WHATSAPP_TOKEN or not WHATSAPP_PHONE_ID or not MANAGER_WHATSAPP:
    raise ValueError(
        "WHATSAPP_TOKEN أو WHATSAPP_PHONE_ID أو MANAGER_WHATSAPP مفقود في"
        " متغيرات البيئة"
    )

  recipients = [
      num.strip() for num in MANAGER_WHATSAPP.split(",") if num.strip()
  ]
  if not recipients:
    raise ValueError("MANAGER_WHATSAPP لا يحتوي على أرقام صالحة")

  url = f"https://graph.facebook.com/v21.0/{WHATSAPP_PHONE_ID}/messages"
  headers = {
      "Authorization": f"Bearer {WHATSAPP_TOKEN}",
      "Content-Type": "application/json",
  }

  parts = split_message(message)
  for recipient in recipients:
    for idx, part in enumerate(parts, start=1):
      body_text = (
          part if len(parts) == 1 else f"({idx}/{len(parts)})\n{part}"
      )
      payload = {
          "messaging_product": "whatsapp",
          "to": recipient,
          "type": "text",
          "text": {"preview_url": False, "body": body_text},
      }
      # أبقِ هنا نفس سطر requests.post والطباعة/التحقق الموجود أسفل السطر 582 في ملفك
    resp = requests.post(url, headers=headers, json=payload, timeout=30)
    if resp.status_code >= 400:
      print("WA RESPONSE:", resp.status_code, resp.text, flush=True)
      raise RuntimeError(f"فشل إرسال رسالة واتساب ({resp.status_code}): {resp.text}")
    print(f"Sent part {idx}/{len(parts)} successfully: {resp.status_code}")


def main():
  tz = ZoneInfo("Europe/Vienna")
  now_vienna = datetime.now(tz)
  target_day = (now_vienna - timedelta(days=1)).date()

  # دعم تمرير تاريخ اختياري عند التشغيل اليدوي بصيغة YYYY-MM-DD (اختياري)
  override_date = os.environ.get("REPORT_DATE", "").strip()
  if override_date:
    target_day = date.fromisoformat(override_date)

  supabase = init_supabase()
  report_text = build_report(supabase, target_day)
  print("=== GENERATED REPORT ===")
  print(report_text)
  print("========================")
  send_whatsapp_text(report_text)


if __name__ == "__main__":
  main()
