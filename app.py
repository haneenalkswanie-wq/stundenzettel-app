from datetime import datetime, timedelta
import io
import json
import os
import pandas as pd
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
import streamlit as st
from supabase import Client, create_client
import arabic_reshaper
from bidi.algorithm import get_display
import base64
from datetime import date




def _register_arabic_font():
  font_candidates = [
      "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
      "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
      "C:/Windows/Fonts/arial.ttf",
      "DejaVuSans.ttf",
  ]
  for path in font_candidates:
    if os.path.exists(path):
      try:
        pdfmetrics.registerFont(TTFont("ArabicSupportFont", path))
        return "ArabicSupportFont"
      except Exception:
        pass
  return "Helvetica"


PDF_FONT_NAME = _register_arabic_font()


def shape_ar(text_val):
  if text_val is None:
    return ""
  s = str(text_val)
  if not s.strip():
    return s
  has_arabic = any("\u0600" <= ch <= "\u06FF" or "\u0750" <= ch <= "\u077F" for ch in s)
  if not has_arabic:
    return s
  try:
    reshaped = arabic_reshaper.reshape(s)
    return get_display(reshaped)
  except Exception:
    return s






#---------------------------------------------------
# إعدادات الصفحة
st.set_page_config(
    page_title="Clean & Care - Stundenzettel", page_icon="📋", layout="wide"
)

# ---------------------------------------------------------
# إعدادات الاتصال بـ Supabase
# ---------------------------------------------------------
SUPABASE_URL = "https://knzrtbjwqqhxghtfasvy.supabase.co"
SUPABASE_KEY = st.secrets["SUPABASE_KEY"]

@st.cache_resource
def init_supabase() -> Client:
    return create_client(SUPABASE_URL, SUPABASE_KEY)

supabase = init_supabase()



#login
#-----

def check_login():
    """
    دالة للتحقق من تسجيل الدخول:
    - تبقى مفعلة طوال اليوم.
    - تقفل الجلسة إذا تم إغلاق المتصفح (Session State).
    """
    # تهيئة حالة تسجيل الدخول في الذاكرة المؤقتة
    if "authenticated" not in st.session_state:
        st.session_state.authenticated = False

    # إذا لم يتم تسجيل الدخول بعد
    if not st.session_state.authenticated:
        st.subheader("🔐 تسجيل الدخول إلى النظام")
        
        # حقل إدخال كلمة المرور (يمكنك تغيير كلمة المرور حسب رغبتك)
        password = st.text_input("أدخل كلمة المرور:", type="password", key="login_pass_input")
        
        if st.button("دخول"):
            # كلمة المرور الخاصة بكِ (يمكنك تعديلها هنا)
            if password == "1234":  # ضعِي كلمة المرور التي ترغبين بها هنا
                st.session_state.authenticated = True
                st.success("تم تسجيل الدخول بنجاح!")
                st.rerun()
            else:
                st.error("كلمة المرور غير صحيحة، يحاول مجدداً.")
        
        # إيقاف تنفيذ باقي الصفحة لحين تسجيل الدخول
        st.stop()

# استدعي هذه الدالة في بداية ملف الـ main أو في الصفحة الرئيسية لتطبيقك
check_login()




# ---------------------------------------------------------
# قاعدة البيانات السحابية Supabase (إضافة جدول المدن وربط العمال)
# ---------------------------------------------------------
def init_db_supabase():
  try:
    res = supabase.table("employees").select("name").execute()
    if not res.data or len(res.data) == 0:
      for emp in ["Sakleh Alsoudi", "Alaa Edin Ibrahim"]:
        supabase.table("employees").upsert({"name": emp}, on_conflict="name").execute()

    res_p = supabase.table("places").select("name").execute()
    if not res_p.data or len(res_p.data) == 0:
      for place in ["Limehome Salzburg", "Nespresso Store", "IKEA Wals", "Villach Hauptplatz"]:
        supabase.table("places").upsert({"name": place}, on_conflict="name").execute()

    res_c = supabase.table("cities").select("name").execute()
    if not res_c.data or len(res_c.data) == 0:
      for city in ["Salzburg", "Villach", "Klagenfurt", "Bregenz"]:
        supabase.table("cities").upsert({"name": city}, on_conflict="name").execute()

    res_ec = supabase.table("employee_cities").select("*").execute()
    if not res_ec.data or len(res_ec.data) == 0:
      default_mappings = [
          {"employee": "Sakleh Alsoudi", "city": "Salzburg"},
          {"employee": "Alaa Edin Ibrahim", "city": "Salzburg"},
      ]
      for m in default_mappings:
        supabase.table("employee_cities").upsert(m, on_conflict="employee").execute()
  except Exception as e:
    st.sidebar.warning(f"ملاحظة اتصال قاعدة البيانات: {e}")


init_db_supabase()


def load_employees():
  try:
    res = supabase.table("employees").select("name").execute()
    if res.data:
      return sorted([str(row["name"]).strip() for row in res.data if row.get("name")])
  except Exception:
    pass
  return ["Sakleh Alsoudi", "Alaa Edin Ibrahim"]


def save_employees(emp_list):
  try:
    clean_list = [str(e).strip() for e in emp_list if str(e).strip()]
    existing = supabase.table("employees").select("name").execute()
    existing_names = [str(row["name"]).strip() for row in (existing.data or []) if row.get("name")]

    # حذف العمال المحذوفين فقط دون مسح الجدول بالكامل أو المساس بـ max_hours
    for old_name in existing_names:
      if old_name not in clean_list:
        supabase.table("employees").delete().eq("name", old_name).execute()

    # إضافة العمال الجدد فقط دون لمس max_hours للعمال الحاليين
    new_rows = [{"name": emp} for emp in clean_list if emp not in existing_names]
    if new_rows:
      supabase.table("employees").upsert(new_rows, on_conflict="name").execute()
  except Exception as e:
    st.error(f"خطأ في حفظ العمال: {e}")


def load_places():
  try:
    res = supabase.table("places").select("name").execute()
    if res.data:
      return sorted([str(row["name"]).strip() for row in res.data if row.get("name")])
  except Exception:
    pass
  return ["Limehome Salzburg", "Nespresso Store", "IKEA Wals", "Villach Hauptplatz"]


def save_places(places_list):
  try:
    clean_places = [str(p).strip() for p in places_list if str(p).strip()]
    existing = supabase.table("places").select("name").execute()
    existing_places = [str(row["name"]).strip() for row in (existing.data or []) if row.get("name")]

    for old_p in existing_places:
      if old_p not in clean_places:
        supabase.table("places").delete().eq("name", old_p).execute()

    new_places = [{"name": p} for p in clean_places if p not in existing_places]
    if new_places:
      supabase.table("places").upsert(new_places, on_conflict="name").execute()
  except Exception as e:
    st.error(f"خطأ في حفظ الأماكن: {e}")


def load_cities():
  try:
    res = supabase.table("cities").select("name").execute()
    if res.data:
      return sorted([str(row["name"]).strip() for row in res.data if row.get("name")])
  except Exception:
    pass
  return ["Salzburg", "Villach", "Klagenfurt", "Bregenz"]


def save_cities(cities_list):
  try:
    clean_cities = [str(c).strip() for c in cities_list if str(c).strip()]
    existing = supabase.table("cities").select("name").execute()
    existing_cities = [str(row["name"]).strip() for row in (existing.data or []) if row.get("name")]

    for old_c in existing_cities:
      if old_c not in clean_cities:
        supabase.table("cities").delete().eq("name", old_c).execute()

    new_cities = [{"name": c} for c in clean_cities if c not in existing_cities]
    if new_cities:
      supabase.table("cities").upsert(new_cities, on_conflict="name").execute()
  except Exception as e:
    st.error(f"خطأ في حفظ المدن: {e}")


def get_employee_city(emp_name):
  clean_emp = str(emp_name).strip()
  try:
    res = supabase.table("employee_cities").select("city").eq("employee", clean_emp).limit(1).execute()
    if res.data and len(res.data) > 0:
      return res.data[0]["city"]
  except Exception:
    pass
  return "Salzburg"


def set_employee_city(emp_name, city_name):
  clean_emp = str(emp_name).strip()
  try:
    supabase.table("employee_cities").upsert(
        {"employee": clean_emp, "city": city_name}, on_conflict="employee"
    ).execute()
  except Exception as e:
    st.error(f"خطأ في ربط العامل بالمدينة: {e}")


def get_employees_by_city(city_name):
  all_emps = load_employees()
  if city_name == "Alle Städte" or not city_name:
    return all_emps

  city_map = {}
  try:
    res = supabase.table("employee_cities").select("employee, city").execute()
    if res.data:
      for row in res.data:
        emp_k = str(row.get("employee") or "").strip()
        city_v = str(row.get("city") or "").strip()
        if emp_k:
          city_map[emp_k] = city_v
  except Exception:
    pass

  filtered = [emp for emp in all_emps if city_map.get(emp, "Salzburg") == city_name]
  return filtered if filtered else all_emps


def load_employee_month_hours(emp_name, month_str, year_val):
  try:
    res = (
        supabase.table("monthly_hours")
        .select("content")
        .eq("emp", emp_name)
        .eq("month", month_str)
        .eq("year", int(year_val))
        .limit(1)
        .execute()
    )
    if res.data and len(res.data) > 0:
      data = json.loads(res.data[0]["content"])
      return pd.DataFrame(data)
  except Exception:
    pass

  days_data = [
      {
          "Datum": str(day),
          "Ort": "",
          "Beginn": "",
          "Ende": "",
          "Pause": "",
          "Arbeitszeit (abzgl. Pause)": 0.0,
      }
      for day in range(1, 32)
  ]
  return pd.DataFrame(days_data)


def save_employee_month_hours(emp_name, month_str, year_val, df):
  try:
    content = json.dumps(df.to_dict(orient="list"), ensure_ascii=False)
    supabase.table("monthly_hours").upsert(
        {
            "emp": emp_name,
            "month": month_str,
            "year": int(year_val),
            "content": content,
        }
    ).execute()
  except Exception as e:
    st.error(f"خطأ في الحفظ الشهري: {e}")


def load_daily_emp_hours(emp_name, month_str, year_val):
  try:
    res = (
        supabase.table("daily_hours")
        .select("content")
        .eq("emp", emp_name)
        .eq("month", month_str)
        .eq("year", int(year_val))
        .limit(1)
        .execute()
    )
    if res.data and len(res.data) > 0:
      data = json.loads(res.data[0]["content"])
      df = pd.DataFrame(data).fillna("")

      if "Pause" in df.columns:
        for idx, val in enumerate(df["Pause"]):
          if str(val).strip() not in ["", "None", "nan"]:
            if "Pause 1" not in df.columns or str(df.loc[idx, "Pause 1"]).strip() in ["", "None", "nan"]:
              df.loc[idx, "Pause 1"] = val
        df = df.drop(columns=["Pause"])

      for i in range(1, 4):
        for col_prefix in ["Pause ", "Hrs", "Ort ", "Beginn ", "Ende "]:
          col_name = f"{col_prefix}{i}" if col_prefix != "Hrs" else f"Hrs{i}"
          if col_name not in df.columns:
            df[col_name] = ""
        df[f"Ort {i}"] = df[f"Ort {i}"].replace(["None", "nan", None], "")

      cols_order = [
          "Datum",
          "Ort 1", "Beginn 1", "Ende 1", "Pause 1", "Hrs1",
          "Ort 2", "Beginn 2", "Ende 2", "Pause 2", "Hrs2",
          "Ort 3", "Beginn 3", "Ende 3", "Pause 3", "Hrs3",
          "Gesamtstunden",
      ]
      existing_cols = [c for c in cols_order if c in df.columns]
      other_cols = [c for c in df.columns if c not in existing_cols]
      return df[existing_cols + other_cols]
  except Exception:
    pass

  days_data = [
      {
          "Datum": str(day),
          "Ort 1": "", "Beginn 1": "", "Ende 1": "", "Pause 1": "", "Hrs1": "",
          "Ort 2": "", "Beginn 2": "", "Ende 2": "", "Pause 2": "", "Hrs2": "",
          "Ort 3": "", "Beginn 3": "", "Ende 3": "", "Pause 3": "", "Hrs3": "",
          "Gesamtstunden": 0.0,
      }
      for day in range(1, 32)
  ]
  return pd.DataFrame(days_data)


def save_daily_emp_hours(emp_name, month_str, year_val, df):
  try:
    clean_df = df.fillna("")
    content = json.dumps(clean_df.to_dict(orient="list"), ensure_ascii=False)
    supabase.table("daily_hours").upsert(
        {
            "emp": emp_name,
            "month": month_str,
            "year": int(year_val),
            "content": content,
        }
    ).execute()
  except Exception as e:
    st.error(f"خطأ في حفظ الساعات اليومية: {e}")


def load_tickets_data(month_str, year_val):
  try:
    res = (
        supabase.table("tickets_data")
        .select("content")
        .eq("month", month_str)
        .eq("year", int(year_val))
        .limit(1)
        .execute()
    )
    if res.data and len(res.data) > 0:
      data = json.loads(res.data[0]["content"])
      return pd.DataFrame(data)
  except Exception:
    pass

  tickets_rows = []
  month_map = {
      "Januar": 1, "Februar": 2, "März": 3, "April": 4, "Mai": 5, "Juni": 6,
      "Juli": 7, "August": 8, "September": 9, "Oktober": 10, "November": 11, "Dezember": 12,
  }
  m_num = month_map.get(month_str, 10)
  days_in_m = pd.Period(f"{year_val}-{m_num}").days_in_month

  for day in range(1, days_in_m + 1):
    tickets_rows.append({
        "Datum": str(day),
        "Ort": "",
        "Ticket-Nummer": "",
        "Beginn": "",
        "Ende": "",
        "Bemerkung": "",
        "Netto-Stunden": 0.0,
    })
  return pd.DataFrame(tickets_rows)


def save_tickets_data(month_str, year_val, df):
  try:
    content = json.dumps(df.to_dict(orient="list"), ensure_ascii=False)
    supabase.table("tickets_data").upsert(
        {
            "month": month_str,
            "year": int(year_val),
            "content": content,
        }
    ).execute()
  except Exception as e:
    st.error(f"خطأ في حفظ التذاكر: {e}")


months_list_de = [
    "Januar", "Februar", "März", "April", "Mai", "Juni",
    "Juli", "August", "September", "Oktober", "November", "Dezember",
]
years_list = [2024, 2025, 2026, 2027, 2028, 2029, 2030]

now = datetime.now()
current_year_val = now.year
current_month_de = months_list_de[now.month - 1]

default_year_index = years_list.index(current_year_val) if current_year_val in years_list else 2
default_month_index = months_list_de.index(current_month_de)


@st.cache_data(ttl=120)
def load_all_city_places():
  """جلب كل روابط المدن والأماكن دفعة واحدة مع كاش سريع."""
  try:
    res = supabase.table("city_places").select("city, place").execute()
    return res.data if res.data else []
  except Exception:
    return []


def get_places_by_city(city_name):
  """جلب الأماكن المرتبطة بمدينة معينة بسرعة من الكاش."""
  if not city_name:
    return []
  clean_c = str(city_name).strip().lower()
  rows = load_all_city_places()
  return sorted({
      str(r["place"]).strip()
      for r in rows
      if str(r.get("city") or "").strip().lower() == clean_c and r.get("place")
  })


def get_cities_by_place(place_name):
  """جلب المدن المرتبطة بمكان معين بسرعة من الكاش."""
  if not place_name:
    return []
  clean_p = str(place_name).strip().lower()
  rows = load_all_city_places()
  return [
      str(r["city"]).strip()
      for r in rows
      if str(r.get("place") or "").strip().lower() == clean_p and r.get("city")
  ]


def assign_places_to_city(target_places, city_name):
  """ربط عدة أماكن بمدينة واحدة دفعة واحدة."""
  clean_c = str(city_name or "").strip()
  clean_places = sorted({str(p).strip() for p in (target_places or []) if str(p).strip()})
  if not clean_c or not clean_places:
    return
  try:
    payload = [{"city": clean_c, "place": p} for p in clean_places]
    supabase.table("city_places").upsert(payload, on_conflict="city,place").execute()
    load_all_city_places.clear()
  except Exception:
    pass


def remove_places_from_city(places_to_remove, city_name):
  """إلغاء ربط عدة أماكن من مدينة واحدة دفعة واحدة."""
  clean_c = str(city_name or "").strip()
  clean_places = [str(p).strip() for p in (places_to_remove or []) if str(p).strip()]
  if not clean_c or not clean_places:
    return
  try:
    supabase.table("city_places").delete().eq("city", clean_c).in_("place", clean_places).execute()
    load_all_city_places.clear()
  except Exception:
    pass


def assign_place_to_cities(place_name, target_cities):
  """ربط مكان واحد بعدة مدن دفعة واحدة."""
  clean_p = str(place_name or "").strip()
  clean_cities = sorted({str(c).strip() for c in (target_cities or []) if str(c).strip()})
  if not clean_p or not clean_cities:
    return
  try:
    payload = [{"city": c, "place": clean_p} for c in clean_cities]
    supabase.table("city_places").upsert(payload, on_conflict="city,place").execute()
    load_all_city_places.clear()
  except Exception:
    pass


def remove_place_from_cities(place_name, cities_to_remove):
  """إلغاء ربط مكان واحد من عدة مدن دفعة واحدة."""
  clean_p = str(place_name or "").strip()
  clean_cities = [str(c).strip() for c in (cities_to_remove or []) if str(c).strip()]
  if not clean_p or not clean_cities:
    return
  try:
    supabase.table("city_places").delete().eq("place", clean_p).in_("city", clean_cities).execute()
    load_all_city_places.clear()
  except Exception:
    pass


# ضعي هذا الكود بجانب الدوال المساعدة مثل load_cities() وقبل بداية الصفحات (if page == ...)


def get_emp_month_max_hours(
    emp_name, month_name, year_int, fallback_default=0.0
):
  e_clean = str(emp_name or "").strip()
  m_clean = str(month_name or "").strip()
  if not e_clean or not m_clean:
    return float(fallback_default or 0.0)

  try:
    res = (
        supabase.table("employee_monthly_hours")
        .select("max_hours")
        .eq("emp_name", e_clean)
        .eq("month", m_clean)
        .eq("year", int(year_int))
        .limit(1)
        .execute()
    )
    if res.data and res.data[0].get("max_hours") is not None:
      return float(res.data[0]["max_hours"])
  except Exception:
    pass

  # إذا لم يُسجل للشهر بعد، نأخذ القيمة الافتراضية من جدول employees
  try:
    res_emp = (
        supabase.table("employees")
        .select("max_hours")
        .eq("name", e_clean)
        .limit(1)
        .execute()
    )
    if res_emp.data and res_emp.data[0].get("max_hours") is not None:
      return float(res_emp.data[0]["max_hours"])
  except Exception:
    pass

  return float(fallback_default or 0.0)


def upsert_emp_month_max_hours(emp_name, month_name, year_int, hours_val):
  e_clean = str(emp_name or "").strip()
  m_clean = str(month_name or "").strip()
  if not e_clean or not m_clean:
    return False
  try:
    supabase.table("employee_monthly_hours").upsert(
        {
            "emp_name": e_clean,
            "month": m_clean,
            "year": int(year_int),
            "max_hours": float(hours_val),
        },
        on_conflict="emp_name,month,year",
    ).execute()
    return True
  except Exception:
    return False



# ---------------------------------------------------------
# نظام لغة القائمة الجانبية
# ---------------------------------------------------------
st.sidebar.title("⚙️ Einstellungen")
lang_choice = st.sidebar.radio("Sprache / اللغة:", ["Deutsch", "العربية"])
is_arabic = (lang_choice == "العربية")

if not is_arabic:
    t = {
        "menu": "📌 Hauptmenü",
        "p1": "📋 Mitarbeiter Stundenzettel",
        "p2": "📝 Tägliche Stunden",
        "p3": "🏢 Objekt-Stundenübersicht",
        "p4": "🏢 Orte & Mitarbeiter-Stunden",
        "p5": "👥 Mitarbeiterverwaltung",
        "p6": "📅 Monatsübersicht",
        "p7": "🎫 Einsatz-Tickets",
        "p8": "🚆 Zug-Fahrten (Züge)",
        "p9": "📦 Lager & Material",
        "p10": "👕 Arbeitskleidung",
        "p11": "📊 Gesamtübersicht Mitarbeiter",
        "p12": "🚗 Fuhrparkverwaltung",
        "p13": "🏥 Abwesenheitsverwaltung",
        "p14": "⚠️ Beschwerdeverwaltung",
        "p15": "🗓️ Clean & Care GmbH - Tagesplan & Jahreskalender",
        "emp_label": "Mitarbeiter wählen:",
        "month_label": "Monat auswählen:",
        "year_label": "Jahr auswählen:",
        "save_btn": "💾 Speichern",
        "success_msg": "Erfolgreich gespeichert!",
        "pdf_btn": "📥 PDF herunterladen",
        "sum_label": "Summe:",
        "add_emp": "Neuen Mitarbeiter hinzufügen",
        "del_emp": "Mitarbeiter löschen",
        "add_btn": "Hinzufügen",
        "del_btn": "Löschen",
        "place_label": "Ort / Platz auswählen:",
        "add_place": "Neuen Ort hinzufügen",
        "del_place": "Ort löschen",
        "city_label": "Stadt wählen (المدينة):",
        "all_cities": "Alle Städte",
    }
else:
    t = {
        "menu": "📌 القائمة الرئيسية (Hauptmenü)",
        "p1": "📋 استمارة ساعات العمال (Mitarbeiter Stundenzettel)",
        "p2": "📝 الساعات اليومية (Tägliche Stunden)",
        "p3": "🏢 ملخص ساعات المواقع (Objekt-Stundenübersicht)",
        "p4": "🏢 الأماكن وساعات العمال (Orte & Mitarbeiter)",
        "p5": "👥 إدارة العمال والمدن (Mitarbeiter & Städte)",
        "p6": "📅 ملخص الأشهر (Monatsübersicht)",
        "p7": "🎫 تذاكر المهام (Einsatz-Tickets)",
        "p8": "🚆 جدول القطارات (Zug-Fahrten)",
        "p9": "📦 Lager & Material",
        "p10": "👕 Arbeitskleidung",
        "p11": "📊 Gesamtübersicht Mitarbeiter",
        "p12": "🚗 Fuhrparkverwaltung",
        "p13": "🏥 Abwesenheitsverwaltung",
        "p14": "⚠️ Beschwerdeverwaltung",
        "p15": "🗓️ Clean & Care GmbH - Tagesplan & Jahreskalender",
        "emp_label": "Mitarbeiter wählen:",
        "month_label": "Monat auswählen:",
        "year_label": "Jahr auswählen:",
        "save_btn": "💾 Speichern",
        "success_msg": "Erfolgreich gespeichert!",
        "pdf_btn": "📥 PDF herunterladen",
        "sum_label": "Summe:",
        "add_emp": "Neuen Mitarbeiter hinzufügen",
        "del_emp": "Mitarbeiter löschen",
        "add_btn": "Hinzufügen",
        "del_btn": "Löschen",
        "place_label": "Ort / Platz auswählen:",
        "add_place": "Neuen Ort hinzufügen",
        "del_place": "Ort löschen",
        "city_label": "Stadt wählen (المدينة):",
        "all_cities": "Alle Städte (كل المدن)",
    }

page = st.sidebar.radio(
    t["menu"],
    [
        t["p1"],
        t["p2"],
        t["p3"],
        t["p4"],
        t["p5"],
        t["p6"],
        t["p7"],
        t["p8"],
        t["p9"],
        t["p10"],
        t["p11"],
        t["p12"],
        t["p13"],
        t["p14"],
        t["p15"],
    ],
)


# ---------------------------------------------------------
# دوال طباعة PDF باللغة الألمانية حصراً
# ---------------------------------------------------------

def _fmt_hrs_or_blank(val):
  if val is None:
    return ""
  s = str(val).strip()
  if s in ("", "None", "nan", "NaN"):
    return ""
  try:
    num = float(s.replace(",", "."))
    if num == 0.0:
      return ""
    return f"{num:.2f}"
  except Exception:
    return s


def generate_employee_pdf(emp_name, month_str, year_val, df, total_hours):
  buffer = io.BytesIO()
  doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=30, leftMargin=30, topMargin=30, bottomMargin=30)
  elements = []
  styles = getSampleStyleSheet()
  title_style = ParagraphStyle('TitleStyle', parent=styles['Heading1'], fontSize=14, leading=18, textColor=colors.HexColor("#111111"))

  elements.append(Paragraph("<b>CLEAN & CARE GmbH</b>", title_style))
  elements.append(Paragraph("Am Messezentrum 6, 5020 Salzburg", styles['Normal']))
  elements.append(Spacer(1, 15))
  elements.append(Paragraph(f"<b>Mitarbeiter:</b> {emp_name} &nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp; <b>Monat:</b> {month_str} {year_val}", styles['Normal']))
  elements.append(Spacer(1, 15))

  table_data = [["Datum", "Ort", "Beginn", "Ende", "Pause", "Arbeitszeit (abzgl. Pause)"]]
  for _, row in df.iterrows():
    table_data.append([
        str(row["Datum"]),
        str(row["Ort"] if pd.notna(row["Ort"]) else ""),
        str(row["Beginn"] if pd.notna(row["Beginn"]) else ""),
        str(row["Ende"] if pd.notna(row["Ende"]) else ""),
        str(row["Pause"] if pd.notna(row["Pause"]) else ""),
        _fmt_hrs_or_blank(row.get("Arbeitszeit (abzgl. Pause)", ""))
    ])
  table_data.append(["Summe:", "", "", "", "", f"{total_hours:.2f} St."])

  t_pdf = Table(table_data, colWidths=[50, 100, 70, 70, 70, 180])
  t_pdf.setStyle(TableStyle([
      ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor("#e0e0e0")),
      ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
      ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
      ('BOTTOMPADDING', (0, 0), (-1, 0), 6),
      ('GRID', (0, 0), (-1, -2), 0.5, colors.HexColor("#666666")),
      ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor("#f0f0f0")),
      ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
      ('GRID', (0, -1), (-1, -1), 1, colors.HexColor("#000000")),
  ]))
  elements.append(t_pdf)
  elements.append(Spacer(1, 20))
  signature_data = [
      ["________________________________________", "________________________________________"],
      ["Unterschrift Arbeitnehmer", "Unterschrift Arbeitgeber / GF"],
      ["Datum: ___________________", "Datum: ___________________"]
  ]
  t_sig = Table(signature_data, colWidths=[250, 250])
  t_sig.setStyle(TableStyle([
      ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
      ('FONTNAME', (0, 0), (-1, -1), 'Helvetica'),
      ('FONTSIZE', (0, 0), (-1, -1), 9),
      ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
  ]))
  elements.append(t_sig)
  doc.build(elements)
  buffer.seek(0)
  return buffer.getvalue()


def generate_daily_pdf(emp_name, month_str, year_val, df, total_hours):
  buffer = io.BytesIO()
  doc = SimpleDocTemplate(buffer, pagesize=landscape(A4), rightMargin=20, leftMargin=20, topMargin=30, bottomMargin=30)
  elements = []
  styles = getSampleStyleSheet()
  title_style = ParagraphStyle('TitleStyle', parent=styles['Heading1'], fontSize=13, leading=16, textColor=colors.HexColor("#111111"))

  elements.append(Paragraph("<b>CLEAN & CARE GmbH - Tägliche Arbeitszeiten</b>", title_style))
  elements.append(Paragraph("Am Messezentrum 6, 5020 Salzburg", styles['Normal']))
  elements.append(Spacer(1, 10))
  elements.append(Paragraph(f"<b>Mitarbeiter:</b> {emp_name} &nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp; <b>Monat:</b> {month_str} {year_val}", styles['Normal']))
  elements.append(Spacer(1, 10))

  table_data = [["Tag", "Ort 1", "Std 1", "Pause 1", "Ort 2", "Std 2", "Pause 2", "Ort 3", "Std 3", "Pause 3", "Ort 4", "Std 4", "Pause 4", "Gesamt"]]
  for _, row in df.iterrows():
    table_data.append([
        str(row["Datum"]),
        str(row["Ort 1"] if pd.notna(row.get("Ort 1")) else ""), _fmt_hrs_or_blank(row.get("Hrs1", "")), str(row.get("Pause 1", "")),
        str(row["Ort 2"] if pd.notna(row.get("Ort 2")) else ""), _fmt_hrs_or_blank(row.get("Hrs2", "")), str(row.get("Pause 2", "")),
        str(row["Ort 3"] if pd.notna(row.get("Ort 3")) else ""), _fmt_hrs_or_blank(row.get("Hrs3", "")), str(row.get("Pause 3", "")),
        str(row["Ort 4"] if pd.notna(row.get("Ort 4")) else ""), _fmt_hrs_or_blank(row.get("Hrs4", "")), str(row.get("Pause 4", "")),
        _fmt_hrs_or_blank(row.get("Gesamtstunden", ""))
    ])
  table_data.append(["Summe:", "", "", "", "", "", "", "", "", "", "", "", "", f"{total_hours:.2f} St."])

  t_pdf = Table(table_data, colWidths=[22, 62, 28, 36, 62, 28, 36, 62, 28, 36, 62, 28, 36, 48])
  t_pdf.setStyle(TableStyle([
      ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor("#e0e0e0")),
      ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
      ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
      ('FONTSIZE', (0, 0), (-1, -1), 6.5),
      ('BOTTOMPADDING', (0, 0), (-1, 0), 4),
      ('GRID', (0, 0), (-1, -2), 0.5, colors.HexColor("#666666")),
      ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor("#f0f0f0")),
      ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
      ('GRID', (0, -1), (-1, -1), 1, colors.HexColor("#000000")),
  ]))
  elements.append(t_pdf)
  doc.build(elements)
  buffer.seek(0)
  return buffer.getvalue()


def generate_single_location_pdf(place_name, month_str, year_val, df, total_hours):
  from datetime import date

  buffer = io.BytesIO()
  doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=30, leftMargin=30, topMargin=30, bottomMargin=30)
  elements = []
  styles = getSampleStyleSheet()
  title_style = ParagraphStyle('TitleStyle', parent=styles['Heading1'], fontSize=14, leading=18, textColor=colors.HexColor("#111111"))

  elements.append(Paragraph("<b>CLEAN & CARE GmbH - Objekt-Stundenbericht</b>", title_style))
  elements.append(Paragraph("Am Messezentrum 6, 5020 Salzburg", styles['Normal']))
  elements.append(Spacer(1, 15))
  elements.append(Paragraph(f"<b>Objekt / Ort:</b> {place_name} &nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp; <b>Monat:</b> {month_str} {year_val}", styles['Normal']))
  elements.append(Spacer(1, 15))

  month_map = {
      "Januar": 1, "Februar": 2, "März": 3, "April": 4, "Mai": 5, "Juni": 6,
      "Juli": 7, "August": 8, "September": 9, "Oktober": 10, "November": 11, "Dezember": 12
  }
  weekday_short_de = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]

  def _easter_sunday(y_num: int) -> date:
    a = y_num % 19
    b = y_num // 100
    c = y_num % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(y_num, month, day)

  def _at_holidays(y_num: int) -> set:
    easter = _easter_sunday(y_num)
    return {
        date(y_num, 1, 1),
        date(y_num, 1, 6),
        easter + timedelta(days=1),
        date(y_num, 5, 1),
        easter + timedelta(days=39),
        easter + timedelta(days=50),
        easter + timedelta(days=60),
        date(y_num, 8, 15),
        date(y_num, 10, 26),
        date(y_num, 11, 1),
        date(y_num, 12, 8),
        date(y_num, 12, 25),
        date(y_num, 12, 26),
    }

  m_num = month_map.get(month_str, 10)
  y_int = int(year_val)
  holidays_set = _at_holidays(y_int)

  sunday_holiday_hrs = 0.0
  other_days_hrs = 0.0

  table_data = [["Tag", "Wochentag", "Stunden"]]
  for _, row in df.iterrows():
    tag_str = str(row.get("Tag", "")).strip()
    hrs_val = float(pd.to_numeric(row.get("Stunden", 0.0), errors="coerce") or 0.0)

    wd_str = str(row.get("Wochentag", "")).strip()
    is_sun_or_hol = False

    try:
      day_int = int(float(tag_str))
      dt_obj = date(y_int, m_num, day_int)
      if not wd_str:
        wd_str = weekday_short_de[dt_obj.weekday()]
      is_sun_or_hol = (dt_obj.weekday() == 6) or (dt_obj in holidays_set)
    except Exception:
      if not wd_str:
        wd_str = "-"
      if wd_str == "So":
        is_sun_or_hol = True

    if is_sun_or_hol:
      sunday_holiday_hrs += hrs_val
    else:
      other_days_hrs += hrs_val

    table_data.append([tag_str, wd_str, _fmt_hrs_or_blank(hrs_val)])

  sunday_holiday_hrs = round(sunday_holiday_hrs, 2)
  other_days_hrs = round(other_days_hrs, 2)

  table_data.append(["Sonntag & Feiertage (AT):", "", f"{sunday_holiday_hrs:.2f} St."])
  table_data.append(["Übrige Tage:", "", f"{other_days_hrs:.2f} St."])
  table_data.append(["Gesamtsumme:", "", f"{total_hours:.2f} St."])

  t_pdf = Table(table_data, colWidths=[120, 130, 200])
  t_pdf.setStyle(TableStyle([
      ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor("#e0e0e0")),
      ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
      ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
      ('BOTTOMPADDING', (0, 0), (-1, 0), 6),
      ('GRID', (0, 0), (-1, -4), 0.5, colors.HexColor("#666666")),
      ('BACKGROUND', (0, -3), (-1, -2), colors.HexColor("#f7f7f7")),
      ('FONTNAME', (0, -3), (-1, -2), 'Helvetica-Bold'),
      ('GRID', (0, -3), (-1, -2), 0.5, colors.HexColor("#666666")),
      ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor("#e8e8e8")),
      ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
      ('GRID', (0, -1), (-1, -1), 1, colors.HexColor("#000000")),
  ]))
  elements.append(t_pdf)
  doc.build(elements)
  buffer.seek(0)
  return buffer.getvalue()


def generate_place_pdf(place_name, month_str, year_val, df, total_hours):
  buffer = io.BytesIO()
  doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=30, leftMargin=30, topMargin=30, bottomMargin=30)
  elements = []
  styles = getSampleStyleSheet()
  title_style = ParagraphStyle('TitleStyle', parent=styles['Heading1'], fontSize=14, leading=18, textColor=colors.HexColor("#111111"))

  elements.append(Paragraph("<b>CLEAN & CARE GmbH - Ort-Stundenbericht</b>", title_style))
  elements.append(Paragraph("Am Messezentrum 6, 5020 Salzburg", styles['Normal']))
  elements.append(Spacer(1, 15))
  elements.append(Paragraph(f"<b>Ort:</b> {place_name} &nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp; <b>Monat:</b> {month_str} {year_val}", styles['Normal']))
  elements.append(Spacer(1, 15))

  table_data = [["Mitarbeiter", "Stunden"]]
  for _, row in df.iterrows():
    table_data.append([str(row["Mitarbeiter"]), _fmt_hrs_or_blank(row.get("Stunden", ""))])
  table_data.append(["Gesamtsumme:", f"{total_hours:.2f} St."])

  t_pdf = Table(table_data, colWidths=[250, 200])
  t_pdf.setStyle(TableStyle([
      ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor("#e0e0e0")),
      ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
      ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
      ('BOTTOMPADDING', (0, 0), (-1, 0), 6),
      ('GRID', (0, 0), (-1, -2), 0.5, colors.HexColor("#666666")),
      ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor("#f0f0f0")),
      ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
      ('GRID', (0, -1), (-1, -1), 1, colors.HexColor("#000000")),
  ]))
  elements.append(t_pdf)
  doc.build(elements)
  buffer.seek(0)
  return buffer.getvalue()


def generate_summary_pdf(month_str, year_val, df, total_hours):
  buffer = io.BytesIO()
  doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=30, leftMargin=30, topMargin=30, bottomMargin=30)
  elements = []
  styles = getSampleStyleSheet()
  title_style = ParagraphStyle('TitleStyle', parent=styles['Heading1'], fontSize=14, leading=18, textColor=colors.HexColor("#111111"))

  elements.append(Paragraph("<b>CLEAN & CARE GmbH - Monatsübersicht</b>", title_style))
  elements.append(Paragraph("Am Messezentrum 6, 5020 Salzburg", styles['Normal']))
  elements.append(Spacer(1, 15))
  elements.append(Paragraph(f"<b>Monat:</b> {month_str} {year_val}", styles['Normal']))
  elements.append(Spacer(1, 15))

  table_data = [["Mitarbeiter", "Gesamtstunden"]]
  for _, row in df.iterrows():
    table_data.append([str(row["Mitarbeiter"]), _fmt_hrs_or_blank(row.get("Gesamtstunden", ""))])
  table_data.append(["Gesamtsumme:", f"{total_hours:.2f} St."])

  t_pdf = Table(table_data, colWidths=[250, 200])
  t_pdf.setStyle(TableStyle([
      ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor("#e0e0e0")),
      ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
      ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
      ('BOTTOMPADDING', (0, 0), (-1, 0), 6),
      ('GRID', (0, 0), (-1, -2), 0.5, colors.HexColor("#666666")),
      ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor("#f0f0f0")),
      ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
      ('GRID', (0, -1), (-1, -1), 1, colors.HexColor("#000000")),
  ]))
  elements.append(t_pdf)
  doc.build(elements)
  buffer.seek(0)
  return buffer.getvalue()


def generate_tickets_pdf(month_str, year_val, df, total_hours):
  buffer = io.BytesIO()
  doc = SimpleDocTemplate(
      buffer,
      pagesize=A4,
      rightMargin=30,
      leftMargin=30,
      topMargin=30,
      bottomMargin=30,
  )
  elements = []
  styles = getSampleStyleSheet()

  title_style = ParagraphStyle(
      'TitleStyle',
      parent=styles['Heading1'],
      fontName=PDF_FONT_NAME,
      fontSize=14,
      leading=18,
      textColor=colors.HexColor("#111111"),
  )
  normal_ar_style = ParagraphStyle(
      'NormalAr',
      parent=styles['Normal'],
      fontName=PDF_FONT_NAME,
      fontSize=10,
      leading=13,
  )

  elements.append(Paragraph(shape_ar("CLEAN & CARE GmbH - Einsatz-Tickets Bericht"), title_style))
  elements.append(Paragraph(shape_ar("Am Messezentrum 6, 5020 Salzburg"), normal_ar_style))
  elements.append(Spacer(1, 15))
  elements.append(Paragraph(shape_ar(f"Monat: {month_str} {year_val}"), normal_ar_style))
  elements.append(Spacer(1, 15))

  headers = [shape_ar(h) for h in ["Nr.", "Ticket", "Beginn", "Ende", "Bemerkung", "Stunden"]]
  table_data = [headers]

  row_counter = 1
  for _, row in df.iterrows():
    for i in range(1, 5):
      b_str = str(row.get(f"T{i}_Beginn", "")).strip()
      e_str = str(row.get(f"T{i}_Ende", "")).strip()
      bem_raw = row.get(f"T{i}_Bemerkung", "")
      bem_str = "" if pd.isna(bem_raw) or str(bem_raw).strip().lower() in ("nan", "none") else str(bem_raw).strip()

      if b_str and e_str and b_str.lower() != "nan" and e_str.lower() != "nan":
        net_h = 0.0
        for fmt in ("%H:%M", "%H.%M", "%H"):
          try:
            t1 = datetime.strptime(b_str.replace(".", ":"), fmt)
            t2 = datetime.strptime(e_str.replace(".", ":"), fmt)
            if t2 < t1:
              t2 += timedelta(days=1)
            gh = (t2 - t1).total_seconds() / 3600
            if gh > 0:
              net_h = gh
            break
          except Exception:
            continue

        hrs_cell = f"{_fmt_hrs_or_blank(net_h)} St." if net_h > 0 else ""
        table_data.append([
            str(row_counter),
            shape_ar(f"Ticket {i}"),
            shape_ar(b_str),
            shape_ar(e_str),
            shape_ar(bem_str),
            shape_ar(hrs_cell),
        ])
        row_counter += 1

  table_data.append([
      shape_ar("Summe:"),
      "",
      "",
      "",
      "",
      shape_ar(f"{total_hours:.2f} St."),
  ])

  t_pdf = Table(table_data, colWidths=[35, 60, 65, 65, 175, 100])
  t_pdf.setStyle(TableStyle([
      ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor("#e0e0e0")),
      ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
      ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
      ('FONTNAME', (0, 0), (-1, -1), PDF_FONT_NAME),
      ('FONTSIZE', (0, 0), (-1, -1), 8.5),
      ('BOTTOMPADDING', (0, 0), (-1, 0), 6),
      ('GRID', (0, 0), (-1, -2), 0.5, colors.HexColor("#666666")),
      ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor("#f0f0f0")),
      ('GRID', (0, -1), (-1, -1), 1, colors.HexColor("#000000")),
  ]))
  elements.append(t_pdf)
  doc.build(elements)
  buffer.seek(0)
  return buffer.getvalue()


#-----------------------------------------------
#----train--------------------------------------
#---------------------------------------------

def generate_trains_pdf(emp_name, city_name, month_str, year_val, trains_df, total_hours):
  buffer = io.BytesIO()
  page_w, page_h = landscape(A4)
  top_m, bot_m, left_m, right_m = 14, 14, 14, 14

  doc = SimpleDocTemplate(
      buffer,
      pagesize=landscape(A4),
      rightMargin=right_m,
      leftMargin=left_m,
      topMargin=top_m,
      bottomMargin=bot_m,
  )
  elements = []
  styles = getSampleStyleSheet()

  company_style = ParagraphStyle(
      'TrainsCompanyHeader',
      parent=styles['Heading1'],
      fontSize=12,
      leading=14,
      textColor=colors.HexColor("#111111"),
  )

  elements.append(Paragraph("<b>CLEAN &amp; CARE GmbH</b>", company_style))
  elements.append(Spacer(1, 4))
  elements.append(
      Paragraph(
          f"<b>Mitarbeiter:</b> {emp_name} &nbsp;&nbsp;&nbsp; <b>Stadt:</b> {city_name} &nbsp;&nbsp;&nbsp; <b>Monat:</b> {month_str} {int(year_val)}",
          styles['Normal'],
      )
  )
  elements.append(Spacer(1, 6))

  # إبقاء الأعمدة الفعالة في جدول القطارات فقط
  preferred_cols = ["Datum"]
  for i in range(1, 6):
    for prefix in ("Zug", "Von", "Bis"):
      col_n = f"{prefix} {i}"
      if trains_df is not None and col_n in trains_df.columns:
        preferred_cols.append(col_n)
  if trains_df is not None and "Gesamtstunden" in trains_df.columns:
    preferred_cols.append("Gesamtstunden")

  cols = preferred_cols if len(preferred_cols) > 1 else ["Datum", "Gesamtstunden"]
  table_data = [cols]

  if trains_df is not None and not trains_df.empty:
    for _, r in trains_df.iterrows():
      row_vals = []
      row_has_data = False
      for c in cols:
        val = r.get(c, "")
        if c == "Datum":
          s_val = "" if pd.isna(val) else str(val).strip()
          row_vals.append(s_val)
        elif c == "Gesamtstunden" or str(c).startswith("Hrs"):
          num_v = pd.to_numeric(val, errors="coerce")
          if pd.isna(num_v) or float(num_v) <= 0:
            row_vals.append("")
          else:
            row_vals.append(f"{float(num_v):.2f}")
            row_has_data = True
        else:
          s_val = "" if pd.isna(val) else str(val).strip()
          if s_val.lower() in ("nan", "none", "0", "0.0", "0.00"):
            s_val = ""
          if s_val:
            row_has_data = True
          row_vals.append(s_val)

      if row_has_data:
        table_data.append(row_vals)

  sum_row = [""] * len(cols)
  sum_row[0] = "Gesamt:"
  sum_row[-1] = f"{float(total_hours or 0.0):.2f} St."
  table_data.append(sum_row)

  avail_w = page_w - left_m - right_m
  col_w = max(32, avail_w / max(1, len(cols)))

  header_and_meta_h = 44
  avail_table_h = max(180, page_h - top_m - bot_m - header_and_meta_h)
  total_rows_cnt = max(1, len(table_data))
  row_h = min(16.5, max(10.5, avail_table_h / total_rows_cnt))
  font_sz = 6.0 if len(cols) > 12 else 7.0

  t_pdf = Table(table_data, colWidths=[col_w] * len(cols), rowHeights=[row_h] * total_rows_cnt)
  t_pdf.setStyle(TableStyle([
      ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor("#e0e0e0")),
      ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
      ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
      ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
      ('FONTSIZE', (0, 0), (-1, -1), font_sz),
      ('LEFTPADDING', (0, 0), (-1, -1), 1.5),
      ('RIGHTPADDING', (0, 0), (-1, -1), 1.5),
      ('TOPPADDING', (0, 0), (-1, -1), 1),
      ('BOTTOMPADDING', (0, 0), (-1, -1), 1),
      ('GRID', (0, 0), (-1, -2), 0.5, colors.HexColor("#666666")),
      ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor("#f0f0f0")),
      ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
      ('GRID', (0, -1), (-1, -1), 1, colors.HexColor("#000000")),
  ]))
  elements.append(t_pdf)

  doc.build(elements)
  buffer.seek(0)
  return buffer.getvalue()


#------------------------------------------------
#--neu-------------------------------------------
#------------------------------------------------


def generate_dynamic_combo_pdf(emp_name, city_name, month_str, year_val, dyn_df, total_hours):
  buffer = io.BytesIO()
  page_w, page_h = landscape(A4)
  top_m, bot_m, left_m, right_m = 14, 14, 14, 14

  doc = SimpleDocTemplate(
      buffer,
      pagesize=landscape(A4),
      rightMargin=right_m,
      leftMargin=left_m,
      topMargin=top_m,
      bottomMargin=bot_m,
  )
  elements = []
  styles = getSampleStyleSheet()

  company_style = ParagraphStyle(
      'CompanyOnlyHeader',
      parent=styles['Heading1'],
      fontSize=12,
      leading=14,
      textColor=colors.HexColor("#111111"),
  )

  elements.append(Paragraph("<b>CLEAN &amp; CARE GmbH</b>", company_style))
  elements.append(Spacer(1, 4))
  elements.append(
      Paragraph(
          f"<b>Mitarbeiter:</b> {emp_name} &nbsp;&nbsp;&nbsp; <b>Stadt:</b> {city_name} &nbsp;&nbsp;&nbsp; <b>Monat:</b> {month_str} {int(year_val)}",
          styles['Normal'],
      )
  )
  elements.append(Spacer(1, 6))

  raw_cols = list(dyn_df.columns) if dyn_df is not None and not dyn_df.empty else ["Datum", "Gesamt"]
  cols = [c for c in raw_cols if str(c).strip().lower() != "wochentag"]
  if not cols:
    cols = ["Datum", "Gesamt"]

  table_data = [cols]

  if dyn_df is not None and not dyn_df.empty:
    for _, r in dyn_df.iterrows():
      row_vals = []
      for c in cols:
        val = r.get(c, "")
        if pd.isna(val) or str(val).strip() == "":
          row_vals.append("")
        elif str(c).startswith("Hrs") or str(c) == "Gesamt":
          num_v = pd.to_numeric(val, errors="coerce")
          if pd.isna(num_v) or float(num_v) <= 0:
            row_vals.append("")
          else:
            row_vals.append(f"{float(num_v):.2f}")
        else:
          s_val = str(val).strip()
          if s_val.lower() in ("nan", "none"):
            s_val = ""
          row_vals.append(s_val)
      table_data.append(row_vals)

  sum_row = [""] * len(cols)
  sum_row[0] = "Gesamt:"
  if len(cols) >= 2:
    sum_row[-1] = f"{float(total_hours or 0.0):.2f} St."
  table_data.append(sum_row)

  avail_w = page_w - left_m - right_m
  col_w = max(36, avail_w / max(1, len(cols)))

  # حساب ارتفاع الصف لضمان احتواء الجدول كاملاً في صفحة واحدة
  header_and_meta_h = 44
  avail_table_h = max(200, page_h - top_m - bot_m - header_and_meta_h)
  total_rows_cnt = max(1, len(table_data))
  row_h = min(16.5, max(10.5, avail_table_h / total_rows_cnt))
  font_sz = 6.5 if len(cols) > 10 else 7.5

  t_pdf = Table(table_data, colWidths=[col_w] * len(cols), rowHeights=[row_h] * total_rows_cnt)
  t_pdf.setStyle(TableStyle([
      ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor("#e0e0e0")),
      ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
      ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
      ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
      ('FONTSIZE', (0, 0), (-1, -1), font_sz),
      ('LEFTPADDING', (0, 0), (-1, -1), 2),
      ('RIGHTPADDING', (0, 0), (-1, -1), 2),
      ('TOPPADDING', (0, 0), (-1, -1), 1),
      ('BOTTOMPADDING', (0, 0), (-1, -1), 1),
      ('GRID', (0, 0), (-1, -2), 0.5, colors.HexColor("#666666")),
      ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor("#f0f0f0")),
      ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
      ('GRID', (0, -1), (-1, -1), 1, colors.HexColor("#000000")),
  ]))
  elements.append(t_pdf)

  doc.build(elements)
  buffer.seek(0)
  return buffer.getvalue()



# ---------------------------------------------------------
# الصفحة الأولى: استمارة ساعات العمال (Mitarbeiter Stundenzettel)
# (تبقى مستقلة كما طلبت)
# ---------------------------------------------------------
if page == t["p1"]:
  st.title("📋 Clean & Care GmbH - Stundenzettel")
  st.markdown("**Am Messezentrum 6, 5020 Salzburg**")

  employees_list = load_employees()
  places_list = [""] + load_places()
  
  col1, col2, col3 = st.columns(3)
  with col1:
    selected_employee = st.selectbox(t["emp_label"], employees_list, key="p1_emp")
  with col2:
    selected_month = st.selectbox(t["month_label"], months_list_de, index=default_month_index, key="p1_month")
  with col3:
    selected_year = st.selectbox(t["year_label"], years_list, index=default_year_index, key="p1_year")

  st.subheader(f"Arbeitszeiterfassung für: {selected_employee} ({selected_month} {selected_year})")

  current_emp_df = load_employee_month_hours(selected_employee, selected_month, selected_year)

  edited_df = st.data_editor(
      current_emp_df,
      num_rows="fixed",
      use_container_width=True,
      key=f"p1_table_{selected_employee}_{selected_month}_{selected_year}",
      column_config={
          "Ort": st.column_config.SelectboxColumn("Ort", options=places_list),
      }
  )

  edited_df = edited_df.astype(object)

  total_sum_hours = 0.0
  for index, row in edited_df.iterrows():
    b_str = str(row["Beginn"]).strip()
    e_str = str(row["Ende"]).strip()
    p_input = str(row["Pause"]).strip()

    hrs = 0.0
    break_val = 0.0

    if b_str and e_str and b_str != "nan" and e_str != "nan":
      for fmt in ("%H:%M", "%H.%M", "%H"):
        try:
          t1 = datetime.strptime(b_str.replace(".", ":"), fmt)
          t2 = datetime.strptime(e_str.replace(".", ":"), fmt)
          if t2 < t1:
              t2 += timedelta(days=1)

          gross_hours = (t2 - t1).total_seconds() / 3600
          if gross_hours > 0:
            if p_input and p_input != "nan" and p_input != "":
              try:
                break_val = float(p_input.replace(",", "."))
              except:
                break_val = 0.0
            hrs = max(0.0, gross_hours - break_val)
          break
        except:
          continue

    if break_val > 0:
      edited_df.at[index, "Pause"] = str(break_val)
    else:
      if not p_input or p_input == "nan":
        edited_df.at[index, "Pause"] = ""

    edited_df.at[index, "Arbeitszeit (abzgl. Pause)"] = round(hrs, 2)
    total_sum_hours += hrs

  st.markdown("---")
  c1, c2, c3 = st.columns([2, 1, 1])
  with c1:
    pdf_data = generate_employee_pdf(selected_employee, selected_month, selected_year, edited_df, total_sum_hours)
    st.download_button(t["pdf_btn"], pdf_data, f"Stundenzettel_{selected_employee}_{selected_month}_{selected_year}.pdf", "application/pdf")
  with c2:
    st.metric(t["sum_label"], f"{total_sum_hours:.2f} St.")
  with c3:
    if st.button(t["save_btn"], key="p1_save"):
      save_employee_month_hours(selected_employee, selected_month, selected_year, edited_df)
      st.success(t["success_msg"])

  st.markdown("---")
  sig_col1, sig_col2 = st.columns(2)
  with sig_col1:
    st.text("__________________________________")
    st.text("Unterschrift Arbeitnehmer")
    st.text("Datum: ______________")
  with sig_col2:
    st.text("__________________________________")
    st.text("Unterschrift Arbeitgeber / GF")
    st.text("Datum: ______________")



# ---------------------------------------------------------
# الصفحة الثانية: الساعات اليومية (Tägliche Stunden) - استراحة لكل مكان على حدة
#----------------------------------------------------------

elif page == t["p2"]:
  from datetime import date

  st.title("📝 Clean & Care GmbH - Tägliche Stunden")
  st.markdown("**Am Messezentrum 6, 5020 Salzburg**")

  cities_list = load_cities()

  col_c, col_m, col_y = st.columns(3)
  with col_c:
    selected_city = st.selectbox(t["city_label"], cities_list, key="p2_city_select")
  with col_m:
    daily_month = st.selectbox(t["month_label"], months_list_de, index=default_month_index, key="daily_month_select")
  with col_y:
    daily_year = st.selectbox(t["year_label"], years_list, index=default_year_index, key="daily_year_select")

  city_employees = get_employees_by_city(selected_city)
  city_linked_places = get_places_by_city(selected_city)
  base_city_places = city_linked_places if city_linked_places else load_places()

  col1, col2 = st.columns(2)
  with col1:
    daily_emp = st.selectbox(t["emp_label"], city_employees, key="daily_emp_select") if city_employees else st.warning("Keine Mitarbeiter in dieser Stadt")

  if city_employees:
    st.subheader(f"Tägliche Stunden für: {daily_emp} ({daily_month} {daily_year})")
    clean_emp_name = daily_emp.strip()

    month_num_map = {
        "Januar": 1, "Februar": 2, "März": 3, "April": 4, "Mai": 5, "Juni": 6,
        "Juli": 7, "August": 8, "September": 9, "Oktober": 10, "November": 11, "Dezember": 12
    }
    weekday_short_de = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]

    def get_weekday_label(day_val, month_name, year_num):
      m_idx = month_num_map.get(month_name, 1)
      try:
        d_obj = date(int(year_num), int(m_idx), int(day_val))
        wd = d_obj.weekday()
        w_name = weekday_short_de[wd]
        if wd in (5, 6):
          return f"{w_name} (WE)"
        return w_name
      except Exception:
        return "-"

    # جلب سجل الساعات اليومية مرة واحدة فقط لهذا العامل والشهر والسنة
    raw_content_json = None
    try:
      existing_rows_res = (
          supabase.table("daily_hours")
          .select("content")
          .eq("emp", clean_emp_name)
          .eq("month", daily_month)
          .eq("year", int(daily_year))
          .limit(1)
          .execute()
      )
      if existing_rows_res.data:
        raw_content_json = existing_rows_res.data[0].get("content")
    except Exception:
      raw_content_json = None

    # ==========================================================
    # 💡 التحذير وحساب الساعات المتبقية للعامل هذا الشهر (حسب الشهر والسنة)
    # ==========================================================
    try:
      emp_current_month_hours = 0.0
      if raw_content_json:
        temp_df = pd.DataFrame(json.loads(raw_content_json))
        if "Gesamtstunden" in temp_df.columns:
          emp_current_month_hours = float(
              pd.to_numeric(temp_df["Gesamtstunden"], errors="coerce").fillna(0.0).sum()
          )

      emp_max_limit = get_emp_month_max_hours(
          clean_emp_name, daily_month, int(daily_year), fallback_default=0.0
      )

      if emp_max_limit > 0:
        remaining_hrs = round(emp_max_limit - emp_current_month_hours, 2)

        if remaining_hrs <= 0:
          st.error(
              f"🚨 تنبيه تجاوز الحد ({daily_month} {int(daily_year)}): العامل **{daily_emp}** "
              f"استهلك كامل ساعاته الشهرية! (أنجز {emp_current_month_hours:.2f} من أصل {emp_max_limit:.2f} ساعة)."
          )
        elif remaining_hrs <= 15:
          st.warning(
              f"⚠️ تنبيه قرب انتهاء الساعات ({daily_month} {int(daily_year)}): العامل **{daily_emp}** "
              f"عمل {emp_current_month_hours:.2f} ساعة والمتبقي له **{remaining_hrs:.2f}** ساعة فقط."
          )
        else:
          st.info(
              f"💡 حالة ساعات العامل ({daily_month} {int(daily_year)}): أنجز {emp_current_month_hours:.2f} ساعة | "
              f"متبقي له **{remaining_hrs:.2f}** ساعة لكي يصل إلى حده الأقصى ({emp_max_limit:.2f} ساعة)."
          )
      else:
        st.info(
            f"💡 حالة ساعات العامل ({daily_month} {int(daily_year)}): أنجز {emp_current_month_hours:.2f} ساعة "
            f"(الحد الأقصى لهذا الشهر غير محدد في Supabase)."
        )
    except Exception:
      pass
    # ==========================================================

    def build_daily_hours_df(content_json):
      if content_json:
        try:
          data = json.loads(content_json)
          df = pd.DataFrame(data)

          if "Pause" in df.columns:
            for idx, val in enumerate(df["Pause"]):
              if pd.notna(val) and str(val).strip() != "" and str(val).strip() != "nan":
                if "Pause 1" not in df.columns or pd.isna(df.loc[idx, "Pause 1"]) or str(df.loc[idx, "Pause 1"]).strip() in ["", "nan"]:
                  df.loc[idx, "Pause 1"] = val
            df = df.drop(columns=["Pause"])

          for i in range(1, 5):
            for col_prefix in ["Ort ", "Beginn ", "Ende ", "Pause ", "Hrs"]:
              col_name = f"{col_prefix}{i}" if col_prefix != "Hrs" else f"Hrs{i}"
              if col_name not in df.columns:
                df[col_name] = ""

          df["Wochentag"] = [
              get_weekday_label(r.get("Datum", idx + 1), daily_month, daily_year)
              for idx, r in df.iterrows()
          ]

          cols_order = [
              "Datum", "Wochentag",
              "Ort 1", "Beginn 1", "Ende 1", "Pause 1", "Hrs1",
              "Ort 2", "Beginn 2", "Ende 2", "Pause 2", "Hrs2",
              "Ort 3", "Beginn 3", "Ende 3", "Pause 3", "Hrs3",
              "Ort 4", "Beginn 4", "Ende 4", "Pause 4", "Hrs4",
              "Gesamtstunden"
          ]
          existing_cols = [c for c in cols_order if c in df.columns]
          other_cols = [c for c in df.columns if c not in existing_cols]
          return df[existing_cols + other_cols]
        except Exception:
          pass

      days_data = [
          {
              "Datum": str(day),
              "Wochentag": get_weekday_label(day, daily_month, daily_year),
              "Ort 1": "", "Beginn 1": "", "Ende 1": "", "Pause 1": "", "Hrs1": "",
              "Ort 2": "", "Beginn 2": "", "Ende 2": "", "Pause 2": "", "Hrs2": "",
              "Ort 3": "", "Beginn 3": "", "Ende 3": "", "Pause 3": "", "Hrs3": "",
              "Ort 4": "", "Beginn 4": "", "Ende 4": "", "Pause 4": "", "Hrs4": "",
              "Gesamtstunden": 0.0,
          }
          for day in range(1, 32)
      ]
      return pd.DataFrame(days_data)

    daily_df = build_daily_hours_df(raw_content_json)

    # تضمين أي أماكن موجودة مسبقاً في السجل المحفوظ لتفادي أي تعارض في SelectboxColumn
    existing_saved_places = set()
    for i in range(1, 5):
      col_o = f"Ort {i}"
      if col_o in daily_df.columns:
        for v in daily_df[col_o].dropna():
          s_v = str(v).strip()
          if s_v and s_v.lower() not in ("nan", "none"):
            existing_saved_places.add(s_v)

    places_list = [""] + sorted(set(base_city_places) | existing_saved_places)

    edited_daily_df = st.data_editor(
        daily_df,
        num_rows="fixed",
        use_container_width=True,
        disabled=["Datum", "Wochentag"],
        key=f"daily_table_{clean_emp_name}_{daily_month}_{daily_year}_{selected_city}",
        column_config={
            "Ort 1": st.column_config.SelectboxColumn("Ort 1", options=places_list),
            "Ort 2": st.column_config.SelectboxColumn("Ort 2", options=places_list),
            "Ort 3": st.column_config.SelectboxColumn("Ort 3", options=places_list),
            "Ort 4": st.column_config.SelectboxColumn("Ort 4", options=places_list),
        }
    )

    edited_daily_df = edited_daily_df.astype(object)

    total_daily_sum = 0.0
    for index, row in edited_daily_df.iterrows():
      net_day_total = 0.0

      for i in range(1, 5):
        b_str = str(row.get(f"Beginn {i}", "")).strip()
        e_str = str(row.get(f"Ende {i}", "")).strip()
        p_str = str(row.get(f"Pause {i}", "")).strip()

        hrs = 0.0
        break_val = 0.0

        if b_str and e_str and b_str not in ("nan", "None") and e_str not in ("nan", "None"):
          for fmt in ("%H:%M", "%H.%M", "%H"):
            try:
              t1 = datetime.strptime(b_str.replace(".", ":"), fmt)
              t2 = datetime.strptime(e_str.replace(".", ":"), fmt)
              if t2 < t1:
                t2 += timedelta(days=1)

              gh = (t2 - t1).total_seconds() / 3600
              if gh > 0:
                if p_str and p_str not in ("nan", "None", ""):
                  try:
                    break_val = float(p_str.replace(",", "."))
                  except Exception:
                    break_val = 0.0
                hrs = max(0.0, gh - break_val)
              break
            except Exception:
              continue

        if break_val > 0:
          edited_daily_df.at[index, f"Pause {i}"] = str(break_val)
        elif not p_str or p_str in ("nan", "None"):
          edited_daily_df.at[index, f"Pause {i}"] = ""

        edited_daily_df.at[index, f"Hrs{i}"] = round(hrs, 2) if hrs > 0 else ""
        net_day_total += hrs

      edited_daily_df.at[index, "Gesamtstunden"] = round(net_day_total, 2)
      total_daily_sum += net_day_total

    st.markdown("---")
    col_d1, col_d2, col_d3 = st.columns([2, 1, 1])
    with col_d1:
      pdf_daily_data = generate_daily_pdf(clean_emp_name, daily_month, daily_year, edited_daily_df, total_daily_sum)
      st.download_button(t["pdf_btn"], pdf_daily_data, f"Tägliche_Stunden_{clean_emp_name}_{daily_month}_{daily_year}.pdf", "application/pdf", key="p2_pdf")
    with col_d2:
      if st.button(t["save_btn"], key="p2_save"):
        save_daily_emp_hours(clean_emp_name, daily_month, daily_year, edited_daily_df)
        st.success(t["success_msg"])
        st.rerun()
    with col_d3:
      st.metric(t["sum_label"], f"{total_daily_sum:.2f} St.")


# ---------------------------------------------------------
# الصفحة الثالثة: ملخص ساعات المواقع (Objekt-Stundenübersicht)
# ---------------------------------------------------------
elif page == t["p3"]:
  from datetime import date

  st.title("🏢 Clean & Care GmbH - Objekt-Stundenübersicht")
  st.markdown("**Am Messezentrum 6, 5020 Salzburg**")

  places_list = load_places()
  cities_list = load_cities()

  def get_place_monthly_limit(place_name: str, month_de: str, year_num: int) -> float:
    try:
      res = (
          supabase.table("place_monthly_hours")
          .select("max_hours")
          .eq("place_name", str(place_name).strip())
          .eq("month", month_de)
          .eq("year", int(year_num))
          .limit(1)
          .execute()
      )
      if res.data and len(res.data) > 0:
        val = res.data[0].get("max_hours")
        if val is not None:
          return float(str(val).replace(",", "."))
    except Exception:
      pass
    return 0.0

  def upsert_place_monthly_limit(place_name: str, month_de: str, year_num: int, max_hrs: float) -> None:
    payload = {
        "place_name": str(place_name).strip(),
        "month": month_de,
        "year": int(year_num),
        "max_hours": round(float(max_hrs), 2),
    }
    supabase.table("place_monthly_hours").upsert(
        payload,
        on_conflict="place_name,month,year",
    ).execute()

  col1, col2, col3 = st.columns(3)
  with col1:
    selected_loc_place = st.selectbox(t["place_label"], places_list, key="loc_place_select") if places_list else st.warning("Kein Ort vorhanden")
  with col2:
    loc_month = st.selectbox(t["month_label"], months_list_de, index=default_month_index, key="loc_month_select")
  with col3:
    loc_year = st.selectbox(t["year_label"], years_list, index=default_year_index, key="loc_year_select")

  month_map = {
      "Januar": 1, "Februar": 2, "März": 3, "April": 4, "Mai": 5, "Juni": 6,
      "Juli": 7, "August": 8, "September": 9, "Oktober": 10, "November": 11, "Dezember": 12
  }
  weekday_short_de = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]

  def get_easter_sunday(year_num: int) -> date:
    # خوارزمية غريغوري لحساب أحد الفصح لأي سنة
    a = year_num % 19
    b = year_num // 100
    c = year_num % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year_num, month, day)

  def get_austria_holidays(year_num: int) -> set:
    easter = get_easter_sunday(year_num)
    return {
        date(year_num, 1, 1),                      # Neujahr
        date(year_num, 1, 6),                      # Heilige Drei Könige
        easter + timedelta(days=1),                # Ostermontag
        date(year_num, 5, 1),                      # Staatsfeiertag
        easter + timedelta(days=39),               # Christi Himmelfahrt
        easter + timedelta(days=50),               # Pfingstmontag
        easter + timedelta(days=60),               # Fronleichnam
        date(year_num, 8, 15),                     # Mariä Himmelfahrt
        date(year_num, 10, 26),                    # Nationalfeiertag
        date(year_num, 11, 1),                     # Allerheiligen
        date(year_num, 12, 8),                     # Mariä Empfängnis
        date(year_num, 12, 25),                    # Christtag
        date(year_num, 12, 26),                    # Stefanitag
    }

  m_num = month_map.get(loc_month, 10)
  year_int = int(loc_year)
  days_in_month = pd.Period(f"{year_int}-{m_num}").days_in_month
  at_holidays = get_austria_holidays(year_int)

  if places_list and selected_loc_place:
    clean_selected_place = str(selected_loc_place).strip().lower()
    st.subheader(f"Objekt: {selected_loc_place} ({loc_month} {year_int})")

    try:
      res_rows = supabase.table("daily_hours").select("content").eq("month", loc_month).eq("year", year_int).execute()
      rows = res_rows.data if res_rows.data else []
    except Exception:
      rows = []

    loc_days_data = []
    sunday_and_holiday_sum = 0.0
    regular_days_sum = 0.0

    for d in range(1, days_in_month + 1):
      current_date = date(year_int, m_num, d)
      wd_idx = current_date.weekday()
      wd_label = weekday_short_de[wd_idx]
      is_sunday_or_holiday = (wd_idx == 6) or (current_date in at_holidays)

      day_sum = 0.0
      for row in rows:
        try:
          raw_c = row.get("content")
          if not raw_c:
            continue
          emp_data = json.loads(raw_c) if isinstance(raw_c, str) else raw_c
          df_emp = pd.DataFrame(emp_data)
          for _, r in df_emp.iterrows():
            if str(r.get("Datum", "")).strip() == str(d):
              for i in range(1, 5):
                loc_name = str(r.get(f"Ort {i}", "")).strip()
                if loc_name and loc_name.lower() == clean_selected_place:
                  b_str = str(r.get(f"Beginn {i}", "")).strip()
                  e_str = str(r.get(f"Ende {i}", "")).strip()
                  loc_hrs = 0.0

                  if b_str and e_str and b_str.lower() != "nan" and e_str.lower() != "nan":
                    for fmt in ("%H:%M", "%H.%M", "%H"):
                      try:
                        t1 = datetime.strptime(b_str.replace(".", ":"), fmt)
                        t2 = datetime.strptime(e_str.replace(".", ":"), fmt)
                        if t2 < t1:
                          t2 += timedelta(days=1)
                        gh = (t2 - t1).total_seconds() / 3600
                        if gh > 0:
                          loc_hrs = gh
                          break
                      except Exception:
                        continue

                  p_input = str(r.get(f"Pause {i}", "")).strip()
                  break_val = 0.0
                  if p_input and p_input.lower() not in ["none", "nan", ""]:
                    try:
                      break_val = float(p_input.replace(",", "."))
                    except Exception:
                      break_val = 0.0

                  net_loc_hrs = max(0.0, loc_hrs - break_val)
                  day_sum += net_loc_hrs
        except Exception:
          pass

      rounded_day = round(day_sum, 2)
      if is_sunday_or_holiday:
        sunday_and_holiday_sum += day_sum
      else:
        regular_days_sum += day_sum

      loc_days_data.append({
          "Tag": str(d),
          "Wochentag": wd_label,
          "Stunden": rounded_day
      })

    loc_df = pd.DataFrame(loc_days_data)
    st.dataframe(loc_df, use_container_width=True, hide_index=True)

    sunday_and_holiday_sum = round(sunday_and_holiday_sum, 2)
    regular_days_sum = round(regular_days_sum, 2)
    total_loc_sum = round(sunday_and_holiday_sum + regular_days_sum, 2)

    st.markdown("---")
    m1, m2, m3 = st.columns(3)
    with m1:
      st.metric("Sonntag & Feiertage (AT):", f"{sunday_and_holiday_sum:.2f} St.")
    with m2:
      st.metric("Übrige Tage (Mo–Sa ohne Feiertag):", f"{regular_days_sum:.2f} St.")
    with m3:
      st.metric(t["sum_label"], f"{total_loc_sum:.2f} St.")

    # ==========================================================
    # ⏱️ الحد الشهري لساعات المكان (Monatliches Stundenlimit pro Ort)
    # ==========================================================
    st.markdown("---")
    st.subheader(f"⏱️ الحد الشهري لساعات المكان ({selected_loc_place} - {loc_month} {year_int})")

    current_place_limit = get_place_monthly_limit(selected_loc_place, loc_month, year_int)

    lim_col1, lim_col2 = st.columns([2, 1])
    with lim_col1:
      new_place_limit = st.number_input(
          "الحد الأقصى للساعات بالشهر / Max. Stunden pro Monat:",
          min_value=0.0,
          step=1.0,
          value=float(current_place_limit),
          key=f"p3_place_limit_{selected_loc_place}_{loc_month}_{year_int}",
      )
    with lim_col2:
      st.markdown("<br>", unsafe_allow_html=True)
      if st.button("💾 حفظ الحد الشهري للمكان", key="p3_save_place_limit_btn"):
        try:
          upsert_place_monthly_limit(selected_loc_place, loc_month, year_int, new_place_limit)
          st.cache_data.clear()
          st.success("✅ تم حفظ الحد الشهري للمكان بنجاح!")
          st.rerun()
        except Exception as exc:
          st.error(f"تعذر حفظ الحد الشهري للمكان: {exc}")

    if current_place_limit > 0:
      remaining_place_hrs = round(current_place_limit - total_loc_sum, 2)
      lm1, lm2, lm3 = st.columns(3)
      with lm1:
        st.metric("الحد المسموح / Max. Stunden:", f"{current_place_limit:.2f} St.")
      with lm2:
        st.metric("المسجل بالشهر / Aktuell:", f"{total_loc_sum:.2f} St.")
      with lm3:
        st.metric("المتبقي / Rest:", f"{remaining_place_hrs:+.2f} St.")

      if remaining_place_hrs < 0:
        st.error(f"⚠️ تم تجاوز الحد الشهري للمكان ({selected_loc_place}) بمقدار {abs(remaining_place_hrs):.2f} ساعة.")
      elif remaining_place_hrs <= 15:
        st.warning(f"⏳ الساعات المتبقية للمكان ({selected_loc_place}) قليلة: {remaining_place_hrs:.2f} ساعة.")

    st.markdown("---")
    loc_pdf_data = generate_single_location_pdf(selected_loc_place, loc_month, year_int, loc_df, total_loc_sum)
    st.download_button(t["pdf_btn"], loc_pdf_data, f"Objekt_{selected_loc_place}_{loc_month}_{year_int}.pdf", "application/pdf", key="p3_pdf")

  st.markdown("---")
  add_col, del_col = st.columns(2)
  with add_col:
    st.subheader(t["add_place"])
    new_place_name = st.text_input("Name des neuen Ortes:", key="p3_new_place")
    new_place_cities = st.multiselect(
        "ربط المكان الجديد بالمدن (اختياري / للمشترك اختر الكل):",
        options=cities_list,
        key="p3_new_place_cities",
    )
    if st.button(t["add_btn"], key="p3_add_btn"):
      clean_new_place = new_place_name.strip()
      if clean_new_place:
        if clean_new_place not in places_list:
          places_list.append(clean_new_place)
          save_places(places_list)
        if new_place_cities:
          assign_place_to_cities(clean_new_place, new_place_cities)
        st.cache_data.clear()
        st.success(t["success_msg"])
        st.rerun()
  with del_col:
    st.subheader(t["del_place"])
    if len(places_list) > 0:
      place_to_delete = st.selectbox("Ort löschen:", places_list, key="p3_del_select")
      if st.button(t["del_btn"], key="p3_del_btn"):
        if len(places_list) > 1:
          places_list.remove(place_to_delete)
          save_places(places_list)
          remove_place_from_cities(place_to_delete, cities_list)
          st.cache_data.clear()
          st.success(t["success_msg"])
          st.rerun()
        else:
          st.warning("Es muss mindestens ein Ort bleiben.")

  # ==========================================================
  # 📍 ربط عدة أماكن بمدينة واحدة (اختر الأماكن ثم المدينة)
  # ==========================================================
  st.markdown("---")
  st.subheader("📍 ربط الأماكن بالمدن (Orte einer Stadt zuordnen)")

  c_cty, c_plc = st.columns(2)
  with c_cty:
    target_city = st.selectbox(
        "أولاً: اختر المدينة / Stadt auswählen:",
        [""] + cities_list,
        key="p3_link_city_select",
    )
  with c_plc:
    linked_places_now = [p for p in get_places_by_city(target_city) if p in places_list] if target_city else []

    selected_places_for_city = st.multiselect(
        "ثانياً: اختر الأماكن التابعة لهذه المدينة (يمكن اختيار أكثر من مكان):",
        options=places_list,
        default=linked_places_now,
        key=f"p3_link_places_{target_city}",
    )

  if st.button("💾 حفظ الأماكن المختارة لهذه المدينة", key="p3_save_city_places_btn"):
    if not target_city:
      st.warning("اختر المدينة أولاً.")
    else:
      removed_places = [old_p for old_p in linked_places_now if old_p not in selected_places_for_city]
      if removed_places:
        remove_places_from_city(removed_places, target_city)
      if selected_places_for_city:
        assign_places_to_city(selected_places_for_city, target_city)
      st.success(f"✅ تم حفظ الأماكن المرتبطة بمدينة ({target_city}) بنجاح!")
      st.rerun()


# ---------------------------------------------------------
# الصفحة الرابعة: الأماكن وساعات العمال (Orte & Mitarbeiter-Stunden)
# ---------------------------------------------------------
elif page == t["p4"]:
  st.title("🏢 Clean & Care GmbH - Orte & Mitarbeiter-Stunden")

  places_list = load_places()

  col1, col2, col3 = st.columns(3)
  with col1:
    selected_place = st.selectbox(t["place_label"], places_list, key="p4_place_select") if places_list else st.warning("Kein Ort vorhanden")
  with col2:
    place_month = st.selectbox(t["month_label"], months_list_de, index=default_month_index, key="place_month_select")
  with col3:
    place_year = st.selectbox(t["year_label"], years_list, index=default_year_index, key="place_year_select")

  if places_list and selected_place:
    clean_selected_place = str(selected_place).strip().lower()
    st.subheader(f"Mitarbeiter-Stunden für Ort: {selected_place} ({place_month} {place_year})")

    try:
      res_rows = supabase.table("daily_hours").select("emp, content").eq("month", place_month).eq("year", int(place_year)).execute()
      rows = res_rows.data if res_rows.data else []
    except Exception:
      rows = []

    place_data_rows = []
    for row in rows:
      emp = str(row.get("emp") or "").strip()
      if not emp:
        continue
      try:
        raw_c = row.get("content")
        if not raw_c:
          continue
        emp_data = json.loads(raw_c) if isinstance(raw_c, str) else raw_c
        emp_daily_df = pd.DataFrame(emp_data)
        emp_place_hours = 0.0

        for _, r in emp_daily_df.iterrows():
          # فحص Ort 1 إلى Ort 4 ليشمل المكان الرابع أيضاً
          for i in range(1, 5):
            loc_name = str(r.get(f"Ort {i}", "")).strip()
            b_str = str(r.get(f"Beginn {i}", "")).strip()
            e_str = str(r.get(f"Ende {i}", "")).strip()
            loc_hrs = 0.0

            if b_str and e_str and b_str.lower() != "nan" and e_str.lower() != "nan":
              for fmt in ("%H:%M", "%H.%M", "%H"):
                try:
                  t1 = datetime.strptime(b_str.replace(".", ":"), fmt)
                  t2 = datetime.strptime(e_str.replace(".", ":"), fmt)
                  if t2 < t1:
                    t2 += timedelta(days=1)
                  gh = (t2 - t1).total_seconds() / 3600
                  if gh > 0:
                    loc_hrs = gh
                    break
                except Exception:
                  continue

            # قراءة استراحة هذا الموقع المحددة (Pause 1, 2, 3, 4)
            p_input = str(r.get(f"Pause {i}", "")).strip()
            break_val = 0.0
            if p_input and p_input.lower() not in ["none", "nan", ""]:
              try:
                break_val = float(p_input.replace(",", "."))
              except Exception:
                break_val = 0.0

            # صافي ساعات هذا الموقع (بعد خصم استراحة هذا الموقع فقط)
            net_loc_hrs = max(0.0, loc_hrs - break_val)

            if loc_name.lower() == clean_selected_place and net_loc_hrs > 0:
              emp_place_hours += net_loc_hrs

        if emp_place_hours > 0:
          existing_row = next((r for r in place_data_rows if r["Mitarbeiter"].strip().lower() == emp.lower()), None)
          if existing_row:
            existing_row["Stunden"] = round(existing_row["Stunden"] + emp_place_hours, 2)
          else:
            place_data_rows.append({"Mitarbeiter": emp, "Stunden": round(emp_place_hours, 2)})
      except Exception:
        pass

    if not place_data_rows:
      place_df = pd.DataFrame([{"Mitarbeiter": "Keine Stunden erfasst", "Stunden": 0.0}])
    else:
      place_df = pd.DataFrame(place_data_rows)

    st.dataframe(place_df, use_container_width=True)

    total_place_hours = place_df["Stunden"].astype(float).sum() if not place_df.empty else 0.0

    st.markdown("---")
    col_p1, col_p2 = st.columns([2, 1])
    with col_p1:
      pdf_place_data = generate_place_pdf(selected_place, place_month, place_year, place_df, total_place_hours)
      st.download_button(t["pdf_btn"], pdf_place_data, f"Ort_Report_{selected_place}_{place_month}_{place_year}.pdf", "application/pdf", key="p4_pdf")
    with col_p2:
      st.metric(t["sum_label"], f"{total_place_hours:.2f} St.")

# ---------------------------------------------------------
# الصفحة الخامسة: إدارة العمال والمدن (Mitarbeiterverwaltung & Städte)
# ---------------------------------------------------------
elif page == t["p5"]:
  st.title("👥 Clean & Care GmbH - Mitarbeiter- & Städteverwaltung")

  employees_list = load_employees()
  cities_list = load_cities()

  tab1, tab2, tab3 = st.tabs([
      "Mitarbeiterverwaltung & Stadtzuweisung",
      "Städte verwalten",
      "Monatsstunden verwalten",
  ])

  with tab1:
    if employees_list and cities_list:
      # ---------------------------------------------------------
      # 1. قسم ربط المدينة (تحديث المدينة فقط دون لمس max_hours)
      # ---------------------------------------------------------
      st.subheader("Mitarbeiter-Stadtzuweisung")
      selected_emp_for_city = st.selectbox(
          "Mitarbeiter auswählen:", employees_list, key="assign_emp_city"
      )

      current_city = get_employee_city(selected_emp_for_city)
      current_city_index = (
          cities_list.index(current_city) if current_city in cities_list else 0
      )

      assigned_city = st.selectbox(
          "Stadt auswählen:",
          cities_list,
          index=current_city_index,
          key="assign_city",
      )

      if st.button("Stadtzuweisung speichern"):
        clean_emp = selected_emp_for_city.strip()
        set_employee_city(clean_emp, assigned_city)
        try:
          res_upd = (
              supabase.table("employees")
              .update({"city": assigned_city})
              .eq("name", clean_emp)
              .execute()
          )
          if not res_upd.data:
            supabase.table("employees").insert(
                {"name": clean_emp, "city": assigned_city}
            ).execute()
        except Exception as e:
          st.warning(f"Hinweis zur Datenbank-Synchronisierung: {e}")
        st.success(
            f"Mitarbeiter {clean_emp} wurde erfolgreich der Stadt"
            f" {assigned_city} zugewiesen!"
        )
        st.rerun()

    st.markdown("---")
    # ---------------------------------------------------------
    # 2. إضافة عامل جديد (الاسم + المدينة فقط)
    # ---------------------------------------------------------
    st.subheader("Neuen Mitarbeiter hinzufügen")
    new_emp_name = st.text_input("Name des Mitarbeiters:")
    default_emp_city = st.selectbox(
        "Hauptstadt für neuen Mitarbeiter:", cities_list, key="new_emp_city"
    )

    if st.button("Mitarbeiter hinzufügen", key="add_emp_btn"):
      clean_new_emp = new_emp_name.strip()
      if clean_new_emp and clean_new_emp not in employees_list:
        employees_list.append(clean_new_emp)
        save_employees(employees_list)
        set_employee_city(clean_new_emp, default_emp_city)

        try:
          res_chk = (
              supabase.table("employees")
              .select("name")
              .eq("name", clean_new_emp)
              .limit(1)
              .execute()
          )
          if not res_chk.data:
            supabase.table("employees").insert(
                {"name": clean_new_emp, "city": default_emp_city}
            ).execute()
          else:
            supabase.table("employees").update({"city": default_emp_city}).eq(
                "name", clean_new_emp
            ).execute()
        except Exception as e:
          st.warning(
              f"Mitarbeiter lokal gespeichert, aber DB-Eintrag prüfen: {e}"
          )

        st.success(f"Mitarbeiter {clean_new_emp} erfolgreich hinzugefügt!")
        st.rerun()

    st.markdown("---")
    # ---------------------------------------------------------
    # 3. حذف عامل
    # ---------------------------------------------------------
    st.subheader("Mitarbeiter löschen")
    if len(employees_list) > 0:
      emp_to_delete = st.selectbox(
          "Mitarbeiter auswählen zum Löschen:",
          employees_list,
          key="del_emp_select",
      )
      if st.button("Mitarbeiter löschen", key="del_emp_btn"):
        if len(employees_list) > 1:
          clean_del_emp = emp_to_delete.strip()
          employees_list.remove(emp_to_delete)
          save_employees(employees_list)
          try:
            supabase.table("employees").delete().eq(
                "name", clean_del_emp
            ).execute()
          except Exception:
            pass
          st.success("Mitarbeiter erfolgreich gelöscht!")
          st.rerun()
        else:
          st.warning("Es muss mindestens ein Mitarbeiter bleiben.")

  with tab2:
    st.subheader("Städte hinzufügen & löschen")
    new_city_name = st.text_input("Neue Stadt:")
    if st.button("Stadt hinzufügen", key="add_city_btn"):
      clean_city = new_city_name.strip()
      if clean_city and clean_city not in cities_list:
        cities_list.append(clean_city)
        save_cities(cities_list)
        st.success(f"Stadt {clean_city} erfolgreich hinzugefügt!")
        st.rerun()

    st.markdown("---")
    if len(cities_list) > 0:
      city_to_delete = st.selectbox(
          "Stadt zum Löschen auswählen:", cities_list, key="del_city_select"
      )
      if st.button("Stadt löschen", key="del_city_btn"):
        if len(cities_list) > 1:
          cities_list.remove(city_to_delete)
          save_cities(cities_list)
          st.success("Stadt erfolgreich gelöscht!")
          st.rerun()
        else:
          st.warning("Es muss mindestens eine Stadt bleiben.")

  with tab3:
    st.subheader("Monatsstunden (Soll-Stunden) pro Monat verwalten")

    col_m3, col_y3 = st.columns(2)
    with col_m3:
      sel_m_p5 = st.selectbox(
          t["month_label"],
          months_list_de,
          index=default_month_index,
          key="p5_tab3_month",
      )
    with col_y3:
      sel_y_p5 = st.selectbox(
          t["year_label"],
          years_list,
          index=default_year_index,
          key="p5_tab3_year",
      )

    year_p5_int = int(sel_y_p5)

    # جلب القيم الافتراضية من جدول employees
    emp_base_hours = {}
    try:
      res_base = (
          supabase.table("employees").select("name, max_hours").execute()
      )
      for r_b in res_base.data or []:
        n_b = str(r_b.get("name") or "").strip()
        if n_b:
          emp_base_hours[n_b] = float(r_b.get("max_hours") or 0.0)
    except Exception:
      pass

    # جلب الساعات المحفوظة لهذا الشهر والسنة تحديداً من employee_monthly_hours
    month_saved_hours = {}
    try:
      res_m_hrs = (
          supabase.table("employee_monthly_hours")
          .select("emp_name, max_hours")
          .eq("month", sel_m_p5)
          .eq("year", year_p5_int)
          .execute()
      )
      for r_m in res_m_hrs.data or []:
        n_m = str(r_m.get("emp_name") or "").strip()
        if n_m:
          month_saved_hours[n_m] = float(r_m.get("max_hours") or 0.0)
    except Exception:
      pass

    # بناء جدول لكل العمال في هذا الشهر
    monthly_rows = []
    for emp_item in employees_list:
      clean_e = str(emp_item).strip()
      if not clean_e:
        continue
      # إذا كان الشهر محفوظاً سابقاً نأخذ قيمته، وإلا نأخذ القيمة الافتراضية من employees
      current_hrs_val = month_saved_hours.get(
          clean_e, emp_base_hours.get(clean_e, 0.0)
      )
      monthly_rows.append({
          "Mitarbeiter": clean_e,
          "Soll-Stunden": round(float(current_hrs_val), 2),
          "Status": (
              "Gespeichert"
              if clean_e in month_saved_hours
              else "Standard (employees)"
          ),
      })

    if monthly_rows:
      df_monthly_edit = pd.DataFrame(monthly_rows)
      edited_monthly_df = st.data_editor(
          df_monthly_edit,
          num_rows="fixed",
          use_container_width=True,
          hide_index=True,
          disabled=["Mitarbeiter", "Status"],
          column_config={
              "Mitarbeiter": st.column_config.TextColumn("Mitarbeiter"),
              "Soll-Stunden": st.column_config.NumberColumn(
                  "Soll-Stunden",
                  min_value=0.0,
                  step=1.0,
                  format="%.2f",
              ),
              "Status": st.column_config.TextColumn("Status"),
          },
          key=f"p5_monthly_hours_editor_{sel_m_p5}_{year_p5_int}",
      )

      if st.button(
          f"💾 Monatsstunden für {sel_m_p5} {year_p5_int} speichern",
          type="primary",
          key=f"save_all_monthly_hrs_{sel_m_p5}_{year_p5_int}",
      ):
        records_to_upsert = []
        for _, row_m in edited_monthly_df.iterrows():
          e_name = str(row_m.get("Mitarbeiter") or "").strip()
          h_val = float(
              pd.to_numeric(row_m.get("Soll-Stunden"), errors="coerce") or 0.0
          )
          if e_name:
            records_to_upsert.append({
                "emp_name": e_name,
                "month": sel_m_p5,
                "year": year_p5_int,
                "max_hours": round(h_val, 2),
            })
        try:
          if records_to_upsert:
            supabase.table("employee_monthly_hours").upsert(
                records_to_upsert, on_conflict="emp_name,month,year"
            ).execute()
          st.success(
              f"Monatsstunden für {sel_m_p5} {year_p5_int} erfolgreich"
              " gespeichert!"
          )
          st.rerun()
        except Exception as e:
          st.error(f"Fehler beim Speichern: {e}")
    else:
      st.info("Keine Mitarbeiter vorhanden.")


# ---------------------------------------------------------
# الصفحة السادسة: ملخص الأشهر (Monatsübersicht) - مع خيار "جميع المدن"
# ---------------------------------------------------------
elif page == t["p6"]:
    st.title("📅 Clean & Care GmbH - Monatsübersicht")

    cities_list = [t["all_cities"]] + load_cities()

    col_c, col1, col2 = st.columns(3)
    with col_c:
        summary_city = st.selectbox(t["city_label"], cities_list, key="summary_city_select")
    with col1:
        summary_month = st.selectbox(t["month_label"], months_list_de, index=default_month_index, key="summary_month_select")
    with col2:
        summary_year = st.selectbox(t["year_label"], years_list, index=default_year_index, key="summary_year_select")

    summary_year_int = int(summary_year)

    if summary_city == t["all_cities"]:
        allowed_emps = load_employees()
    else:
        allowed_emps = get_employees_by_city(summary_city)

    # 1. جلب الساعات المحددة لكل عامل لهذا الشهر والسنة تحديداً من employee_monthly_hours
    emp_max_hours_map = {}
    try:
        m_hrs_res = (
            supabase.table("employee_monthly_hours")
            .select("emp_name, max_hours")
            .eq("month", summary_month)
            .eq("year", summary_year_int)
            .execute()
        )
        if m_hrs_res.data:
            for m_row in m_hrs_res.data:
                m_name = str(m_row.get("emp_name") or "").strip()
                m_max = m_row.get("max_hours")
                if m_name and m_max is not None:
                    emp_max_hours_map[m_name] = float(m_max)
    except Exception:
        pass

    # 2. جلب الساعات اليومية من جدول daily_hours
    rows = []
    try:
        res_rows = supabase.table("daily_hours").select("emp, content").eq("month", summary_month).eq("year", summary_year_int).execute()
        rows = res_rows.data if res_rows.data else []
    except Exception:
        rows = []

    # 3. جلب بيانات القطارات وتخزين ساعات وأيام العمل لكل موظف
    zug_hours_per_emp = {}
    zug_days_per_emp = {}
    try:
        zug_res = supabase.table("trains_data").select("emp, content").eq("month", summary_month).eq("year", summary_year_int).execute()
        zug_rows = zug_res.data if zug_res.data else []
        for z_row in zug_rows:
            z_emp = z_row.get("emp")
            if z_emp and z_row.get("content"):
                clean_z_emp = str(z_emp).strip()
                try:
                    z_df = pd.DataFrame(json.loads(z_row["content"]))
                    if "Gesamtstunden" in z_df.columns:
                        z_df["Gesamtstunden"] = pd.to_numeric(z_df["Gesamtstunden"], errors="coerce").fillna(0.0)
                        z_sum = float(z_df["Gesamtstunden"].sum())
                        zug_hours_per_emp[clean_z_emp] = zug_hours_per_emp.get(clean_z_emp, 0.0) + z_sum

                        if "Datum" in z_df.columns:
                            z_df["Datum_Num"] = pd.to_numeric(z_df["Datum"], errors="coerce")
                            z_worked = z_df[z_df["Gesamtstunden"] > 0]["Datum_Num"].dropna().tolist()
                            zug_days_per_emp.setdefault(clean_z_emp, []).extend(z_worked)
                except Exception:
                    pass
    except Exception:
        pass

    summary_data = []
    total_company_hours = 0.0

    emp_daily_days_map = {}
    emp_daily_hours_map = {}

    for row in rows:
        emp = row.get("emp")
        if not emp:
            continue
        clean_emp_name = str(emp).strip()
        if clean_emp_name not in allowed_emps:
            continue

        try:
            emp_data = json.loads(row["content"])
            emp_daily_df = pd.DataFrame(emp_data)

            if "Gesamtstunden" in emp_daily_df.columns:
                emp_daily_df["Gesamtstunden"] = pd.to_numeric(emp_daily_df["Gesamtstunden"], errors="coerce").fillna(0.0)
                emp_daily_total = float(emp_daily_df["Gesamtstunden"].sum())
                emp_daily_hours_map[clean_emp_name] = emp_daily_hours_map.get(clean_emp_name, 0.0) + emp_daily_total

                if "Datum" in emp_daily_df.columns:
                    emp_daily_df["Datum_Num"] = pd.to_numeric(emp_daily_df["Datum"], errors="coerce")
                    worked_days = emp_daily_df[emp_daily_df["Gesamtstunden"] > 0]["Datum_Num"].dropna().tolist()
                    emp_daily_days_map.setdefault(clean_emp_name, []).extend(worked_days)
        except Exception:
            pass

    all_target_emps = sorted(set(list(emp_daily_hours_map.keys()) + list(zug_hours_per_emp.keys())))

    for clean_emp_name in all_target_emps:
        if clean_emp_name not in allowed_emps:
            continue

        emp_daily_total = emp_daily_hours_map.get(clean_emp_name, 0.0)
        emp_zug_total = zug_hours_per_emp.get(clean_emp_name, 0.0)
        total_emp_combined = emp_daily_total + emp_zug_total

        if total_emp_combined > 0:
            all_worked_days = emp_daily_days_map.get(clean_emp_name, []) + zug_days_per_emp.get(clean_emp_name, [])
            last_work_date = str(int(max(all_worked_days))) if all_worked_days else "-"

            max_limit = emp_max_hours_map.get(clean_emp_name)
            if max_limit is not None:
                remaining = round(max_limit - total_emp_combined, 2)
                max_display = round(max_limit, 2)
            else:
                remaining = "-"
                max_display = "-"

            summary_data.append({
                "Mitarbeiter": clean_emp_name,
                "Stunden bis": last_work_date,
                "Gesamtstunden": round(total_emp_combined, 2),
                "Max Stunden": max_display,
                "Verbleibende Stunden": remaining
            })
            total_company_hours += total_emp_combined

    if not summary_data:
        summary_df = pd.DataFrame([{
            "Mitarbeiter": "Keine Stunden erfasst",
            "Stunden bis": "-",
            "Gesamtstunden": 0.0,
            "Max Stunden": 0.0,
            "Verbleibende Stunden": 0.0
        }])
    else:
        summary_df = pd.DataFrame(summary_data)

    st.dataframe(summary_df, use_container_width=True, hide_index=True)
    st.markdown("---")

    col_s1, col_s2 = st.columns([2, 1])
    with col_s1:
        pdf_summary_data = generate_summary_pdf(summary_month, summary_year, summary_df, total_company_hours)
        st.download_button(t["pdf_btn"], pdf_summary_data, f"Monatsübersicht_{summary_month}_{summary_year}.pdf", "application/pdf", key="p6_pdf")
    with col_s2:
        st.metric("Gesamtsumme:", f"{total_company_hours:.2f} St.")

# ---------------------------------------------------------
# الصفحة السابعة: تذاكر المهام (Einsatz-Tickets)
# ---------------------------------------------------------
elif page == t["p7"]:
  st.title("🎫 Clean & Care GmbH - Einsatz-Tickets")
  st.markdown("**Am Messezentrum 6, 5020 Salzburg**")

  places_list = [""] + load_places()

  col1, col2, col3 = st.columns(3)
  with col1:
    ticket_month = st.selectbox(t["month_label"], months_list_de, index=default_month_index, key="ticket_month_select")
  with col2:
    ticket_year = st.selectbox(t["year_label"], years_list, index=default_year_index, key="ticket_year_select")
  with col3:
    selected_main_place = st.selectbox("Einsatzort auswählen:", places_list, key="main_place_select")

  if not selected_main_place:
    st.warning("⚠️ Bitte wähle zuerst einen Einsatzort aus, um die Tickets anzuzeigen.")
  else:
    clean_place = selected_main_place.strip()
    st.subheader(f"Monats-Tickets ({clean_place} - {ticket_month} {ticket_year})")

    cache_key = f"tickets_cache_{clean_place}_{ticket_month}_{ticket_year}"

    if cache_key not in st.session_state:
      loaded_df = None
      try:
        res = (
            supabase.table("tickets_data")
            .select("content")
            .eq("place", clean_place)
            .eq("month", ticket_month)
            .eq("year", int(ticket_year))
            .limit(1)
            .execute()
        )
        if res.data and len(res.data) > 0 and res.data[0].get("content"):
          raw_c = res.data[0]["content"]
          parsed = json.loads(raw_c) if isinstance(raw_c, str) else raw_c
          loaded_df = pd.DataFrame(parsed).fillna("")
      except Exception:
        loaded_df = None

      if loaded_df is None or len(loaded_df) != 50 or "T1_Nr" not in loaded_df.columns:
        data_dict = {
            "T1_Nr": [""] * 50, "T1_Beginn": [""] * 50, "T1_Ende": [""] * 50, "T1_Bemerkung": [""] * 50,
            "T2_Nr": [""] * 50, "T2_Beginn": [""] * 50, "T2_Ende": [""] * 50, "T2_Bemerkung": [""] * 50,
            "T3_Nr": [""] * 50, "T3_Beginn": [""] * 50, "T3_Ende": [""] * 50, "T3_Bemerkung": [""] * 50,
            "T4_Nr": [""] * 50, "T4_Beginn": [""] * 50, "T4_Ende": [""] * 50, "T4_Bemerkung": [""] * 50,
            "Netto-Stunden": [0.0] * 50
        }
        loaded_df = pd.DataFrame(data_dict)

      st.session_state[cache_key] = loaded_df

    tickets_df = st.session_state[cache_key]

    edited_tickets_df = st.data_editor(
        tickets_df,
        num_rows="fixed",
        use_container_width=True,
        disabled=["Netto-Stunden"],
        key=f"tickets_table_{clean_place}_{ticket_month}_{ticket_year}"
    )

    edited_tickets_df = edited_tickets_df.astype(object)

    total_tickets_sum = 0.0
    for index, row in edited_tickets_df.iterrows():
      row_net = 0.0
      for i in range(1, 5):
        b_str = str(row.get(f"T{i}_Beginn", "")).strip()
        e_str = str(row.get(f"T{i}_Ende", "")).strip()

        if b_str and e_str and b_str.lower() not in ("nan", "none") and e_str.lower() not in ("nan", "none"):
          for fmt in ("%H:%M", "%H.%M", "%H"):
            try:
              t1 = datetime.strptime(b_str.replace(".", ":"), fmt)
              t2 = datetime.strptime(e_str.replace(".", ":"), fmt)
              if t2 < t1:
                t2 += timedelta(days=1)
              gh = (t2 - t1).total_seconds() / 3600
              if gh > 0:
                row_net += gh
              break
            except Exception:
              continue

      edited_tickets_df.at[index, "Netto-Stunden"] = round(row_net, 2)
      total_tickets_sum += row_net

    st.markdown("---")
    col_t1, col_t2, col_t3 = st.columns([2, 1, 1])
    with col_t1:
      pdf_tickets_data = generate_tickets_pdf(ticket_month, ticket_year, edited_tickets_df, total_tickets_sum)
      st.download_button(
          t["pdf_btn"],
          pdf_tickets_data,
          f"Tickets_{clean_place}_{ticket_month}_{ticket_year}.pdf",
          "application/pdf",
          key="p7_pdf_btn"
      )
    with col_t2:
      if st.button("💾 Speichern / حفظ", key="tickets_save_btn"):
        try:
          clean_save_df = edited_tickets_df.fillna("")
          content_str = clean_save_df.to_json(orient="records", force_ascii=False)
          existing = (
              supabase.table("tickets_data")
              .select("place")
              .eq("place", clean_place)
              .eq("month", ticket_month)
              .eq("year", int(ticket_year))
              .limit(1)
              .execute()
          )
          if existing.data and len(existing.data) > 0:
            supabase.table("tickets_data").update({"content": content_str}).eq("place", clean_place).eq("month", ticket_month).eq("year", int(ticket_year)).execute()
          else:
            supabase.table("tickets_data").insert({
                "place": clean_place,
                "month": ticket_month,
                "year": int(ticket_year),
                "content": content_str
            }).execute()

          st.session_state[cache_key] = clean_save_df
          st.success("Erfolgreich gespeichert! / تم الحفظ بنجاح")
        except Exception as e:
          st.error(f"Fehler beim Speichern: {e}")
    with col_t3:
      st.metric("Gesamtsumme:", f"{total_tickets_sum:.2f} St.")




# ---------------------------------------------------------
# الصفحة الثامنة: جدول القطارات (Zug-Fahrten) - مربوطة بالمدن
# ---------------------------------------------------------
elif page == t["p8"]:
  import calendar
  from datetime import timedelta

  st.title("🚆 Clean & Care GmbH - Zug-Fahrten")
  st.markdown("**Am Messezentrum 6, 5020 Salzburg**")

  cities_list = load_cities()

  col_c, col_m, col_y = st.columns(3)
  with col_c:
    train_city = st.selectbox(t["city_label"], cities_list, key="train_city_select")
  with col_m:
    train_month = st.selectbox(t["month_label"], months_list_de, index=default_month_index, key="train_month_select")
  with col_y:
    train_year = st.selectbox(t["year_label"], years_list, index=default_year_index, key="train_year_select")

  city_employees = get_employees_by_city(train_city)

  col_emp, _ = st.columns([1, 2])
  with col_emp:
    train_emp = (
        st.selectbox(t["emp_label"], city_employees, key="train_emp_select")
        if city_employees
        else st.warning("Keine Mitarbeiter in dieser Stadt")
    )

  def _calc_slot_hours(v_val, b_val):
    v_str = str(v_val or "").strip()
    b_str = str(b_val or "").strip()
    if not v_str or not b_str or v_str.lower() in ("nan", "none") or b_str.lower() in ("nan", "none"):
      return 0.0
    for fmt in ("%H:%M", "%H.%M", "%H"):
      try:
        t1 = datetime.strptime(v_str.replace(".", ":"), fmt)
        t2 = datetime.strptime(b_str.replace(".", ":"), fmt)
        if t2 < t1:
          t2 += timedelta(days=1)
        diff = (t2 - t1).total_seconds() / 3600.0
        return diff if diff > 0 else 0.0
      except Exception:
        continue
    return 0.0

  def _extract_day_night_from_df(df_obj):
    d_sum = 0.0
    n_sum = 0.0
    if df_obj is None or df_obj.empty:
      return 0.0, 0.0, 0.0
    for _, r in df_obj.iterrows():
      for idx in (1, 2, 3):
        d_sum += _calc_slot_hours(r.get(f"Von {idx}", ""), r.get(f"Bis {idx}", ""))
      for idx in (4, 5):
        n_sum += _calc_slot_hours(r.get(f"Von {idx}", ""), r.get(f"Bis {idx}", ""))
    d_sum = round(d_sum, 2)
    n_sum = round(n_sum, 2)
    t_sum = round(d_sum + n_sum, 2)
    return d_sum, n_sum, t_sum

  months_map_de = {
      "Januar": 1,
      "Februar": 2,
      "März": 3,
      "April": 4,
      "Mai": 5,
      "Juni": 6,
      "Juli": 7,
      "August": 8,
      "September": 9,
      "Oktober": 10,
      "November": 11,
      "Dezember": 12,
  }
  m_num = months_map_de.get(train_month, 10)
  try:
    days_count = calendar.monthrange(int(train_year), m_num)[1]
  except Exception:
    days_count = 31

  if city_employees and train_emp:
    st.subheader(f"Zug-Fahrten für: {train_emp} ({train_month} {train_year})")

    trains_options = ["", "Zug 1", "Zug 2", "Zug 3", "Zug 4", "Zug 5"]

    existing_data = []
    try:
      res = (
          supabase.table("trains_data")
          .select("*")
          .eq("emp", train_emp)
          .eq("month", train_month)
          .eq("year", int(train_year))
          .execute()
      )
      existing_data = res.data if res.data else []
    except Exception as e:
      st.warning(f"Hinweis: {e}")

    saved_df = None
    if existing_data and "content" in existing_data[0]:
      try:
        content_json = json.loads(existing_data[0]["content"])
        saved_df = pd.DataFrame(content_json)
      except Exception:
        pass

    if saved_df is not None and not saved_df.empty:
      default_trains_df = saved_df
      for i in range(1, 6):
        if f"Zug {i}" not in default_trains_df.columns:
          default_trains_df[f"Zug {i}"] = ""
        if f"Von {i}" not in default_trains_df.columns:
          default_trains_df[f"Von {i}"] = ""
        if f"Bis {i}" not in default_trains_df.columns:
          default_trains_df[f"Bis {i}"] = ""
      if "Tagstunden" not in default_trains_df.columns:
        default_trains_df["Tagstunden"] = 0.0
      if "Nachtstunden" not in default_trains_df.columns:
        default_trains_df["Nachtstunden"] = 0.0
      if "Gesamtstunden" not in default_trains_df.columns:
        default_trains_df["Gesamtstunden"] = 0.0
    else:
      trains_rows = []
      for day in range(1, days_count + 1):
        row_data = {"Datum": str(day)}
        for i in range(1, 6):
          row_data[f"Zug {i}"] = ""
          row_data[f"Von {i}"] = ""
          row_data[f"Bis {i}"] = ""
        row_data["Tagstunden"] = 0.0
        row_data["Nachtstunden"] = 0.0
        row_data["Gesamtstunden"] = 0.0
        trains_rows.append(row_data)
      default_trains_df = pd.DataFrame(trains_rows)

    edited_trains_df = st.data_editor(
        default_trains_df,
        num_rows="fixed",
        use_container_width=True,
        key=f"trains_table_{train_emp}_{train_month}_{train_year}",
        column_config={
            "Zug 1": st.column_config.SelectboxColumn("Zug 1", options=trains_options),
            "Zug 2": st.column_config.SelectboxColumn("Zug 2", options=trains_options),
            "Zug 3": st.column_config.SelectboxColumn("Zug 3", options=trains_options),
            "Zug 4": st.column_config.SelectboxColumn("Zug 4", options=trains_options),
            "Zug 5": st.column_config.SelectboxColumn("Zug 5", options=trains_options),
        },
    )

    edited_trains_df = edited_trains_df.astype(object)

    emp_day_sum = 0.0
    emp_night_sum = 0.0
    total_trains_sum = 0.0

    for index, row in edited_trains_df.iterrows():
      day_part_hrs = 0.0
      night_part_hrs = 0.0

      for i in (1, 2, 3):
        day_part_hrs += _calc_slot_hours(row.get(f"Von {i}", ""), row.get(f"Bis {i}", ""))

      for i in (4, 5):
        night_part_hrs += _calc_slot_hours(row.get(f"Von {i}", ""), row.get(f"Bis {i}", ""))

      row_total = day_part_hrs + night_part_hrs
      emp_day_sum += day_part_hrs
      emp_night_sum += night_part_hrs
      total_trains_sum += row_total

      edited_trains_df.at[index, "Tagstunden"] = round(day_part_hrs, 2)
      edited_trains_df.at[index, "Nachtstunden"] = round(night_part_hrs, 2)
      edited_trains_df.at[index, "Gesamtstunden"] = round(row_total, 2)

    emp_day_sum = round(emp_day_sum, 2)
    emp_night_sum = round(emp_night_sum, 2)
    total_trains_sum = round(total_trains_sum, 2)

    col_b1, col_b2 = st.columns([1.5, 1.5])

    with col_b1:
      if st.button("💾 Speichern", type="primary", key="save_trains_btn"):
        try:
          content_str = json.dumps(edited_trains_df.to_dict(orient="list"), ensure_ascii=False)
          supabase.table("trains_data").upsert({
              "emp": train_emp,
              "month": train_month,
              "year": int(train_year),
              "content": content_str,
          }).execute()
          st.success("Zugstunden erfolgreich gespeichert.")
        except Exception as e:
          st.error(f"Fehler beim Speichern: {e}")

    with col_b2:
      pdf_trains_data = generate_trains_pdf(
          train_emp, train_city, train_month, int(train_year), edited_trains_df, total_trains_sum
      )
      st.download_button(
          label=t["pdf_btn"],
          data=pdf_trains_data,
          file_name=f"Zugstunden_{train_emp}_{train_month}_{int(train_year)}.pdf",
          mime="application/pdf",
          key="p8_trains_pdf_btn",
      )

    st.markdown("#### Mitarbeiter-Übersicht")
    emp_m1, emp_m2, emp_m3 = st.columns(3)
    with emp_m1:
      st.metric("Tagstunden (1–3):", f"{emp_day_sum:.2f} St.")
    with emp_m2:
      st.metric("Nachtstunden (4–5):", f"{emp_night_sum:.2f} St.")
    with emp_m3:
      st.metric("Gesamtsumme:", f"{total_trains_sum:.2f} St.")

  # ==========================================================
  # Zugstunden nach Stadt + Mitarbeiter-Tabelle (nur aktive)
  # ==========================================================
  st.markdown("---")
  st.subheader(f"Zugstunden nach Stadt ({train_month} {int(train_year)})")

  cities_for_trains = [""] + load_cities()
  selected_train_city = st.selectbox(
      "Stadt auswählen:",
      cities_for_trains,
      key="p8_city_workers_summary_select",
  )

  if selected_train_city:
    clean_city = str(selected_train_city).strip()
    city_emp_list = [str(e).strip() for e in get_employees_by_city(clean_city) if str(e).strip()]

    try:
      res_all_trains = (
          supabase.table("trains_data")
          .select("emp, content")
          .eq("month", train_month)
          .eq("year", int(train_year))
          .execute()
      )
      month_train_rows = res_all_trains.data if res_all_trains.data else []
    except Exception:
      month_train_rows = []

    emp_hours_map = {}
    for t_row in month_train_rows:
      emp_n = str(t_row.get("emp") or "").strip()
      if not emp_n:
        continue
      raw_c = t_row.get("content")
      if not raw_c:
        continue
      try:
        parsed_c = json.loads(raw_c) if isinstance(raw_c, str) else raw_c
        df_c = pd.DataFrame(parsed_c)
        d_h, n_h, t_h = _extract_day_night_from_df(df_c)
        emp_hours_map[emp_n] = (d_h, n_h, t_h)
      except Exception:
        pass

    workers_summary_rows = []
    all_workers_day_sum = 0.0
    all_workers_night_sum = 0.0
    all_workers_total_sum = 0.0

    for emp_name in city_emp_list:
      d_val, n_val, t_val = emp_hours_map.get(emp_name, (0.0, 0.0, 0.0))
      if t_val <= 0:
        continue
      all_workers_day_sum += d_val
      all_workers_night_sum += n_val
      all_workers_total_sum += t_val
      workers_summary_rows.append({
          "Mitarbeiter": emp_name,
          "Tagstunden (1–3)": f"{d_val:.2f} St.",
          "Nachtstunden (4–5)": f"{n_val:.2f} St.",
          "Gesamtstunden": f"{t_val:.2f} St.",
      })

    all_workers_day_sum = round(all_workers_day_sum, 2)
    all_workers_night_sum = round(all_workers_night_sum, 2)
    all_workers_total_sum = round(all_workers_total_sum, 2)

    if workers_summary_rows:
      df_city_workers = pd.DataFrame(workers_summary_rows)
      st.dataframe(df_city_workers, use_container_width=True, hide_index=True)
    else:
      st.info("Keine aktiven Zugstunden für Mitarbeiter in dieser Stadt vorhanden.")

    st.markdown(f"#### Gesamtsumme ({clean_city})")
    tot_c1, tot_c2, tot_c3 = st.columns(3)
    with tot_c1:
      st.metric("Tagstunden gesamt:", f"{all_workers_day_sum:.2f} St.")
    with tot_c2:
      st.metric("Nachtstunden gesamt:", f"{all_workers_night_sum:.2f} St.")
    with tot_c3:
      st.metric("Gesamtstunden:", f"{all_workers_total_sum:.2f} St.")

#---------------------------------------------
#Lager
#---------------------------------------------
elif page == t["p9"]:
  st.title("📦 Clean & Care GmbH - Lager- & Materialverwaltung")
  st.markdown("**Am Messezentrum 6, 5020 Salzburg**")

  # تحميل بيانات المخزون الرئيسي مرة واحدة في session_state
  if "main_inv_cache" not in st.session_state:
    try:
      res_inv = supabase.table("inventory").select("*").order("id").execute()
      st.session_state["main_inv_cache"] = res_inv.data if res_inv.data else []
    except Exception as e:
      st.error(f"Fehler beim Laden des Lagers: {e}")
      st.session_state["main_inv_cache"] = []

  # تحميل بيانات توزيع الأماكن مرة واحدة في session_state
  if "place_inv_cache" not in st.session_state:
    try:
      res_p_all = supabase.table("place_inventory").select("*").execute()
      st.session_state["place_inv_cache"] = res_p_all.data if res_p_all.data else []
    except Exception as e:
      st.error(f"Fehler beim Laden der Objektdaten: {e}")
      st.session_state["place_inv_cache"] = []

  inventory_data = st.session_state["main_inv_cache"]

  # =========================================================
  # الجزء الأول: الجدول الرئيسي للمخزون (70 سطراً)
  # =========================================================
  st.subheader("1. Hauptlager (70 Zeilen)")

  rows_list = []
  for i in range(70):
    if i < len(inventory_data):
      item = inventory_data[i]
      rows_list.append({
          "Nr.": i + 1,
          "Materialname": str(item.get("material") or "").strip(),
          "Kategorie": str(item.get("category") or "").strip(),
          "Gesamtbestand": int(item.get("gesamtbestand") or 0),
          "Aktueller Bestand": int(item.get("aktueller_bestand") or 0),
      })
    else:
      rows_list.append({
          "Nr.": i + 1,
          "Materialname": "",
          "Kategorie": "",
          "Gesamtbestand": 0,
          "Aktueller Bestand": 0,
      })

  inv_df = pd.DataFrame(rows_list)

  edited_inv_df = st.data_editor(
      inv_df,
      num_rows="fixed",
      use_container_width=True,
      disabled=["Nr.", "Aktueller Bestand"],
      key="main_inventory_70_table",
  )

  if st.button("💾 Hauptlager speichern", key="save_main_inv_btn"):
    try:
      distributed_map = {}
      for d_item in st.session_state.get("place_inv_cache", []):
        m_key = str(d_item.get("material") or "").strip()
        if m_key:
          distributed_map[m_key] = distributed_map.get(m_key, 0) + int(d_item.get("menge") or 0)

      seen_materials = set()
      to_insert = []

      for _, row in edited_inv_df.iterrows():
        mat_name = str(row["Materialname"]).strip()
        if mat_name and mat_name.lower() != "nan" and mat_name not in seen_materials:
          seen_materials.add(mat_name)
          ges_val = int(row["Gesamtbestand"]) if pd.notna(row["Gesamtbestand"]) else 0
          already_dist = distributed_map.get(mat_name, 0)
          akt_val = max(0, ges_val - already_dist)

          to_insert.append({
              "material": mat_name,
              "category": str(row["Kategorie"]).strip(),
              "gesamtbestand": ges_val,
              "aktueller_bestand": akt_val,
          })

      supabase.table("inventory").delete().neq("id", 0).execute()
      if to_insert:
        res_ins = supabase.table("inventory").insert(to_insert).execute()
        st.session_state["main_inv_cache"] = res_ins.data if res_ins.data else to_insert
      else:
        st.session_state["main_inv_cache"] = []

      st.success("Hauptlager erfolgreich gespeichert und Bestände synchronisiert!")
      st.rerun()
    except Exception as e:
      st.error(f"Fehler beim Speichern: {e}")

  st.markdown("---")

  # =========================================================
  # الجزء الثاني: توزيع المواد على الأماكن والخصم التلقائي
  # =========================================================
  st.subheader("2. Materialverteilung auf Objekte / Orte")

  places_list = [""] + load_places()
  selected_objekt = st.selectbox("Objekt / Ort auswählen:", places_list, key="inv_place_select")

  if selected_objekt:
    clean_objekt = str(selected_objekt).strip()
    saved_materials_map = {}
    for item in st.session_state.get("main_inv_cache", []):
      m_name = str(item.get("material") or "").strip()
      if m_name:
        saved_materials_map[m_name] = int(item.get("aktueller_bestand") or 0)

    material_options = [""] + [f"{m} (Verfügbar: {qty})" for m, qty in saved_materials_map.items()]

    with st.container():
      st.markdown(f"**Material an `{clean_objekt}` ausgeben:**")
      c1, c2, c3 = st.columns([2, 1, 1])
      with c1:
        chosen_option = st.selectbox("Material auswählen:", material_options, key="dist_mat_select")
      with c2:
        dist_qty = st.number_input("Menge:", min_value=1, value=1, step=1, key="dist_qty_input")
      with c3:
        st.write("")
        st.write("")
        if st.button("➕ Hinzufügen & vom Lager abziehen", key="add_to_place_btn"):
          if chosen_option:
            chosen_mat = chosen_option.split(" (Verfügbar:")[0].strip()
            try:
              res_m = supabase.table("inventory").select("*").eq("material", chosen_mat).limit(1).execute()
              if res_m.data:
                db_item = res_m.data[0]
                current_stock = int(db_item.get("aktueller_bestand") or 0)
                mat_cat = str(db_item.get("category") or "").strip()

                if current_stock >= dist_qty:
                  new_stock = current_stock - int(dist_qty)
                  supabase.table("inventory").update({"aktueller_bestand": new_stock}).eq("id", db_item["id"]).execute()

                  # تحديث الكاش الرئيسي للمخزون
                  for m_cache in st.session_state.get("main_inv_cache", []):
                    if str(m_cache.get("material") or "").strip() == chosen_mat:
                      m_cache["aktueller_bestand"] = new_stock
                      break

                  res_p = (
                      supabase.table("place_inventory")
                      .select("*")
                      .eq("place", clean_objekt)
                      .eq("material", chosen_mat)
                      .limit(1)
                      .execute()
                  )
                  if res_p.data:
                    old_qty = int(res_p.data[0].get("menge") or 0)
                    updated_qty = old_qty + int(dist_qty)
                    supabase.table("place_inventory").update({"menge": updated_qty}).eq("id", res_p.data[0]["id"]).execute()

                    for p_cache in st.session_state.get("place_inv_cache", []):
                      if (
                          str(p_cache.get("place") or "").strip() == clean_objekt
                          and str(p_cache.get("material") or "").strip() == chosen_mat
                      ):
                        p_cache["menge"] = updated_qty
                        break
                  else:
                    new_p_row = {
                        "place": clean_objekt,
                        "material": chosen_mat,
                        "category": mat_cat,
                        "menge": int(dist_qty),
                    }
                    res_p_ins = supabase.table("place_inventory").insert(new_p_row).execute()
                    inserted_p = res_p_ins.data[0] if res_p_ins.data else new_p_row
                    st.session_state["place_inv_cache"].append(inserted_p)

                  st.success(f"{dist_qty}x {chosen_mat} wurde an {clean_objekt} zugewiesen und vom Lager abgezogen!")
                  st.rerun()
                else:
                  st.error(f"Nicht genug Bestand im Lager! Verfügbar: {current_stock}")
              else:
                st.warning("Bitte speichern Sie das Hauptlager zuerst, bevor Sie Material verteilen.")
            except Exception as e:
              st.error(f"Fehler bei der Verteilung: {e}")

    # عرض جدول المواد المستلمة لهذا المكان من الكاش المحدّث
    st.markdown(f"**Bereits erhaltene Materialien in `{clean_objekt}`:**")
    obj_rows = [
        {
            "Materialname": str(r.get("material") or "").strip(),
            "Kategorie": str(r.get("category") or "").strip(),
            "Erhaltene Menge": int(r.get("menge") or 0),
        }
        for r in st.session_state.get("place_inv_cache", [])
        if str(r.get("place") or "").strip() == clean_objekt
    ]
    if obj_rows:
      place_items_df = pd.DataFrame(obj_rows)
      st.dataframe(place_items_df, use_container_width=True, hide_index=True)
    else:
      st.info("Für dieses Objekt wurden noch keine Materialien eingetragen.")


#---------------------------------------------------
#kleidung
#---------------------------------------------------

elif page == t["p10"]:
  from datetime import date

  st.title("👕 Clean & Care GmbH - Arbeitskleidung")
  st.markdown("**Am Messezentrum 6, 5020 Salzburg**")

  shoe_and_cloth_sizes = [
      "",
      "XS", "S", "M", "L", "XL", "XXL", "XXXL", "4XL",
      "40", "41", "42", "43", "44", "45"
  ]

  # تحميل بيانات المخزون مرة واحدة في session_state
  if "cloth_inv_cache" not in st.session_state:
    try:
      res_cloth = supabase.table("clothing_inventory").select("*").order("id").execute()
      st.session_state["cloth_inv_cache"] = res_cloth.data if res_cloth.data else []
    except Exception as e:
      st.error(f"Fehler beim Laden des Kleiderlagers: {e}")
      st.session_state["cloth_inv_cache"] = []

  clothing_data = st.session_state["cloth_inv_cache"]

  # =========================================================
  # 1. جدول مخزون الملابس الرئيسي (XS-4XL ومقاسات الأحذية 40-45)
  # =========================================================
  st.subheader("1. Kleiderlager (Bestand nach Größe)")

  max_display_rows = max(25, len(clothing_data) + 5)
  cloth_rows = []
  for i in range(max_display_rows):
    if i < len(clothing_data):
      item = clothing_data[i]
      cloth_rows.append({
          "Nr.": i + 1,
          "Kleidungsstück": str(item.get("item_name") or "").strip(),
          "Größe": str(item.get("size") or "").strip(),
          "Gesamtbestand": int(item.get("gesamtbestand") or 0),
          "Aktueller Bestand": int(item.get("aktueller_bestand") or 0),
      })
    else:
      cloth_rows.append({
          "Nr.": i + 1,
          "Kleidungsstück": "",
          "Größe": "",
          "Gesamtbestand": 0,
          "Aktueller Bestand": 0,
      })

  cloth_df = pd.DataFrame(cloth_rows)

  edited_cloth_df = st.data_editor(
      cloth_df,
      num_rows="fixed",
      use_container_width=True,
      disabled=["Nr.", "Aktueller Bestand"],
      key="clothing_inventory_table",
      column_config={
          "Größe": st.column_config.SelectboxColumn(
              "Größe", options=shoe_and_cloth_sizes
          )
      }
  )

  if st.button("💾 Kleiderlager speichern", key="save_clothing_btn"):
    try:
      dist_cloth_map = {}
      if "all_emp_cloth_cache" in st.session_state:
        emp_cloth_rows = st.session_state["all_emp_cloth_cache"]
      else:
        res_all_emp_cloth = supabase.table("employee_clothing").select("item_name, size, menge").execute()
        emp_cloth_rows = res_all_emp_cloth.data if res_all_emp_cloth.data else []

      for d in emp_cloth_rows:
        k = (str(d.get("item_name") or "").strip(), str(d.get("size") or "").strip())
        dist_cloth_map[k] = dist_cloth_map.get(k, 0) + int(d.get("menge") or 0)

      seen_items = set()
      to_insert = []

      for _, row in edited_cloth_df.iterrows():
        c_name = str(row["Kleidungsstück"]).strip()
        c_size = str(row["Größe"]).strip()
        if c_name and c_name.lower() != "nan" and (c_name, c_size) not in seen_items:
          seen_items.add((c_name, c_size))
          ges_val = int(row["Gesamtbestand"]) if pd.notna(row["Gesamtbestand"]) else 0
          already_given = dist_cloth_map.get((c_name, c_size), 0)
          akt_val = max(0, ges_val - already_given)

          to_insert.append({
              "item_name": c_name,
              "size": c_size,
              "gesamtbestand": ges_val,
              "aktueller_bestand": akt_val
          })

      supabase.table("clothing_inventory").delete().neq("id", 0).execute()
      if to_insert:
        res_inserted = supabase.table("clothing_inventory").insert(to_insert).execute()
        st.session_state["cloth_inv_cache"] = res_inserted.data if res_inserted.data else to_insert
      else:
        st.session_state["cloth_inv_cache"] = []

      st.success("Kleiderlager erfolgreich gespeichert!")
      st.rerun()
    except Exception as e:
      st.error(f"Fehler beim Speichern: {e}")

  st.markdown("---")

  # =========================================================
  # 2. تسليم الملابس والأحذية للعمال حسب المدينة والعامل
  # =========================================================
  st.subheader("2. Kleidung an Mitarbeiter ausgeben")

  if "all_emp_cloth_cache" not in st.session_state:
    try:
      res_all_ec = supabase.table("employee_clothing").select("*").order("id", desc=True).execute()
      st.session_state["all_emp_cloth_cache"] = res_all_ec.data if res_all_ec.data else []
    except Exception as e:
      st.error(f"Fehler beim Laden der Mitarbeiterkleidung: {e}")
      st.session_state["all_emp_cloth_cache"] = []

  cities_list = [""] + load_cities()
  selected_city_cloth = st.selectbox("Stadt auswählen:", cities_list, key="cloth_city_select")

  if selected_city_cloth:
    city_emps = get_employees_by_city(selected_city_cloth)
    if not city_emps:
      city_emps = load_employees()

    selected_emp_cloth = st.selectbox("Mitarbeiter auswählen:", [""] + city_emps, key="cloth_emp_select")

    if selected_emp_cloth:
      clean_emp = selected_emp_cloth.strip()

      cloth_options = [""]
      cloth_lookup = {}
      for item in st.session_state.get("cloth_inv_cache", []):
        c_name = str(item.get("item_name") or "").strip()
        c_size = str(item.get("size") or "").strip()
        c_qty = int(item.get("aktueller_bestand") or 0)
        if c_name:
          label = f"{c_name} | Größe: {c_size} (Verfügbar: {c_qty})"
          cloth_options.append(label)
          cloth_lookup[label] = item

      st.markdown(f"**Kleidung an `{clean_emp}` ({selected_city_cloth}) ausgeben:**")
      c1, c2, c3, c4 = st.columns([2.5, 1, 1.2, 1.3])
      with c1:
        chosen_cloth_label = st.selectbox("Kleidungsstück & Größe:", cloth_options, key="cloth_item_select")
      with c2:
        cloth_qty = st.number_input("Menge:", min_value=1, value=1, step=1, key="cloth_qty_input")
      with c3:
        issue_date = st.date_input("Datum:", value=date.today(), key="cloth_date_input")
      with c4:
        st.write("")
        st.write("")
        if st.button("➕ Hinzufügen & abziehen", key="give_cloth_btn"):
          if chosen_cloth_label and chosen_cloth_label in cloth_lookup:
            try:
              db_item = cloth_lookup[chosen_cloth_label]
              current_stock = int(db_item.get("aktueller_bestand") or 0)

              if current_stock >= cloth_qty:
                new_stock = current_stock - int(cloth_qty)
                supabase.table("clothing_inventory").update({"aktueller_bestand": new_stock}).eq("id", db_item["id"]).execute()

                new_rec = {
                    "employee_name": clean_emp,
                    "city": selected_city_cloth,
                    "item_name": db_item["item_name"],
                    "size": db_item["size"],
                    "menge": int(cloth_qty),
                    "ausgabedatum": issue_date.strftime("%d.%m.%Y")
                }
                supabase.table("employee_clothing").insert(new_rec).execute()

                for cached_item in st.session_state.get("cloth_inv_cache", []):
                  if cached_item.get("id") == db_item.get("id"):
                    cached_item["aktueller_bestand"] = new_stock
                    break

                st.session_state["all_emp_cloth_cache"].insert(0, new_rec)
                st.success(f"{cloth_qty}x {db_item['item_name']} ({db_item['size']}) an {clean_emp} ausgegeben!")
                st.rerun()
              else:
                st.error(f"Nicht genug Bestand! Verfügbar: {current_stock}")
            except Exception as e:
              st.error(f"Fehler bei der Ausgabe: {e}")

      st.markdown(f"**Bereits erhaltene Kleidung von `{clean_emp}`:**")
      emp_items = [
          r for r in st.session_state.get("all_emp_cloth_cache", [])
          if str(r.get("employee_name") or "").strip() == clean_emp
      ]
      if emp_items:
        emp_c_df = pd.DataFrame(emp_items)[["item_name", "size", "menge", "ausgabedatum"]]
        emp_c_df.columns = ["Kleidungsstück", "Größe", "Menge", "Datum"]
        st.dataframe(emp_c_df, use_container_width=True, hide_index=True)
      else:
        st.info("Dieser Mitarbeiter hat noch keine Arbeitskleidung erhalten.")



#----------------------------------------------------------
#----------------------------------------------------------
#----------------------------------------------------------

elif page == t["p11"]:
  import calendar
  from datetime import date

  st.title(t["p11"])
  st.markdown("**Am Messezentrum 6, 5020 Salzburg**")

  cities_list = load_cities()
  col_c, col_m, col_y = st.columns(3)
  with col_c:
    sel_city = st.selectbox(t["city_label"], cities_list, key="p11_city_select")
  with col_m:
    sel_month = st.selectbox(t["month_label"], months_list_de, index=default_month_index, key="p11_month_select")
  with col_y:
    sel_year = st.selectbox(t["year_label"], years_list, index=default_year_index, key="p11_year_select")

  city_emps = get_employees_by_city(sel_city)
  sel_emp = (
      st.selectbox(t["emp_label"], city_emps, key="p11_emp_select")
      if city_emps
      else st.warning("Keine Mitarbeiter in dieser Stadt")
  )

  if city_emps and sel_emp:
    clean_emp = str(sel_emp).strip()
    year_int = int(sel_year)
    month_idx = months_list_de.index(sel_month) + 1 if sel_month in months_list_de else 1
    days_cnt = calendar.monthrange(year_int, month_idx)[1]
    weekday_short_de = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]

    st.subheader(f"{clean_emp} ({sel_month} {year_int})")

    def _calc_net_hrs(start_s, end_s, pause_s=""):
      s1 = str(start_s or "").strip()
      s2 = str(end_s or "").strip()
      if not s1 or not s2 or s1.lower() in ("nan", "none", "") or s2.lower() in ("nan", "none", ""):
        return 0.0
      for fmt in ("%H:%M", "%H.%M", "%H"):
        try:
          t_start = datetime.strptime(s1.replace(".", ":"), fmt)
          t_end = datetime.strptime(s2.replace(".", ":"), fmt)
          if t_end < t_start:
            t_end += timedelta(days=1)
          gross = (t_end - t_start).total_seconds() / 3600.0
          if gross > 0:
            p_val = 0.0
            p_txt = str(pause_s or "").strip()
            if p_txt and p_txt.lower() not in ("nan", "none", ""):
              try:
                p_val = float(p_txt.replace(",", "."))
              except Exception:
                p_val = 0.0
            return round(max(0.0, gross - p_val), 2)
          break
        except Exception:
          continue
      return 0.0

    def _extract_train_day_night_hrs(df_obj):
      t_day = 0.0
      t_night = 0.0
      if df_obj is None or df_obj.empty:
        return 0.0, 0.0, 0.0

      for _, r_t in df_obj.iterrows():
        for idx_d in (1, 2, 3):
          d_val = _calc_net_hrs(r_t.get(f"Von {idx_d}", ""), r_t.get(f"Bis {idx_d}", ""), "")
          if d_val > 0:
            t_day += d_val

        for idx_n in (4, 5):
          n_val = _calc_net_hrs(r_t.get(f"Von {idx_n}", ""), r_t.get(f"Bis {idx_n}", ""), "")
          if n_val > 0:
            t_night += n_val

      t_day = round(t_day, 2)
      t_night = round(t_night, 2)
      t_total = round(t_day + t_night, 2)
      return t_day, t_night, t_total

    dh_df = pd.DataFrame()
    try:
      res_dh = (
          supabase.table("daily_hours")
          .select("content")
          .eq("emp", clean_emp)
          .eq("month", sel_month)
          .eq("year", year_int)
          .limit(1)
          .execute()
      )
      if res_dh.data and res_dh.data[0].get("content"):
        raw_dh = res_dh.data[0]["content"]
        parsed_dh = json.loads(raw_dh) if isinstance(raw_dh, str) else raw_dh
        dh_df = pd.DataFrame(parsed_dh)
    except Exception:
      dh_df = pd.DataFrame()

    tr_df = pd.DataFrame()
    try:
      res_tr = (
          supabase.table("trains_data")
          .select("content")
          .eq("emp", clean_emp)
          .eq("month", sel_month)
          .eq("year", year_int)
          .limit(1)
          .execute()
      )
      if res_tr.data and res_tr.data[0].get("content"):
        raw_tr = res_tr.data[0]["content"]
        parsed_tr = json.loads(raw_tr) if isinstance(raw_tr, str) else raw_tr
        tr_df = pd.DataFrame(parsed_tr)
    except Exception:
      tr_df = pd.DataFrame()

    day_entries = {d: [] for d in range(1, days_cnt + 1)}
    all_worked_labels = []
    seen_labels = set()

    if not dh_df.empty:
      for _, r in dh_df.iterrows():
        try:
          d_num = int(float(str(r.get("Datum", "")).strip()))
        except Exception:
          continue
        if 1 <= d_num <= days_cnt:
          for i in range(1, 5):
            hrs_v = _calc_net_hrs(r.get(f"Beginn {i}", ""), r.get(f"Ende {i}", ""), r.get(f"Pause {i}", ""))
            if hrs_v <= 0:
              hrs_v = float(pd.to_numeric(r.get(f"Hrs{i}", r.get(f"Hrs {i}", 0.0)), errors="coerce") or 0.0)
            if hrs_v > 0:
              raw_loc = str(r.get(f"Ort {i}", "") or "").strip()
              loc_name = raw_loc if raw_loc and raw_loc.lower() not in ("nan", "none") else ""
              day_entries[d_num].append((loc_name, round(hrs_v, 2)))
              if loc_name and loc_name not in seen_labels:
                seen_labels.add(loc_name)
                all_worked_labels.append(loc_name)

    if not tr_df.empty:
      for _, r in tr_df.iterrows():
        try:
          d_num = int(float(str(r.get("Datum", "")).strip()))
        except Exception:
          continue
        if 1 <= d_num <= days_cnt:
          day_train_day_hrs = 0.0
          day_train_night_hrs = 0.0

          for i in (1, 2, 3):
            day_train_day_hrs += _calc_net_hrs(r.get(f"Von {i}", ""), r.get(f"Bis {i}", ""), "")

          for i in (4, 5):
            day_train_night_hrs += _calc_net_hrs(r.get(f"Von {i}", ""), r.get(f"Bis {i}", ""), "")

          if day_train_day_hrs > 0:
            d_hrs_rounded = round(day_train_day_hrs, 2)
            day_entries[d_num].append(("Zug 1", d_hrs_rounded))
            if "Zug 1" not in seen_labels:
              seen_labels.add("Zug 1")
              all_worked_labels.append("Zug 1")

          if day_train_night_hrs > 0:
            n_hrs_rounded = round(day_train_night_hrs, 2)
            day_entries[d_num].append(("Zug 2", n_hrs_rounded))
            if "Zug 2" not in seen_labels:
              seen_labels.add("Zug 2")
              all_worked_labels.append("Zug 2")

    max_slots = max((len(v) for v in day_entries.values()), default=0)

    table_rows = []
    grand_total_hrs = 0.0

    for d in range(1, days_cnt + 1):
      entries_today = day_entries[d]
      day_net_total = round(sum(h for _, h in entries_today), 2)

      if day_net_total <= 0:
        continue

      dt_obj = date(year_int, month_idx, d)
      wd_name = weekday_short_de[dt_obj.weekday()]
      if dt_obj.weekday() == 6:
        wd_name = "So (WE)"
      elif dt_obj.weekday() == 5:
        wd_name = "Sa (WE)"

      row_dict = {
          "Datum": str(d),
          "Wochentag": wd_name,
      }

      for slot_idx in range(1, max_slots + 1):
        if slot_idx <= len(entries_today):
          lbl_name, hrs_val = entries_today[slot_idx - 1]
          row_dict[f"Ort {slot_idx}"] = lbl_name
          row_dict[f"Hrs {slot_idx}"] = round(hrs_val, 2)
        else:
          row_dict[f"Ort {slot_idx}"] = ""
          row_dict[f"Hrs {slot_idx}"] = None

      grand_total_hrs += day_net_total
      row_dict["Gesamt"] = day_net_total
      table_rows.append(row_dict)

    grand_total_hrs = round(grand_total_hrs, 2)

    if max_slots > 0 and table_rows:
      combo_df = pd.DataFrame(table_rows)

      place_select_options = [""] + sorted(set(load_places() + all_worked_labels + ["Zug 1", "Zug 2"]))
      col_cfg = {}
      disabled_cols = ["Datum", "Wochentag", "Gesamt"]
      for slot_idx in range(1, max_slots + 1):
        col_cfg[f"Ort {slot_idx}"] = st.column_config.SelectboxColumn(
            f"Ort {slot_idx}",
            options=place_select_options,
        )
        col_cfg[f"Hrs {slot_idx}"] = st.column_config.NumberColumn(
            f"Hrs {slot_idx}",
            format="%.2f",
        )
      col_cfg["Gesamt"] = st.column_config.NumberColumn("Gesamt", format="%.2f")

      edited_combo_df = st.data_editor(
          combo_df,
          num_rows="fixed",
          use_container_width=True,
          disabled=disabled_cols,
          column_config=col_cfg,
          key=f"p11_combo_editor_{clean_emp}_{sel_month}_{year_int}",
      )

      recalc_total = 0.0
      for idx_r, r_val in edited_combo_df.iterrows():
        s_day = 0.0
        for slot_idx in range(1, max_slots + 1):
          h_cell = pd.to_numeric(r_val.get(f"Hrs {slot_idx}"), errors="coerce")
          if pd.notna(h_cell) and float(h_cell) > 0:
            s_day += float(h_cell)
        s_day = round(s_day, 2)
        edited_combo_df.at[idx_r, "Gesamt"] = s_day if s_day > 0 else None
        recalc_total += s_day

      recalc_total = round(recalc_total, 2)
      pdf_export_df = edited_combo_df
      final_sum_val = recalc_total
    else:
      pdf_export_df = pd.DataFrame(columns=["Datum", "Wochentag", "Gesamt"])
      final_sum_val = 0.0
      st.info("Keine Stunden für diesen Mitarbeiter in diesem Monat gefunden.")

    _, selected_emp_night_hrs, selected_emp_train_total = _extract_train_day_night_hrs(tr_df)
    emp_only_night_sum = round(selected_emp_night_hrs, 2) if selected_emp_train_total > 0 else 0.0

    st.markdown("---")
    c_pdf, c_night, c_sum = st.columns([2, 1, 1])
    with c_pdf:
      pdf_bytes = generate_dynamic_combo_pdf(clean_emp, sel_city, sel_month, year_int, pdf_export_df, final_sum_val)
      st.download_button(
          label=t["pdf_btn"],
          data=pdf_bytes,
          file_name=f"Kombi_{clean_emp}_{sel_month}_{year_int}.pdf",
          mime="application/pdf",
          key="p11_pdf_btn",
      )
    with c_night:
      st.metric("Nachtstunden (Zug 2):", f"{emp_only_night_sum:.2f} St.")
    with c_sum:
      st.metric(t["sum_label"], f"{final_sum_val:.2f} St.")



# ==========================================================
# 🚗 Fuhrparkverwaltung (إدارة أسطول السيارات)
# ==========================================================
elif page == t["p12"]:
  from datetime import date

  st.title("🚗 Clean & Care GmbH - Fuhrparkverwaltung")
  st.markdown("**Am Messezentrum 6, 5020 Salzburg**")

  today_date = date.today()
  tomorrow_date = today_date + timedelta(days=1)
  is_monday_today = (today_date.weekday() == 0)

  def _safe_float(val, default=None):
    if val is None or str(val).strip() == "" or str(val).lower() in ("none", "nan"):
      return default
    try:
      return float(str(val).replace(",", ".").strip())
    except Exception:
      return default

  def _safe_date(val):
    if not val or str(val).strip() == "" or str(val).lower() in ("none", "nan"):
      return None
    try:
      return date.fromisoformat(str(val).strip()[:10])
    except Exception:
      return None

  def load_fleet_vehicles():
    try:
      res = supabase.table("fleet_vehicles").select("*").order("plate_number").execute()
      return res.data if res.data else []
    except Exception as exc:
      st.error(f"تعذر قراءة جدول السيارات (fleet_vehicles): {exc}")
      return []

  def load_fleet_logs(limit_rows: int = 30):
    try:
      res = (
          supabase.table("fleet_logs")
          .select("*, fleet_vehicles(plate_number, vehicle_name)")
          .order("created_at", desc=True)
          .limit(limit_rows)
          .execute()
      )
      return res.data if res.data else []
    except Exception:
      return []

  def add_fleet_log(vehicle_id: int, event_type: str, driver: str, km_val, note_text: str):
    payload = {
        "vehicle_id": int(vehicle_id),
        "event_type": event_type,
        "driver_name": (driver or "").strip(),
        "km_reading": float(km_val) if km_val is not None else None,
        "notes": (note_text or "").strip(),
    }
    supabase.table("fleet_logs").insert(payload).execute()

  vehicles = load_fleet_vehicles()

  # ----------------------------------------------------------
  # 🔔 لوحة التنبيهات الفورية للمواعيد وفحص الاثنين
  # ----------------------------------------------------------
  st.subheader("🔔 التنبيهات الفورية للمواعيد (Termine & Hinweise)")

  if is_monday_today:
    st.info("🧹 اليوم هو **الاثنين**: موعد فحص نظافة السيارات اليومي (**Montags-Sauberkeitscheck**).")

  alerts_found = False
  for v in vehicles:
    plate = v.get("plate_number", "")
    v_name = v.get("vehicle_name", "")
    label_v = f"{v_name} ({plate})" if v_name else plate

    cur_km = _safe_float(v.get("current_km"), 0.0)
    oil_km = _safe_float(v.get("next_oil_change_km"), None)
    oil_warn_km = _safe_float(v.get("oil_warn_km_threshold"), 500.0) or 500.0
    oil_dt = _safe_date(v.get("next_oil_change_date"))
    srv_dt = _safe_date(v.get("next_service_date"))
    pk_dt = _safe_date(v.get("pickerl_due_date"))
    last_clean = _safe_date(v.get("last_clean_check_date"))
    clean_stat = (v.get("clean_check_status") or "Offen").strip()

    # تنبيه غيار الزيت قبل بيوم (بالتاريخ أو بقرب الكيلومتر)
    if oil_dt == tomorrow_date:
      alerts_found = True
      st.warning(f"🛢️ تنبيه غيار زيت: غداً ({tomorrow_date.isoformat()}) موعد غيار الزيت للسيارة **{label_v}**.")
    elif oil_dt is not None and oil_dt < today_date:
      alerts_found = True
      st.error(f"🛢️ متأخر غيار الزيت: موعد غيار الزيت للسيارة **{label_v}** كان بتاريخ {oil_dt.isoformat()}.")

    if oil_km is not None:
      km_left = oil_km - cur_km
      if km_left <= 0:
        alerts_found = True
        st.error(f"🛢️ حان وقت غيار الزيت بالكيلومتر للسيارة **{label_v}** (الحالي: {cur_km:.0f} كم / المستهدف: {oil_km:.0f} كم).")
      elif km_left <= oil_warn_km:
        alerts_found = True
        st.warning(f"🛢️ اقتراب موعد غيار الزيت للسيارة **{label_v}**: متبقي **{km_left:.0f} كم** فقط (المستهدف: {oil_km:.0f} كم).")

    # تنبيه الـ Pickerl والصيانة خلال 14 يوماً أو متأخر
    if pk_dt is not None:
      days_to_pk = (pk_dt - today_date).days
      if days_to_pk < 0:
        alerts_found = True
        st.error(f"📄 انتهى أو تأخر موعد الـ **Pickerl** للسيارة **{label_v}** ({pk_dt.isoformat()}).")
      elif days_to_pk <= 14:
        alerts_found = True
        st.warning(f"📄 اقتراب موعد الـ **Pickerl** للسيارة **{label_v}** خلال {days_to_pk} يوم ({pk_dt.isoformat()}).")

    if srv_dt is not None:
      days_to_srv = (srv_dt - today_date).days
      if days_to_srv < 0:
        alerts_found = True
        st.error(f"🔧 تأخر موعد الصيانة للسيارة **{label_v}** ({srv_dt.isoformat()}).")
      elif days_to_srv <= 7:
        alerts_found = True
        st.warning(f"🔧 اقتراب موعد الصيانة للسيارة **{label_v}** خلال {days_to_srv} يوم ({srv_dt.isoformat()}).")

    if is_monday_today and (last_clean != today_date or clean_stat != "OK"):
      alerts_found = True
      st.warning(f"🧹 فحص نظافة يوم الاثنين مطلوب للسيارة **{label_v}** (الحالة الحالية: {clean_stat}).")

  if not alerts_found and not is_monday_today:
    st.success("✅ لا توجد تنبيهات عاجلة اليوم لجميع السيارات.")

  # ----------------------------------------------------------
  # 📋 جدول ملخص السيارات
  # ----------------------------------------------------------
  st.markdown("---")
  st.subheader("📋 نظرة عامة على الأسطول (Fahrzeugübersicht)")

  if vehicles:
    summary_rows = []
    for v in vehicles:
      cur_km = _safe_float(v.get("current_km"), 0.0)
      oil_km = _safe_float(v.get("next_oil_change_km"), None)
      rest_oil_km = round(oil_km - cur_km, 1) if oil_km is not None else None
      summary_rows.append({
          "Kennzeichen": v.get("plate_number", ""),
          "Fahrzeug": v.get("vehicle_name", ""),
          "Fahrer": v.get("driver_name", ""),
          "Status": v.get("status", ""),
          "KM-Stand": cur_km,
          "Ölwechsel (KM)": oil_km if oil_km is not None else "-",
          "Rest bis Öl (KM)": rest_oil_km if rest_oil_km is not None else "-",
          "Öl-Datum": v.get("next_oil_change_date") or "-",
          "Service": v.get("next_service_date") or "-",
          "Pickerl": v.get("pickerl_due_date") or "-",
          "Mo-Sauberkeit": v.get("clean_check_status") or "Offen",
          "Letzter Check": v.get("last_clean_check_date") or "-",
      })
    st.dataframe(pd.DataFrame(summary_rows), use_container_width=True, hide_index=True)
  else:
    st.info("لم يتم تسجيل أي سيارة بعد. ابدئي بإضافة سيارة من القسم أدناه.")

  # ----------------------------------------------------------
  # ➕ تسجيل سيارة جديدة أو تعديل بيانات سيارة وسائق ومواعيد
  # ----------------------------------------------------------
  st.markdown("---")
  st.subheader("➕ تسجيل سيارة جديدة / تحديث بيانات ومواعيد سيارة")

  tab_add_v, tab_edit_v = st.tabs(["تسجيل سيارة جديدة", "تعديل سيارة ومواعيدها (الزيت، الصيانة، Pickerl)"])

  with tab_add_v:
    with st.form("fleet_add_vehicle_form", clear_on_submit=True):
      c1, c2, c3 = st.columns(3)
      with c1:
        new_plate = st.text_input("رقم اللوحة / Kennzeichen (مثال: S-123AB)")
        new_v_name = st.text_input("نوع السيارة / Fahrzeug (مثال: VW Caddy)")
        new_driver = st.text_input("السائق المسؤول / Fahrer")
      with c2:
        new_cur_km = st.number_input("الكيلومتر الحالي / KM-Stand", min_value=0.0, step=10.0, value=0.0)
        new_oil_km = st.number_input("كيلومتر غيار الزيت القادم / Nächster Ölwechsel (KM) (0 إذا غير محدد)", min_value=0.0, step=500.0, value=0.0)
        new_oil_warn = st.number_input("تنبيه غيار الزيت قبل (كم) / Warnung vor Ölwechsel (KM)", min_value=50.0, step=50.0, value=500.0)
      with c3:
        new_oil_date_enabled = st.checkbox("تحديد تاريخ غيار الزيت (لتنبيه قبل بيوم)")
        new_oil_date = st.date_input("تاريخ غيار الزيت القادم", value=tomorrow_date)
        new_srv_date_enabled = st.checkbox("تحديد موعد صيانة قادمة")
        new_srv_date = st.date_input("تاريخ الصيانة القادمة", value=today_date + timedelta(days=30))
        new_pk_date_enabled = st.checkbox("تحديد موعد الـ Pickerl")
        new_pk_date = st.date_input("تاريخ استحقاق الـ Pickerl", value=today_date + timedelta(days=180))

      new_status = st.selectbox("حالة السيارة / Status", ["Aktiv", "In Verwendung", "Wartung / Werkstatt"])
      submitted_new = st.form_submit_button("💾 حفظ السيارة")

      if submitted_new:
        p_clean = (new_plate or "").strip()
        n_clean = (new_v_name or "").strip()
        if not p_clean or not n_clean:
          st.warning("يرجى إدخال رقم اللوحة ونوع السيارة.")
        else:
          payload = {
              "plate_number": p_clean,
              "vehicle_name": n_clean,
              "driver_name": (new_driver or "").strip(),
              "current_km": float(new_cur_km),
              "next_oil_change_km": float(new_oil_km) if new_oil_km > 0 else None,
              "oil_warn_km_threshold": float(new_oil_warn),
              "next_oil_change_date": new_oil_date.isoformat() if new_oil_date_enabled else None,
              "next_service_date": new_srv_date.isoformat() if new_srv_date_enabled else None,
              "pickerl_due_date": new_pk_date.isoformat() if new_pk_date_enabled else None,
              "status": new_status,
          }
          try:
            ins = supabase.table("fleet_vehicles").insert(payload).execute()
            if ins.data:
              add_fleet_log(ins.data[0]["id"], "Fahrzeug angelegt", new_driver, new_cur_km, f"تسجيل السيارة {p_clean}")
            st.success("✅ تم تسجيل السيارة بنجاح!")
            st.rerun()
          except Exception as exc:
            st.error(f"تعذر حفظ السيارة: {exc}")

  with tab_edit_v:
    if vehicles:
      v_options = {f"{v.get('plate_number')} - {v.get('vehicle_name')}": v for v in vehicles}
      sel_label = st.selectbox("اختر السيارة للتعديل:", list(v_options.keys()), key="fleet_edit_select")
      v_sel = v_options[sel_label]

      with st.form("fleet_edit_vehicle_form"):
        ec1, ec2, ec3 = st.columns(3)
        with ec1:
          ed_driver = st.text_input("السائق المسؤول / Fahrer", value=v_sel.get("driver_name") or "")
          ed_status = st.selectbox(
              "الحالة / Status",
              ["Aktiv", "In Verwendung", "Wartung / Werkstatt"],
              index=["Aktiv", "In Verwendung", "Wartung / Werkstatt"].index(v_sel.get("status"))
              if v_sel.get("status") in ["Aktiv", "In Verwendung", "Wartung / Werkstatt"]
              else 0,
          )
          ed_cur_km = st.number_input("الكيلومتر الحالي / KM-Stand", min_value=0.0, step=10.0, value=float(_safe_float(v_sel.get("current_km"), 0.0)))
        with ec2:
          ed_oil_km = st.number_input(
              "كيلومتر غيار الزيت القادم / Nächster Ölwechsel (KM) (0 لإلغاء)",
              min_value=0.0,
              step=500.0,
              value=float(_safe_float(v_sel.get("next_oil_change_km"), 0.0)),
          )
          ed_oil_warn = st.number_input(
              "تنبيه غيار الزيت قبل (كم)",
              min_value=50.0,
              step=50.0,
              value=float(_safe_float(v_sel.get("oil_warn_km_threshold"), 500.0) or 500.0),
          )
        with ec3:
          cur_oil_dt = _safe_date(v_sel.get("next_oil_change_date"))
          ed_oil_dt_on = st.checkbox("تفعيل تاريخ غيار الزيت (لتنبيه قبل بيوم)", value=cur_oil_dt is not None)
          ed_oil_dt = st.date_input("تاريخ غيار الزيت", value=cur_oil_dt or tomorrow_date)

          cur_srv_dt = _safe_date(v_sel.get("next_service_date"))
          ed_srv_dt_on = st.checkbox("تفعيل تاريخ الصيانة", value=cur_srv_dt is not None)
          ed_srv_dt = st.date_input("تاريخ الصيانة", value=cur_srv_dt or (today_date + timedelta(days=30)))

          cur_pk_dt = _safe_date(v_sel.get("pickerl_due_date"))
          ed_pk_dt_on = st.checkbox("تفعيل تاريخ الـ Pickerl", value=cur_pk_dt is not None)
          ed_pk_dt = st.date_input("تاريخ الـ Pickerl", value=cur_pk_dt or (today_date + timedelta(days=180)))

        if st.form_submit_button("💾 تحديث بيانات ومواعيد السيارة"):
          upd_payload = {
              "driver_name": (ed_driver or "").strip(),
              "status": ed_status,
              "current_km": float(ed_cur_km),
              "next_oil_change_km": float(ed_oil_km) if ed_oil_km > 0 else None,
              "oil_warn_km_threshold": float(ed_oil_warn),
              "next_oil_change_date": ed_oil_dt.isoformat() if ed_oil_dt_on else None,
              "next_service_date": ed_srv_dt.isoformat() if ed_srv_dt_on else None,
              "pickerl_due_date": ed_pk_dt.isoformat() if ed_pk_dt_on else None,
              "updated_at": datetime.utcnow().isoformat(),
          }
          try:
            supabase.table("fleet_vehicles").update(upd_payload).eq("id", v_sel["id"]).execute()
            add_fleet_log(v_sel["id"], "Stammdaten / Termine aktualisiert", ed_driver, ed_cur_km, "تحديث بيانات ومواعيد السيارة")
            st.success("✅ تم تحديث بيانات السيارة ومواعيدها بنجاح!")
            st.rerun()
          except Exception as exc:
            st.error(f"تعذر تحديث السيارة: {exc}")
    else:
      st.info("لا توجد سيارات مسجلة للتعديل.")

  # ----------------------------------------------------------
  # 🔄 استلام وتسليم + تسجيل الكيلومترات + فحص النظافة يوم الاثنين
  # ----------------------------------------------------------
  st.markdown("---")
  st.subheader("🔄 استلام وتسليم، تسجيل الكيلومترات، وفحص نظافة يوم الاثنين")

  if vehicles:
    op_col1, op_col2 = st.columns(2)

    with op_col1:
      st.markdown("#### استلام / تسليم وتسجيل الكيلومتر")
      v_opts_op = {f"{v.get('plate_number')} - {v.get('vehicle_name')}": v for v in vehicles}
      with st.form("fleet_handover_km_form"):
        sel_op_label = st.selectbox("السيارة:", list(v_opts_op.keys()))
        v_op = v_opts_op[sel_op_label]
        op_type = st.selectbox(
            "نوع الحركة:",
            ["Übernahme (استلام)", "Rückgabe (تسليم)", "KM-Stand (تسجيل كيلومترات فقط)"],
        )
        op_driver = st.text_input("اسم السائق:", value=v_op.get("driver_name") or "")
        op_km = st.number_input(
            "قراءة الكيلومتر الحالية (KM):",
            min_value=0.0,
            step=10.0,
            value=float(_safe_float(v_op.get("current_km"), 0.0)),
        )
        op_note = st.text_input("ملاحظات (اختياري):")

        if st.form_submit_button("✅ حفظ الحركة وتحديث الكيلومتر"):
          new_status = v_op.get("status") or "Aktiv"
          if op_type.startswith("Übernahme"):
            new_status = "In Verwendung"
          elif op_type.startswith("Rückgabe"):
            new_status = "Aktiv"

          try:
            supabase.table("fleet_vehicles").update({
                "driver_name": (op_driver or "").strip(),
                "current_km": float(op_km),
                "status": new_status,
                "updated_at": datetime.utcnow().isoformat(),
            }).eq("id", v_op["id"]).execute()

            add_fleet_log(v_op["id"], op_type, op_driver, op_km, op_note)
            st.success("✅ تم تسجيل الحركة وتحديث عداد الكيلومتر!")
            st.rerun()
          except Exception as exc:
            st.error(f"تعذر تسجيل الحركة: {exc}")

    with op_col2:
      st.markdown("#### 🧹 فحص نظافة السيارات (كل يوم اثنين)")
      with st.form("fleet_monday_clean_form"):
        sel_cl_label = st.selectbox("السيارة لفحص النظافة:", list(v_opts_op.keys()), key="fleet_clean_v_sel")
        v_cl = v_opts_op[sel_cl_label]
        cl_date = st.date_input("تاريخ الفحص:", value=today_date)
        cl_status = st.selectbox("نتيجة فحص النظافة:", ["OK", "Handlungsbedarf"])
        cl_driver = st.text_input("المسؤول عن الفحص / السائق:", value=v_cl.get("driver_name") or "", key="fleet_clean_drv")
        cl_note = st.text_input("ملاحظات النظافة (مثال: تم التنظيف الداخلي والخارجي):", key="fleet_clean_note")

        if st.form_submit_button("🧹 حفظ فحص النظافة"):
          try:
            supabase.table("fleet_vehicles").update({
                "last_clean_check_date": cl_date.isoformat(),
                "clean_check_status": cl_status,
                "updated_at": datetime.utcnow().isoformat(),
            }).eq("id", v_cl["id"]).execute()

            add_fleet_log(
                v_cl["id"],
                "Montags-Sauberkeitscheck",
                cl_driver,
                _safe_float(v_cl.get("current_km"), 0.0),
                f"[{cl_status}] ({cl_date.isoformat()}) {cl_note}".strip(),
            )
            st.success("✅ تم تسجيل فحص النظافة بنجاح!")
            st.rerun()
          except Exception as exc:
            st.error(f"تعذر حفظ فحص النظافة: {exc}")

  # ----------------------------------------------------------
  # 📜 سجل الحركات والفحوصات الأخير
  # ----------------------------------------------------------
  st.markdown("---")
  st.subheader("📜 سجل الحركات والفحوصات الأخير (Protokoll)")
  logs_data = load_fleet_logs(limit_rows=25)
  if logs_data:
    log_rows = []
    for lg in logs_data:
      veh_info = lg.get("fleet_vehicles") or {}
      plate_str = veh_info.get("plate_number", "")
      log_rows.append({
          "Zeit": str(lg.get("created_at") or "")[:16].replace("T", " "),
          "Kennzeichen": plate_str,
          "Aktion": lg.get("event_type", ""),
          "Fahrer": lg.get("driver_name", ""),
          "KM": lg.get("km_reading") if lg.get("km_reading") is not None else "-",
          "Notiz": lg.get("notes", ""),
      })
    st.dataframe(pd.DataFrame(log_rows), use_container_width=True, hide_index=True)
  else:
    st.info("لا توجد سجلات حركات بعد.")





# ==========================================================
# 🏥 Abwesenheitsverwaltung (الإجازات والمرضيات)
# ==========================================================
elif page == t["p13"]:
  st.title("🏥 Clean & Care GmbH - Abwesenheitsverwaltung")
  st.markdown("**Am Messezentrum 6, 5020 Salzburg**")

  month_map = {
      "Januar": 1, "Februar": 2, "März": 3, "April": 4, "Mai": 5, "Juni": 6,
      "Juli": 7, "August": 8, "September": 9, "Oktober": 10, "November": 11, "Dezember": 12
  }

  def _parse_iso_date(val):
    if not val:
      return None
    try:
      return date.fromisoformat(str(val).strip()[:10])
    except Exception:
      return None

  def _overlap_days_in_month(d_start: date, d_end: date, y_num: int, m_num: int) -> float:
    m_start = date(y_num, m_num, 1)
    m_end = pd.Period(f"{y_num}-{m_num}").end_time.date()
    eff_start = max(d_start, m_start)
    eff_end = min(d_end, m_end)
    if eff_end < eff_start:
      return 0.0
    return float((eff_end - eff_start).days + 1)

  # دالة مساعدة لربط الغياب ببرنامج توزيع العمال:
  # ترجع قاموساً {اسم_العامل: {"type": "Urlaub"|"Krankenstand", "start_date": ..., "end_date": ..., "notes": ...}}
  def get_absent_employees_on_date(target_dt: date) -> dict:
    absent_map = {}
    try:
      res = supabase.table("employee_absences").select("*").execute()
      for rec in (res.data or []):
        s_dt = _parse_iso_date(rec.get("start_date"))
        e_dt = _parse_iso_date(rec.get("end_date"))
        if s_dt and e_dt and s_dt <= target_dt <= e_dt:
          emp_n = str(rec.get("employee_name") or "").strip()
          if emp_n:
            absent_map[emp_n] = {
                "type": rec.get("absence_type", ""),
                "start_date": rec.get("start_date"),
                "end_date": rec.get("end_date"),
                "notes": rec.get("notes") or "",
            }
    except Exception:
      pass
    return absent_map

  # جلب قائمة العمال المتاحة في التطبيق
  try:
    emp_list = load_employees() if "load_employees" in globals() else []
  except Exception:
    emp_list = []

  if not emp_list:
    try:
      r_emp = supabase.table("daily_hours").select("employee_name").execute()
      emp_list = sorted({str(x.get("employee_name")).strip() for x in (r_emp.data or []) if x.get("employee_name")})
    except Exception:
      emp_list = []

  # ----------------------------------------------------------
  # 1) تحديد حصة الإجازة السنوية لكل عامل + عرض الرصيد المتبقي
  # ----------------------------------------------------------
  st.subheader("📅 حصة الإجازة السنوية والرصيد المتبقي (Jahresurlaub & Resturlaub)")

  abs_year = st.selectbox(t.get("year_label", "Jahr"), years_list, index=default_year_index, key="abs_year_sel")
  abs_y_int = int(abs_year)
  year_start_dt = date(abs_y_int, 1, 1)
  year_end_dt = date(abs_y_int, 12, 31)

  try:
    all_abs_res = supabase.table("employee_absences").select("*").order("start_date", desc=True).execute()
    all_abs_rows = all_abs_res.data or []
  except Exception as exc:
    st.error(f"تعذر قراءة سجلات الغياب: {exc}")
    all_abs_rows = []

  try:
    quotas_res = (
        supabase.table("employee_leave_quotas")
        .select("*")
        .eq("month", "Jahr")
        .eq("year", abs_y_int)
        .execute()
    )
    quotas_map = {
        str(r.get("employee_name")).strip(): float(r.get("monthly_urlaub_days") or 0.0)
        for r in (quotas_res.data or [])
        if r.get("employee_name")
    }
  except Exception:
    quotas_map = {}

  with st.form("fleet_set_quota_form"):
    qc1, qc2, qc3 = st.columns([2, 1, 1])
    with qc1:
      q_emp = st.selectbox("العامل / Mitarbeiter:", emp_list if emp_list else [""], key="q_emp_select")
    with qc2:
      existing_q = quotas_map.get(str(q_emp).strip(), 0.0) if q_emp else 0.0
      q_days = st.number_input("أيام العطلة السنوية المسموحة (بالسنة):", min_value=0.0, max_value=365.0, step=0.5, value=float(existing_q))
    with qc3:
      st.markdown("<br>", unsafe_allow_html=True)
      save_q_btn = st.form_submit_button("💾 حفظ الحصة السنوية")

    if save_q_btn:
      if not (q_emp or "").strip():
        st.warning("يرجى اختيار العامل.")
      else:
        try:
          supabase.table("employee_leave_quotas").upsert(
              {
                  "employee_name": str(q_emp).strip(),
                  "month": "Jahr",
                  "year": abs_y_int,
                  "monthly_urlaub_days": float(q_days),
                  "updated_at": datetime.utcnow().isoformat(),
              },
              on_conflict="employee_name,month,year",
          ).execute()
          st.success("✅ تم حفظ حصة الإجازة السنوية للعامل!")
          st.rerun()
        except Exception as exc:
          st.error(f"تعذر حفظ الحصة السنوية: {exc}")

  # جدول الرصيد السنوي المتبقي لكل عامل في السنة المختارة
  balance_rows = []
  tracked_employees = sorted(set(emp_list) | set(quotas_map.keys()) | {
      str(r.get("employee_name")).strip() for r in all_abs_rows if r.get("employee_name")
  })

  for e_name in tracked_employees:
    if not e_name:
      continue
    quota_year = float(quotas_map.get(e_name, 0.0))
    used_urlaub_year = 0.0
    used_krank_year = 0.0

    for r in all_abs_rows:
      if str(r.get("employee_name") or "").strip() != e_name:
        continue
      s_dt = _parse_iso_date(r.get("start_date"))
      e_dt = _parse_iso_date(r.get("end_date"))
      if s_dt and e_dt:
        eff_start = max(s_dt, year_start_dt)
        eff_end = min(e_dt, year_end_dt)
        if eff_end >= eff_start:
          ov_days = float((eff_end - eff_start).days + 1)
          if r.get("absence_type") == "Urlaub":
            used_urlaub_year += ov_days
          elif r.get("absence_type") == "Krankenstand":
            used_krank_year += ov_days

    rest_urlaub_year = round(quota_year - used_urlaub_year, 2)
    balance_rows.append({
        "Mitarbeiter": e_name,
        "Urlaub / Jahr": round(quota_year, 2),
        "Genommen (Urlaub / Jahr)": round(used_urlaub_year, 2),
        "Resturlaub (Jahr)": rest_urlaub_year,
        "Krankenstand (Tage / Jahr)": round(used_krank_year, 2),
    })

  if balance_rows:
    st.dataframe(pd.DataFrame(balance_rows), use_container_width=True, hide_index=True)
  else:
    st.info("لا توجد بيانات رصيد إجازات لهذه السنة بعد.")

  # ----------------------------------------------------------
  # 2) تسجيل إجازة (Urlaub) أو مرضية (Krankenstand مع رفع PDF)
  # ----------------------------------------------------------
  st.markdown("---")
  st.subheader("➕ تسجيل إجازة أو مرضية (Urlaub / Krankenstand)")

  with st.form("fleet_add_absence_form", clear_on_submit=True):
    ac1, ac2, ac3 = st.columns(3)
    with ac1:
      ab_emp = st.selectbox("العامل / Mitarbeiter:", emp_list if emp_list else [""], key="ab_emp_select")
      ab_type = st.selectbox("نوع الغياب:", ["Urlaub", "Krankenstand"])
    with ac2:
      ab_start = st.date_input("من تاريخ / Von:", value=date.today())
      ab_end = st.date_input("إلى تاريخ / Bis:", value=date.today())
    with ac3:
      ab_pdf_file = None
      if ab_type == "Krankenstand":
        ab_pdf_file = st.file_uploader("رفع ملف Krankenstand (PDF إلزامي للمرضية):", type=["pdf"])
      else:
        ab_pdf_file = st.file_uploader("مرفق PDF (اختياري):", type=["pdf"])
      ab_notes = st.text_input("ملاحظات / Notiz:")

    if st.form_submit_button("✅ حفظ سجل الغياب"):
      if not (ab_emp or "").strip():
        st.warning("يرجى اختيار العامل.")
      elif ab_end < ab_start:
        st.error("تاريخ النهاية يجب أن يكون مساوياً لتاريخ البداية أو بعده.")
      elif ab_type == "Krankenstand" and ab_pdf_file is None:
        st.error("يرجى رفع ملف PDF الخاص بالـ Krankenstand قبل الحفظ.")
      else:
        calc_days = float((ab_end - ab_start).days + 1)
        pdf_name = None
        pdf_b64 = None
        if ab_pdf_file is not None:
          pdf_name = ab_pdf_file.name
          pdf_b64 = base64.b64encode(ab_pdf_file.getvalue()).decode("utf-8")

        try:
          supabase.table("employee_absences").insert({
              "employee_name": str(ab_emp).strip(),
              "absence_type": ab_type,
              "start_date": ab_start.isoformat(),
              "end_date": ab_end.isoformat(),
              "days_count": calc_days,
              "pdf_filename": pdf_name,
              "pdf_base64": pdf_b64,
              "notes": (ab_notes or "").strip(),
          }).execute()
          st.success(f"✅ تم تسجيل {ab_type} ({calc_days:g} يوم) للعامل {ab_emp} بنجاح!")
          st.rerun()
        except Exception as exc:
          st.error(f"تعذر حفظ سجل الغياب: {exc}")

  # ----------------------------------------------------------
  # 3) سجل الغيابات وتحميل ملفات Krankenstand PDF
  # ----------------------------------------------------------
  st.markdown("---")
  st.subheader("📄 سجل الغيابات وملفات Krankenstand (PDF)")

  if all_abs_rows:
    disp_rows = []
    for r in all_abs_rows:
      disp_rows.append({
          "ID": r.get("id"),
          "Mitarbeiter": r.get("employee_name", ""),
          "Typ": r.get("absence_type", ""),
          "Von": r.get("start_date", ""),
          "Bis": r.get("end_date", ""),
          "Tage": r.get("days_count", ""),
          "PDF-Datei": r.get("pdf_filename") or "-",
          "Notiz": r.get("notes") or "",
      })
    st.dataframe(pd.DataFrame(disp_rows), use_container_width=True, hide_index=True)

    # تحميل ملف PDF لأي سجل يحتوي على ملف مرفق
    pdf_records = [r for r in all_abs_rows if r.get("pdf_base64")]
    if pdf_records:
      dl_opts = {
          f"#{r.get('id')} | {r.get('employee_name')} | {r.get('absence_type')} ({r.get('start_date')}) - {r.get('pdf_filename') or 'file.pdf'}": r
          for r in pdf_records
      }
      sel_dl = st.selectbox("اختر ملف PDF لتحميله أو معاينته:", list(dl_opts.keys()), key="ab_pdf_dl_sel")
      rec_dl = dl_opts[sel_dl]
      try:
        raw_pdf_bytes = base64.b64decode(rec_dl["pdf_base64"])
        st.download_button(
            label=f"⬇️ تحميل {rec_dl.get('pdf_filename') or 'Krankenstand.pdf'}",
            data=raw_pdf_bytes,
            file_name=rec_dl.get("pdf_filename") or f"Krankenstand_{rec_dl.get('employee_name')}_{rec_dl.get('start_date')}.pdf",
            mime="application/pdf",
            key=f"ab_dl_btn_{rec_dl.get('id')}",
        )
      except Exception as exc:
        st.warning(f"تعذر فك ترميز ملف PDF: {exc}")
  else:
    st.info("لا توجد سجلات إجازات أو مرضيات مسجلة حتى الآن.")

  # ----------------------------------------------------------
  # 4) معاينة الغائبين لتاريخ معين (لربط التوزيع)
  # ----------------------------------------------------------
  st.markdown("---")
  st.subheader("🔗 معاينة العمال الغائبين في تاريخ محدد (للتوزيع)")
  check_dist_date = st.date_input("اختر تاريخ التوزيع لفحص الغيابات:", value=date.today(), key="ab_check_dist_date")
  absent_today_map = get_absent_employees_on_date(check_dist_date)
  if absent_today_map:
    st.warning("العمال التاليون في إجازة أو مرضية في هذا التاريخ ولا يُنصح بتوزيعهم:")
    for emp_k, info_k in absent_today_map.items():
      st.write(f"• **{emp_k}** — `{info_k['type']}` ({info_k['start_date']} إلى {info_k['end_date']})")
  else:
    st.success(f"✅ جميع العمال متاحون بتاريخ {check_dist_date.isoformat()} (لا يوجد غياب مسجل).")






# ==========================================================
# ⚠️ Beschwerdeverwaltung (صفحة الشكاوى بالألمانية)
# ==========================================================
elif page == t["p14"]:
  st.title("⚠️ Clean & Care GmbH - Beschwerdeverwaltung")
  st.markdown("**Am Messezentrum 6, 5020 Salzburg**")

  try:
    places_options = load_places() if "load_places" in globals() else []
  except Exception:
    places_options = []

  def load_complaints():
    try:
      res = (
          supabase.table("complaints")
          .select("*")
          .order("complaint_date", desc=True)
          .order("id", desc=True)
          .execute()
      )
      return res.data if res.data else []
    except Exception as exc:
      st.error(f"Fehler beim Laden der Beschwerden: {exc}")
      return []

  complaints_list = load_complaints()

  # ----------------------------------------------------------
  # 1) Neue Beschwerde erfassen (تسجيل شكوى جديدة)
  # ----------------------------------------------------------
  st.subheader("➕ Neue Beschwerde erfassen")

  with st.form("add_complaint_form", clear_on_submit=True):
    c1, c2 = st.columns(2)
    with c1:
      if places_options:
        use_custom_ort = st.checkbox("Anderen Ort manuell eingeben", value=False)
        if use_custom_ort:
          ort_val = st.text_input("Wo? (Ort / Objekt)")
        else:
          ort_val = st.selectbox("Wo? (Ort / Objekt)", options=places_options)
      else:
        ort_val = st.text_input("Wo? (Ort / Objekt)")

      von_wem_val = st.text_input("Von wem? (Gemeldet von)")

    with c2:
      an_wen_val = st.text_input("An wen? (Zuständig / Empfänger)")
      datum_val = st.date_input("Datum", value=date.today())

    p_col1, p_col2 = st.columns(2)
    with p_col1:
      prioritaet_val = st.selectbox("Priorität", ["Niedrig", "Mittel", "Hoch"], index=1)
    with p_col2:
      status_val = st.selectbox("Status", ["Offen", "In Bearbeitung", "Erledigt"], index=0)

    beschwerde_val = st.text_area("Was ist die Beschwerde? (Details)", height=110)
    notizen_val = st.text_input("Zusätzliche Notizen (optional)")

    submitted_complaint = st.form_submit_button("💾 Beschwerde speichern")

    if submitted_complaint:
      clean_desc = (beschwerde_val or "").strip()
      clean_ort = (ort_val or "").strip()
      clean_an_wen = (an_wen_val or "").strip()
      clean_von_wem = (von_wem_val or "").strip()

      if not clean_desc or not clean_ort or not clean_an_wen or not clean_von_wem:
        st.warning("Bitte füllen Sie alle Pflichtfelder aus: Was, Wo, An wen und Von wem.")
      else:
        try:
          supabase.table("complaints").insert({
              "complaint_text": clean_desc,
              "location_name": clean_ort,
              "addressed_to": clean_an_wen,
              "reported_by": clean_von_wem,
              "complaint_date": datum_val.isoformat(),
              "priority": prioritaet_val,
              "status": status_val,
              "notes": (notizen_val or "").strip(),
          }).execute()
          st.success("Beschwerde wurde erfolgreich gespeichert.")
          st.rerun()
        except Exception as exc:
          st.error(f"Fehler beim Speichern der Beschwerde: {exc}")

  # ----------------------------------------------------------
  # 2) Beschwerdeübersicht & Filter (عرض وتصفية الشكاوى)
  # ----------------------------------------------------------
  st.markdown("---")
  st.subheader("📋 Beschwerdeübersicht")

  if complaints_list:
    f1, f2, f3 = st.columns(3)
    with f1:
      filter_status = st.selectbox("Status filtern", ["Alle", "Offen", "In Bearbeitung", "Erledigt"], key="comp_filter_status")
    with f2:
      unique_orts = sorted({str(x.get("location_name") or "").strip() for x in complaints_list if x.get("location_name")})
      filter_ort = st.selectbox("Ort filtern", ["Alle"] + unique_orts, key="comp_filter_ort")
    with f3:
      filter_prio = st.selectbox("Priorität filtern", ["Alle", "Niedrig", "Mittel", "Hoch"], key="comp_filter_prio")

    filtered_complaints = []
    for item in complaints_list:
      if filter_status != "Alle" and item.get("status") != filter_status:
        continue
      if filter_ort != "Alle" and item.get("location_name") != filter_ort:
        continue
      if filter_prio != "Alle" and item.get("priority") != filter_prio:
        continue
      filtered_complaints.append(item)

    if filtered_complaints:
      table_rows = []
      for item in filtered_complaints:
        table_rows.append({
            "ID": item.get("id"),
            "Datum": item.get("complaint_date", ""),
            "Wo (Ort)": item.get("location_name", ""),
            "Von wem": item.get("reported_by", ""),
            "An wen": item.get("addressed_to", ""),
            "Beschwerde": item.get("complaint_text", ""),
            "Priorität": item.get("priority", ""),
            "Status": item.get("status", ""),
            "Notizen": item.get("notes") or "",
        })
      st.dataframe(pd.DataFrame(table_rows), use_container_width=True, hide_index=True)

      # ----------------------------------------------------------
      # 3) Status aktualisieren (تحديث حالة الشكوى)
      # ----------------------------------------------------------
      st.markdown("---")
      st.subheader("🔄 Status aktualisieren")

      upd_options = {
          f"#{r.get('id')} | {r.get('location_name')} | {r.get('reported_by')} -> {r.get('addressed_to')} ({r.get('status')})": r
          for r in filtered_complaints
      }
      u_col1, u_col2, u_col3 = st.columns([2, 1, 1])
      with u_col1:
        sel_comp_label = st.selectbox("Beschwerde auswählen", list(upd_options.keys()), key="comp_upd_select")
      sel_comp = upd_options[sel_comp_label]
      with u_col2:
        current_st = sel_comp.get("status") if sel_comp.get("status") in ["Offen", "In Bearbeitung", "Erledigt"] else "Offen"
        new_st = st.selectbox("Neuer Status", ["Offen", "In Bearbeitung", "Erledigt"], index=["Offen", "In Bearbeitung", "Erledigt"].index(current_st), key="comp_new_status")
      with u_col3:
        st.markdown("<br>", unsafe_allow_html=True)
        if st.button("Status speichern", key="comp_save_status_btn"):
          try:
            supabase.table("complaints").update({"status": new_st}).eq("id", sel_comp["id"]).execute()
            st.success("Status wurde aktualisiert.")
            st.rerun()
          except Exception as exc:
            st.error(f"Fehler beim Aktualisieren: {exc}")
    else:
      st.info("Keine Beschwerden für die ausgewählten Filter gefunden.")
  else:
    st.info("Noch keine Beschwerden erfasst.")


#--------------------------------------------
#--------------------------------------------
#-------------------------------------------


elif page == t["p15"]:
  st.title("🗓️ Clean & Care GmbH - Tagesplan & Jahreskalender")
  st.markdown("**Am Messezentrum 6, 5020 Salzburg**")

  def _parse_plan_iso_date(val):
    if not val:
      return None
    try:
      return date.fromisoformat(str(val).strip()[:10])
    except Exception:
      return None

  def _arabic_to_latin_readable(text: str) -> str:
    ar_map = {
        "ا": "a", "أ": "a", "إ": "i", "آ": "aa", "ب": "b", "ت": "t", "ث": "th",
        "ج": "j", "ح": "h", "خ": "kh", "د": "d", "ذ": "dh", "ر": "r", "ز": "z",
        "س": "s", "ش": "sh", "ص": "s", "ض": "d", "ط": "t", "ظ": "z", "ع": "a",
        "غ": "gh", "ف": "f", "ق": "q", "ك": "k", "ل": "l", "م": "m", "ن": "n",
        "ه": "h", "ة": "a", "و": "w", "ؤ": "w", "ي": "y", "ى": "a", "ئ": "y",
        "ء": "'", "ً": "", "ٌ": "", "ٍ": "", "َ": "", "ُ": "", "ِ": "", "ّ": "", "ْ": "",
        "؟": "?", "،": ",", "؛": ";", "٠": "0", "١": "1", "٢": "2", "٣": "3", "٤": "4",
        "٥": "5", "٦": "6", "٧": "7", "٨": "8", "٩": "9",
    }
    out = []
    for ch in str(text or ""):
      if ch in ar_map:
        out.append(ar_map[ch])
      elif ord(ch) < 128:
        out.append(ch)
      else:
        out.append(" ")
    return " ".join("".join(out).split())

  def _prepare_pdf_text(txt: str, use_arabic_font: bool = False):
    s = str(txt or "").strip()
    if not s:
      return ""
    has_arabic = any("\u0600" <= ch <= "\u06FF" for ch in s)
    if has_arabic and use_arabic_font:
      try:
        import arabic_reshaper
        from bidi.algorithm import get_display
        reshaped = arabic_reshaper.reshape(s)
        return get_display(reshaped)
      except Exception:
        return _arabic_to_latin_readable(s)
    if has_arabic:
      return _arabic_to_latin_readable(s)
    try:
      s.encode("latin-1")
      return s
    except Exception:
      return "".join(ch if ord(ch) < 128 else " " for ch in s)

  def _find_arabic_ttf_font():
    import os
    candidate_paths = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/tahoma.ttf",
    ]
    for fp in candidate_paths:
      if os.path.exists(fp):
        return fp
    return None

  def _group_rows_for_display(rows_list: list) -> list:
    """
    إذا كان للعامل أكثر من مكان في نفس اليوم والمدينة، نجمع أماكنه وأوقاته وملاحظاته مع بعض بسطر واحد.
    الأسطر التي بدون عامل أو لعامل بمكان واحد تبقى كما هي.
    """
    grouped_result = []
    emp_first_index = {}

    for r_item in rows_list:
      raw_emp = str(r_item.get("employee_name") or "").strip()
      ort_val = str(r_item.get("ort") or r_item.get("location_name") or "").strip()
      time_val = str(r_item.get("time_slot") or "").strip()
      note_val = str(r_item.get("notes") or "").strip()

      if not raw_emp:
        grouped_result.append({
            "employee_name": "",
            "ort_combined": ort_val,
            "time_combined": time_val,
            "notes_combined": note_val,
            "places_count": 1,
        })
        continue

      if raw_emp not in emp_first_index:
        emp_first_index[raw_emp] = len(grouped_result)
        grouped_result.append({
            "employee_name": raw_emp,
            "ort_list": [ort_val] if ort_val else [],
            "time_list": [f"{ort_val}: {time_val}" if (ort_val and time_val) else time_val] if time_val else [],
            "notes_list": [f"{ort_val}: {note_val}" if (ort_val and note_val) else note_val] if note_val else [],
            "places_count": 1,
        })
      else:
        g_idx = emp_first_index[raw_emp]
        g_obj = grouped_result[g_idx]
        g_obj["places_count"] += 1
        if ort_val:
          g_obj["ort_list"].append(ort_val)
        if time_val:
          g_obj["time_list"].append(f"{ort_val}: {time_val}" if ort_val else time_val)
        if note_val:
          g_obj["notes_list"].append(f"{ort_val}: {note_val}" if ort_val else note_val)

    final_rows = []
    for item in grouped_result:
      if not item.get("employee_name"):
        final_rows.append(item)
      else:
        ort_list = item.get("ort_list", [])
        time_list = item.get("time_list", [])
        notes_list = item.get("notes_list", [])
        final_rows.append({
            "employee_name": item["employee_name"],
            "ort_combined": "  +  ".join(ort_list),
            "time_combined": "  |  ".join(time_list),
            "notes_combined": "  |  ".join(notes_list),
            "places_count": item["places_count"],
        })
    return final_rows

  def _build_city_plan_pdf(plan_dt: date, city_lbl: str, rows_list: list) -> bytes:
    display_rows = _group_rows_for_display(rows_list)
    try:
      from io import BytesIO
      from reportlab.lib import colors
      from reportlab.lib.pagesizes import A4, landscape
      from reportlab.lib.styles import getSampleStyleSheet
      from reportlab.pdfbase import pdfmetrics
      from reportlab.pdfbase.ttfonts import TTFont
      from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

      font_name_regular = "Helvetica"
      font_name_bold = "Helvetica-Bold"
      use_ar_font = False

      ttf_path = _find_arabic_ttf_font()
      if ttf_path:
        try:
          pdfmetrics.registerFont(TTFont("CustomPlanFont", ttf_path))
          font_name_regular = "CustomPlanFont"
          font_name_bold = "CustomPlanFont"
          use_ar_font = True
        except Exception:
          use_ar_font = False

      buf = BytesIO()
      doc = SimpleDocTemplate(
          buf,
          pagesize=landscape(A4),
          topMargin=24,
          bottomMargin=24,
          leftMargin=24,
          rightMargin=24,
      )
      styles = getSampleStyleSheet()
      normal_style = styles["Normal"].clone("PlanCellStyle")
      normal_style.fontName = font_name_regular
      normal_style.fontSize = 9
      normal_style.leading = 13

      title_style = styles["Title"].clone("PlanTitleStyle")
      title_style.fontName = font_name_bold
      title_style.fontSize = 15

      story = []
      title_raw = f"Clean & Care GmbH - Tagesplan ({city_lbl}) | {plan_dt.isoformat()}"
      story.append(Paragraph(_prepare_pdf_text(title_raw, use_ar_font), title_style))
      story.append(Spacer(1, 10))

      header_row = [
          Paragraph(_prepare_pdf_text("#", use_ar_font), normal_style),
          Paragraph(_prepare_pdf_text("Mitarbeiter", use_ar_font), normal_style),
          Paragraph(_prepare_pdf_text("Ort (Zusammen)", use_ar_font), normal_style),
          Paragraph(_prepare_pdf_text("Zeit", use_ar_font), normal_style),
          Paragraph(_prepare_pdf_text("Notiz", use_ar_font), normal_style),
      ]
      table_data = [header_row]

      for idx_i, d_item in enumerate(display_rows, start=1):
        emp_val = d_item.get("employee_name") or "Offen / Nicht zugewiesen"
        if d_item.get("places_count", 1) > 1:
          emp_val = f"{emp_val} ({d_item['places_count']} Orte)"
        ort_val = d_item.get("ort_combined") or ""
        time_val = d_item.get("time_combined") or ""
        note_val = d_item.get("notes_combined") or ""

        table_data.append([
            Paragraph(_prepare_pdf_text(str(idx_i), use_ar_font), normal_style),
            Paragraph(_prepare_pdf_text(emp_val, use_ar_font), normal_style),
            Paragraph(_prepare_pdf_text(ort_val, use_ar_font), normal_style),
            Paragraph(_prepare_pdf_text(time_val, use_ar_font), normal_style),
            Paragraph(_prepare_pdf_text(note_val, use_ar_font), normal_style),
        ])

      tbl = Table(table_data, colWidths=[35, 165, 235, 165, 220], repeatRows=1)
      tbl.setStyle(TableStyle([
          ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F4E78")),
          ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
          ("FONTNAME", (0, 0), (-1, 0), font_name_bold),
          ("FONTSIZE", (0, 0), (-1, -1), 9),
          ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
          ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F4F6F9")]),
          ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
          ("TOPPADDING", (0, 0), (-1, -1), 6),
          ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
      ]))
      story.append(tbl)
      doc.build(story)
      return buf.getvalue()
    except Exception:
      lines = [
          f"Clean & Care GmbH - Tagesplan ({city_lbl}) | {plan_dt.isoformat()}",
          "Am Messezentrum 6, 5020 Salzburg",
          "-" * 75,
      ]
      for idx_i, d_item in enumerate(display_rows, start=1):
        emp_val = d_item.get("employee_name") or "Offen"
        if d_item.get("places_count", 1) > 1:
          emp_val = f"{emp_val} ({d_item['places_count']} Orte)"
        ort_val = d_item.get("ort_combined") or ""
        time_val = d_item.get("time_combined") or ""
        note_val = d_item.get("notes_combined") or ""
        line_str = (
            f"{idx_i}. Mitarbeiter: {emp_val} | Ort: {ort_val} "
            f"| Zeit: {time_val} | Notiz: {note_val}"
        )
        lines.append(_prepare_pdf_text(line_str, False))

      def _esc_pdf(s: str) -> str:
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

      content_cmds = ["BT", "/F1 10 Tf", "40 760 Td", "14 TL"]
      for ln in lines[:45]:
        content_cmds.append(f"({_esc_pdf(ln)}) Tj T*")
      content_cmds.append("ET")
      stream_bytes = "\n".join(content_cmds).encode("latin-1", errors="replace")

      objs = [
          b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
          b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
          (
              b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
              b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n"
          ),
          b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
          (
              f"5 0 obj\n<< /Length {len(stream_bytes)} >>\nstream\n".encode("latin-1")
              + stream_bytes
              + b"\nendstream\nendobj\n"
          ),
      ]

      pdf_out = bytearray(b"%PDF-1.4\n")
      offsets = [0]
      for obj_b in objs:
        offsets.append(len(pdf_out))
        pdf_out.extend(obj_b)

      xref_pos = len(pdf_out)
      pdf_out.extend(f"xref\n0 {len(offsets)}\n".encode("latin-1"))
      pdf_out.extend(b"0000000000 65535 f \n")
      for off in offsets[1:]:
        pdf_out.extend(f"{off:010d} 00000 n \n".encode("latin-1"))

      pdf_out.extend(
          f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF".encode("latin-1")
      )
      return bytes(pdf_out)

  # ----------------------------------------------------------
  # 1) اختيار المدينة والتاريخ (اليوم أو بعد شهر / شهرين)
  # ----------------------------------------------------------
  st.subheader("📖 اختيار المدينة وصفحة اليوم في الدفتر السنوي")

  try:
    plan_cities_list = load_cities() if "load_cities" in globals() else []
  except Exception:
    plan_cities_list = []

  if not plan_cities_list:
    plan_cities_list = ["Salzburg", "Graz", "Wien"]

  top_c1, top_c2, top_c3, top_c4 = st.columns([1.6, 2, 0.9, 0.9])
  with top_c1:
    selected_plan_city = st.selectbox(
        t.get("city_label", "Stadt / المدينة"),
        plan_cities_list,
        key="plan_city_select",
    )
  with top_c2:
    selected_plan_date = st.date_input(
        "اختر التاريخ (يمكن اختيار تاريخ بعد شهر أو شهرين):",
        value=st.session_state.get("active_plan_date", date.today()),
        key="plan_date_picker",
    )
    st.session_state["active_plan_date"] = selected_plan_date
  with top_c3:
    st.markdown("<br>", unsafe_allow_html=True)
    if st.button("📅 اليوم", key="btn_plan_today", use_container_width=True):
      st.session_state["active_plan_date"] = date.today()
      st.rerun()
  with top_c4:
    st.markdown("<br>", unsafe_allow_html=True)
    if st.button("+1 شهر", key="btn_plan_plus_1m", use_container_width=True):
      cur_d = st.session_state.get("active_plan_date", date.today())
      st.session_state["active_plan_date"] = (pd.Timestamp(cur_d) + pd.DateOffset(months=1)).date()
      st.rerun()

  # جلب عمال المدينة المختارة فقط
  try:
    city_emp_raw = get_employees_by_city(selected_plan_city) if "get_employees_by_city" in globals() else []
  except Exception:
    city_emp_raw = []

  if city_emp_raw:
    plan_emp_list = sorted({str(e).strip() for e in city_emp_raw if str(e).strip()})
  else:
    try:
      fallback_emps = load_employees() if "load_employees" in globals() else []
    except Exception:
      fallback_emps = []
    plan_emp_list = sorted({str(e).strip() for e in fallback_emps if str(e).strip()})

  # جلب أماكن المدينة المختارة فقط
  city_ort_raw = []
  try:
    if "get_places_by_city" in globals():
      city_ort_raw = get_places_by_city(selected_plan_city) or []
  except Exception:
    city_ort_raw = []

  if not city_ort_raw:
    try:
      if "load_places" in globals():
        city_ort_raw = load_places() or []
    except Exception:
      city_ort_raw = []

  ort_options = [str(p).strip() for p in city_ort_raw if str(p).strip()]

  try:
    r_ort_dp = (
        supabase.table("daily_plans")
        .select("city,ort,location_name")
        .eq("city", selected_plan_city)
        .execute()
    )
    for x in (r_ort_dp.data or []):
      val_o = x.get("ort") or x.get("location_name")
      if val_o and str(val_o).strip():
        ort_options.append(str(val_o).strip())
  except Exception:
    pass

  ort_options = sorted({o for o in ort_options if o})

  st.info(
      f"📌 البلان المستقل لمدينة: **{selected_plan_city}** | التاريخ: **{selected_plan_date.strftime('%A, %d.%m.%Y')}** "
      f"(بعد {(selected_plan_date - date.today()).days} يوم من اليوم)"
  )

  # فحص الغائبين في التاريخ المختار
  absent_on_plan_day = {}
  if "get_absent_employees_on_date" in globals():
    try:
      absent_on_plan_day = get_absent_employees_on_date(selected_plan_date)
    except Exception:
      absent_on_plan_day = {}

  if absent_on_plan_day:
    abs_names_str = "، ".join(
        [f"{emp_n} ({info_v.get('type', '')})" for emp_n, info_v in absent_on_plan_day.items()]
    )
    st.warning(f"⚠️ تنبيه غياب في هذا التاريخ ({selected_plan_date.isoformat()}): {abs_names_str}")

  # ----------------------------------------------------------
  # 2) إضافة مكان ووقت ضمن بلان المدينة المختارة (العامل اختياري)
  # ----------------------------------------------------------
  st.markdown("---")
  st.subheader(f"➕ إضافة إلى بلان مدينة {selected_plan_city} — {selected_plan_date.isoformat()}")

  with st.form(f"add_city_plan_entry_form_{selected_plan_city}"):
    f1, f2, f3 = st.columns([2, 2, 1.5])
    with f1:
      ort_selected = st.selectbox(
          f"اختيار المكان من Ort ({selected_plan_city}):",
          [""] + ort_options,
          key=f"plan_ort_select_{selected_plan_city}",
      )
      ort_custom = st.text_input(
          "أو اكتب Ort جديد يدوياً:",
          placeholder="مثال: Objekt / Hotel ...",
      )
    with f2:
      emp_options = ["— بدون عامل حالياً (أحدده لاحقاً) —"] + plan_emp_list + ["✍️ كتابة اسم يدوي..."]
      emp_choice = st.selectbox(
          f"اسم العامل / Mitarbeiter ({selected_plan_city}):",
          emp_options,
          index=0,
          key=f"plan_emp_choice_{selected_plan_city}",
      )
      emp_manual = st.text_input(
          "اسم العامل يدوياً (إذا اخترت كتابة اسم يدوي):",
          placeholder="اكتب اسم العامل هنا",
      )
    with f3:
      time_slot_val = st.text_input(
          "الوقت / Zeit:",
          value="08:00 - 12:00",
          placeholder="مثال: 08:00 - 12:00 أو 09:30",
      )
      notes_val = st.text_input(
          "ملاحظات / Notiz (بالعربي):",
          placeholder="مثال: فحص غرف أو تسليم مفاتيح...",
      )

    submitted_plan = st.form_submit_button(f"💾 حفظ في بلان ({selected_plan_city})")

    if submitted_plan:
      final_ort = (ort_custom or ort_selected or "").strip()
      if emp_choice == "— بدون عامل حالياً (أحدده لاحقاً) —":
        final_emp = ""
      elif emp_choice == "✍️ كتابة اسم يدوي...":
        final_emp = (emp_manual or "").strip()
      else:
        final_emp = str(emp_choice or "").strip()

      final_time = (time_slot_val or "").strip()

      if not final_ort:
        st.warning("يرجى اختيار Ort أو كتابة اسم المكان.")
      elif not final_time:
        st.warning("يرجى إدخال الوقت.")
      else:
        if final_emp and final_emp in absent_on_plan_day:
          st.warning(
              f"ملاحظة: العامل **{final_emp}** مسجل كغائب ({absent_on_plan_day[final_emp].get('type')}) "
              f"في تاريخ {selected_plan_date.isoformat()}، تم الحفظ مع إبقاء التنبيه واضحاً."
          )
        try:
          supabase.table("daily_plans").insert({
              "plan_date": selected_plan_date.isoformat(),
              "city": selected_plan_city,
              "ort": final_ort,
              "location_name": final_ort,
              "employee_name": final_emp if final_emp else None,
              "time_slot": final_time,
              "notes": (notes_val or "").strip(),
              "updated_at": datetime.utcnow().isoformat(),
          }).execute()
          emp_msg = final_emp if final_emp else "بدون عامل (يُحدّد لاحقاً)"
          st.success(
              f"✅ تمت الإضافة إلى بلان مدينة ({selected_plan_city}): {final_ort} — {emp_msg} — {final_time}."
          )
          st.rerun()
        except Exception as exc:
          st.error(f"تعذر حفظ السطر في بلان المدينة: {exc}")

  # ----------------------------------------------------------
  # 3) عرض بلان المدينة المختارة فقط + تجميع أماكن العامل المتكرر + إضافة/تعديل ملاحظات بعد الحفظ + تعيين عامل + حذف + PDF
  # ----------------------------------------------------------
  st.markdown("---")
  st.subheader(f"📋 بلان مدينة {selected_plan_city} المستقل — {selected_plan_date.isoformat()}")

  try:
    day_res = (
        supabase.table("daily_plans")
        .select("*")
        .eq("plan_date", selected_plan_date.isoformat())
        .eq("city", selected_plan_city)
        .order("id", desc=False)
        .execute()
    )
    city_plan_rows = day_res.data or []
  except Exception as exc:
    st.error(f"تعذر قراءة بلان المدينة: {exc}")
    city_plan_rows = []

  if city_plan_rows:
    grouped_display_rows = _group_rows_for_display(city_plan_rows)

    city_table_data = []
    for idx_r, d_item in enumerate(grouped_display_rows, start=1):
      raw_emp = str(d_item.get("employee_name") or "").strip()
      p_cnt = d_item.get("places_count", 1)

      if not raw_emp:
        emp_lbl = "⏳ لم يُحدّد بعد"
      else:
        emp_lbl = raw_emp
        if raw_emp in absent_on_plan_day:
          emp_lbl = f"{emp_lbl} ⚠️ ({absent_on_plan_day[raw_emp].get('type')})"
        if p_cnt > 1:
          emp_lbl = f"{emp_lbl} 📌 ({p_cnt} أماكن مع بعض)"

      city_table_data.append({
          "#": idx_r,
          "العامل / Mitarbeiter": emp_lbl,
          "الأماكن / Ort": d_item.get("ort_combined") or "",
          "الوقت / Zeit": d_item.get("time_combined") or "",
          "ملاحظات / Notiz": d_item.get("notes_combined") or "",
      })

    st.dataframe(pd.DataFrame(city_table_data), use_container_width=True, hide_index=True)

    pdf_bytes = _build_city_plan_pdf(selected_plan_date, selected_plan_city, city_plan_rows)
    st.download_button(
        label=f"📄 تحميل ملف PDF لبلان مدينة ({selected_plan_city}) — {selected_plan_date.isoformat()}",
        data=pdf_bytes,
        file_name=f"Tagesplan_{selected_plan_city}_{selected_plan_date.isoformat()}.pdf".replace(" ", "_"),
        mime="application/pdf",
        key=f"dl_city_pdf_{selected_plan_city}_{selected_plan_date.isoformat()}",
    )

    # إضافة أو تعديل الملاحظات لأي سطر محفوظ بعد الحفظ
    st.markdown(f"#### 📝 إضافة أو تعديل ملاحظة لسطر محفوظ في بلان ({selected_plan_city})")
    note_row_map = {
        f"#{i} | {r.get('time_slot')} | {r.get('ort') or r.get('location_name')} | العامل: {r.get('employee_name') or 'بدون عامل'} | الملاحظة الحالية: {r.get('notes') or 'لا يوجد'} (ID: {r.get('id')})": r
        for i, r in enumerate(city_plan_rows, start=1)
    }
    nt_c1, nt_c2, nt_c3 = st.columns([2.2, 2.3, 1])
    with nt_c1:
      sel_note_lbl = st.selectbox(
          "اختر السطر لإضافة أو تعديل ملاحظته:",
          list(note_row_map.keys()),
          key=f"city_note_row_sel_{selected_plan_city}",
      )
    target_note_row = note_row_map[sel_note_lbl]
    current_note_val = str(target_note_row.get("notes") or "").strip()

    with nt_c2:
      updated_note_input = st.text_input(
          "نص الملاحظة (بالعربي):",
          value=current_note_val,
          placeholder="اكتب ملاحظتكِ هنا بعد الحفظ...",
          key=f"city_note_txt_{selected_plan_city}_{target_note_row.get('id')}",
      )
    with nt_c3:
      st.markdown("<br>", unsafe_allow_html=True)
      if st.button("💾 حفظ الملاحظة", key=f"city_note_save_btn_{selected_plan_city}_{target_note_row.get('id')}", use_container_width=True):
        try:
          supabase.table("daily_plans").update({
              "notes": (updated_note_input or "").strip(),
              "updated_at": datetime.utcnow().isoformat(),
          }).eq("id", target_note_row.get("id")).execute()
          st.success("✅ تم حفظ الملاحظة بنجاح.")
          st.rerun()
        except Exception as exc:
          st.error(f"تعذر حفظ الملاحظة: {exc}")

    # تعيين أو تغيير اسم العامل لسطر في بلان هذه المدينة فقط
    st.markdown(f"#### 👷 تعيين أو تعديل اسم العامل لسطر في بلان ({selected_plan_city})")
    assign_map = {
        f"#{i} | {r.get('time_slot')} | {r.get('ort') or r.get('location_name')} | العامل الحالي: {r.get('employee_name') or 'غير محدد'} (ID: {r.get('id')})": r
        for i, r in enumerate(city_plan_rows, start=1)
    }
    as_c1, as_c2, as_c3 = st.columns([2.5, 2, 1])
    with as_c1:
      sel_assign_lbl = st.selectbox(
          "اختر السطر لتحديد أو تغيير العامل:",
          list(assign_map.keys()),
          key=f"city_assign_row_sel_{selected_plan_city}",
      )
    target_row_obj = assign_map[sel_assign_lbl]
    current_row_emp = str(target_row_obj.get("employee_name") or "").strip()

    with as_c2:
      assign_emp_opts = ["— إزالة العامل / تركه فارغاً —"] + plan_emp_list + ["✍️ كتابة اسم يدوي..."]
      default_idx = 0
      if current_row_emp in plan_emp_list:
        default_idx = assign_emp_opts.index(current_row_emp)
      elif current_row_emp:
        default_idx = len(assign_emp_opts) - 1

      sel_new_emp = st.selectbox(
          f"اختر اسم العامل ({selected_plan_city}):",
          assign_emp_opts,
          index=default_idx,
          key=f"city_assign_emp_sel_{selected_plan_city}",
      )
      manual_new_emp = st.text_input(
          "أو اكتب اسم العامل يدوياً:",
          value=current_row_emp if current_row_emp not in plan_emp_list else "",
          key=f"city_assign_emp_manual_{selected_plan_city}",
      )

    with as_c3:
      st.markdown("<br>", unsafe_allow_html=True)
      if st.button("✔️ حفظ العامل", key=f"city_assign_save_btn_{selected_plan_city}", use_container_width=True):
        if sel_new_emp == "— إزالة العامل / تركه فارغاً —":
          updated_emp_val = None
        elif sel_new_emp == "✍️ كتابة اسم يدوي...":
          updated_emp_val = (manual_new_emp or "").strip() or None
        else:
          updated_emp_val = str(sel_new_emp).strip() or None

        try:
          supabase.table("daily_plans").update({
              "city": selected_plan_city,
              "employee_name": updated_emp_val,
              "updated_at": datetime.utcnow().isoformat(),
          }).eq("id", target_row_obj.get("id")).execute()
          st.success("✅ تم تحديث اسم العامل بنجاح.")
          st.rerun()
        except Exception as exc:
          st.error(f"تعذر تحديث اسم العامل: {exc}")

    # حذف سطر ضمن بلان هذه المدينة فقط
    del_map = {
        f"#{i} | {r.get('time_slot')} | {r.get('ort') or r.get('location_name')} → {r.get('employee_name') or 'بدون عامل'} (ID: {r.get('id')})": r.get("id")
        for i, r in enumerate(city_plan_rows, start=1)
    }
    d_col1, d_col2 = st.columns([3, 1])
    with d_col1:
      sel_del_label = st.selectbox(
          f"اختر سطراً لحذفه من بلان ({selected_plan_city}):",
          list(del_map.keys()),
          key=f"city_del_sel_{selected_plan_city}",
      )
    with d_col2:
      st.markdown("<br>", unsafe_allow_html=True)
      if st.button("🗑️ حذف السطر", key=f"city_del_btn_{selected_plan_city}", use_container_width=True):
        try:
          supabase.table("daily_plans").delete().eq("id", del_map[sel_del_label]).execute()
          st.success("✅ تم حذف السطر بنجاح.")
          st.rerun()
        except Exception as exc:
          st.error(f"تعذر حذف السطر: {exc}")
  else:
    st.info(f"لا توجد سطور مسجلة في بلان مدينة **{selected_plan_city}** بتاريخ {selected_plan_date.isoformat()} بعد.")

  # ----------------------------------------------------------
  # 4) فهرس الأيام المخططة في الدفتر السنوي (الحالية والقادمة لشهر/شهرين)
  # ----------------------------------------------------------
  st.markdown("---")
  st.subheader("📚 فهرس الأيام المخططة في الدفتر السنوي (الحالية والقادمة)")

  try:
    all_plans_res = (
        supabase.table("daily_plans")
        .select("*")
        .order("plan_date", desc=False)
        .execute()
    )
    all_plans_rows = all_plans_res.data or []
  except Exception as exc:
    st.error(f"تعذر قراءة سجل الخطط: {exc}")
    all_plans_rows = []

  if all_plans_rows:
    grouped_by_date = {}
    for p_row in all_plans_rows:
      p_dt_str = str(p_row.get("plan_date") or "").strip()[:10]
      if not p_dt_str:
        continue
      grouped_by_date.setdefault(p_dt_str, []).append(p_row)

    summary_list = []
    for d_str, items_list in sorted(grouped_by_date.items()):
      parsed_d = _parse_plan_iso_date(d_str)
      days_diff = (parsed_d - date.today()).days if parsed_d else 0
      locs_preview = "، ".join(
          sorted({
              str(x.get("ort") or x.get("location_name") or "").strip()
              for x in items_list
              if (x.get("ort") or x.get("location_name"))
          })
      )
      cities_preview = "، ".join(
          sorted({
              str(x.get("city") or "").strip()
              for x in items_list
              if str(x.get("city") or "").strip()
          })
      )
      unassigned_cnt = sum(1 for x in items_list if not str(x.get("employee_name") or "").strip())
      summary_list.append({
          "التاريخ / Datum": d_str,
          "الحالة الزمنية": (
              "اليوم" if days_diff == 0
              else f"بعد {days_diff} يوم" if days_diff > 0
              else f"قبل {abs(days_diff)} يوم"
          ),
          "المدن / Städte": cities_preview,
          "عدد المهام": len(items_list),
          "بانتظار عامل": unassigned_cnt,
          "الأماكن (Ort)": locs_preview,
      })

    st.dataframe(pd.DataFrame(summary_list), use_container_width=True, hide_index=True)

    jump_dates = sorted(grouped_by_date.keys())
    j_col1, j_col2 = st.columns([3, 1])
    with j_col1:
      jump_sel = st.selectbox("الانتقال السريع إلى يوم مخطط:", jump_dates, key="plan_jump_sel")
    with j_col2:
      st.markdown("<br>", unsafe_allow_html=True)
      if st.button("📖 فتح هذا اليوم", key="plan_jump_btn", use_container_width=True):
        parsed_jump = _parse_plan_iso_date(jump_sel)
        if parsed_jump:
          st.session_state["active_plan_date"] = parsed_jump
          st.rerun()
  else:
    st.info("لا توجد أيام مخططة مسجلة في الدفتر السنوي حتى الآن.")