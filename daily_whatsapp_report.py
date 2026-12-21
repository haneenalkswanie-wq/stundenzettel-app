import json
import os
from datetime import datetime
from zoneinfo import ZoneInfo
import requests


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


def get_env_var(name: str, required: bool = True) -> str:
    value = os.environ.get(name, "").strip()
    if required and not value:
        raise RuntimeError(f"المتغير البيئي {name} غير موجود أو فارغ.")
    return value


def parse_recipients(raw_recipients: str) -> list[str]:
    recipients = [
        number.strip()
        for number in raw_recipients.split(",")
        if number.strip()
    ]
    if not recipients:
        raise RuntimeError("لم يتم العثور على أي أرقام مستلمين في MANAGER_WHATSAPP.")
    return recipients


def fetch_month_rows(
    supabase_url: str,
    supabase_key: str,
    table_name: str,
    month_de: str,
    year_int: int,
) -> list[dict]:
    endpoint = f"{supabase_url.rstrip('/')}/rest/v1/{table_name}"
    headers = {
        "apikey": supabase_key,
        "Authorization": f"Bearer {supabase_key}",
        "Accept": "application/json",
    }
    params = {
        "month": f"eq.{month_de}",
        "year": f"eq.{year_int}",
        "select": "emp,content",
    }
    response = requests.get(endpoint, headers=headers, params=params, timeout=30)
    if not response.ok:
        raise RuntimeError(
            f"فشل جلب البيانات من الجدول {table_name} (HTTP {response.status_code}): {response.text}"
        )
    data = response.json()
    return data if isinstance(data, list) else []


def parse_content_records(raw_content) -> list[dict]:
    """تحويل content سواء كان مخزناً كـ list of dicts أو dict of lists أو JSON string."""
    if not raw_content:
        return []
    parsed = json.loads(raw_content) if isinstance(raw_content, str) else raw_content

    if isinstance(parsed, list):
        return [r for r in parsed if isinstance(r, dict)]

    if isinstance(parsed, dict):
        if not parsed:
            return []
        keys = list(parsed.keys())
        max_len = max((len(v) for v in parsed.values() if isinstance(v, list)), default=0)
        records = []
        for idx in range(max_len):
            rec = {}
            for k in keys:
                vals = parsed.get(k)
                if isinstance(vals, list) and idx < len(vals):
                    rec[k] = vals[idx]
            records.append(rec)
        return records

    return []


def to_float(val) -> float:
    if val is None:
        return 0.0
    s = str(val).strip()
    if not s or s.lower() in ("nan", "none", "-"):
        return 0.0
    try:
        return float(s.replace(",", "."))
    except ValueError:
        return 0.0


def extract_day_hours_by_employee(rows: list[dict], day_num: int) -> dict[str, float]:
    emp_hours: dict[str, float] = {}
    target_day_str = str(day_num)

    for row in rows:
        emp_name = str(row.get("emp") or "").strip()
        if not emp_name:
            continue

        records = parse_content_records(row.get("content"))
        day_total = 0.0

        for rec in records:
            datum_raw = str(rec.get("Datum") or "").strip()
            datum_norm = datum_raw.split(".")[0].strip()
            if datum_norm == target_day_str:
                day_total += to_float(rec.get("Gesamtstunden"))

        if day_total > 0:
            emp_hours[emp_name] = round(emp_hours.get(emp_name, 0.0) + day_total, 2)

    return emp_hours


def build_daily_report_summary(month_de: str, year_int: int, day_num: int) -> str:
    override_summary = get_env_var("DAILY_REPORT_SUMMARY", required=False)
    if override_summary:
        return override_summary

    supabase_url = get_env_var("SUPABASE_URL")
    supabase_key = get_env_var("SUPABASE_KEY")

    daily_rows = fetch_month_rows(
        supabase_url=supabase_url,
        supabase_key=supabase_key,
        table_name="daily_hours",
        month_de=month_de,
        year_int=year_int,
    )

    train_rows = []
    try:
        train_rows = fetch_month_rows(
            supabase_url=supabase_url,
            supabase_key=supabase_key,
            table_name="trains_data",
            month_de=month_de,
            year_int=year_int,
        )
    except RuntimeError as exc:
        print(f"تنبيه بخصوص جدول القطارات trains_data: {exc}")

    daily_by_emp = extract_day_hours_by_employee(daily_rows, day_num)
    trains_by_emp = extract_day_hours_by_employee(train_rows, day_num)

    all_emps = sorted(set(daily_by_emp.keys()) | set(trains_by_emp.keys()))
    if not all_emps:
        return f"لا توجد ساعات مسجلة بتاريخ {day_num:02d}.{month_de} {year_int}"

    emp_parts = []
    grand_total = 0.0

    for emp in all_emps:
        d_h = daily_by_emp.get(emp, 0.0)
        t_h = trains_by_emp.get(emp, 0.0)
        tot = round(d_h + t_h, 2)
        grand_total = round(grand_total + tot, 2)

        if d_h > 0 and t_h > 0:
            emp_parts.append(f"{emp}: {tot:.2f}h (يومي {d_h:.2f} + قطار {t_h:.2f})")
        elif t_h > 0:
            emp_parts.append(f"{emp}: {tot:.2f}h (قطار)")
        else:
            emp_parts.append(f"{emp}: {tot:.2f}h")

    summary = f"المجموع الكلي: {grand_total:.2f}h | " + " | ".join(emp_parts)
    return summary


def format_variable_text(raw_text: str) -> str:
    lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
    cleaned = " | ".join(lines) if lines else "لا توجد بيانات مسجلة"
    while "  " in cleaned:
        cleaned = cleaned.replace("  ", " ")
    return cleaned[:1000]


def send_daily_whatsapp_report(
    phone_number_id: str,
    access_token: str,
    recipients: list[str],
    report_date_display: str,
    report_summary: str,
    template_name: str = "daily_clean_care_report",
    language_code: str = "ar",
    api_version: str = "v21.0",
) -> None:
    url = f"https://graph.facebook.com/{api_version}/{phone_number_id}/messages"
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }

    safe_date = format_variable_text(report_date_display)
    safe_summary = format_variable_text(report_summary)

    for recipient in recipients:
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": recipient,
            "type": "template",
            "template": {
                "name": template_name,
                "language": {"code": language_code},
                "components": [
                    {
                        "type": "body",
                        "parameters": [
                            {"type": "text", "text": safe_date},
                            {"type": "text", "text": safe_summary},
                        ],
                    }
                ],
            },
        }

        response = requests.post(url, headers=headers, json=payload, timeout=30)
        if not response.ok:
            raise RuntimeError(
                f"فشل إرسال القالب '{template_name}' إلى {recipient} "
                f"(HTTP {response.status_code}): {response.text}"
            )
        print(f"تم إرسال التقرير بنجاح إلى {recipient}")


def main() -> None:
    phone_number_id = get_env_var("WHATSAPP_PHONE_NUMBER_ID")
    access_token = get_env_var("WHATSAPP_ACCESS_TOKEN")
    manager_whatsapp = get_env_var("MANAGER_WHATSAPP")
    template_name = (
        get_env_var("WHATSAPP_TEMPLATE_NAME", required=False)
        or "daily_clean_care_report"
    )
    language_code = (
        get_env_var("WHATSAPP_TEMPLATE_LANG", required=False) or "ar"
    )

    now_berlin = datetime.now(ZoneInfo("Europe/Berlin"))
    month_de = MONTHS_DE[now_berlin.month]
    year_int = now_berlin.year
    day_num = now_berlin.day
    report_date_display = now_berlin.strftime("%d.%m.%Y")

    recipients = parse_recipients(manager_whatsapp)
    report_summary = build_daily_report_summary(
        month_de=month_de,
        year_int=year_int,
        day_num=day_num,
    )

    send_daily_whatsapp_report(
        phone_number_id=phone_number_id,
        access_token=access_token,
        recipients=recipients,
        report_date_display=report_date_display,
        report_summary=report_summary,
        template_name=template_name,
        language_code=language_code,
    )


if __name__ == "__main__":
    main()

