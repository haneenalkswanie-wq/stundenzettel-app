import os
import sys
from datetime import datetime
from zoneinfo import ZoneInfo
import requests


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


def fetch_supabase_rows(
    supabase_url: str,
    supabase_key: str,
    table_name: str,
    date_column: str,
    target_date_iso: str,
) -> list[dict]:
    """جلب سجلات اليوم المحدد من جدول في Supabase عبر REST API."""
    endpoint = f"{supabase_url.rstrip('/')}/rest/v1/{table_name}"
    headers = {
        "apikey": supabase_key,
        "Authorization": f"Bearer {supabase_key}",
        "Accept": "application/json",
    }
    params = {
        date_column: f"eq.{target_date_iso}",
        "select": "*",
    }
    response = requests.get(endpoint, headers=headers, params=params, timeout=30)
    if not response.ok:
        raise RuntimeError(
            f"فشل جلب البيانات من الجدول {table_name} (HTTP {response.status_code}): {response.text}"
        )
    data = response.json()
    return data if isinstance(data, list) else []


def extract_hours(row: dict) -> float:
    """محاولة استخراج عدد الساعات من الحقول الشائعة في جداول الساعات."""
    candidate_keys = [
        "hours",
        "worked_hours",
        "total_hours",
        "stundenzahl",
        "stunden",
        "duration_hours",
    ]
    for key in candidate_keys:
        if key in row and row[key] is not None:
            try:
                return float(str(row[key]).replace(",", "."))
            except ValueError:
                continue
    return 0.0


def extract_employee_name(row: dict) -> str:
    for key in ["employee_name", "worker_name", "name", "mitarbeiter", "full_name"]:
        if row.get(key):
            return str(row[key]).strip()
    return ""


def build_daily_report_summary(target_date_iso: str) -> str:
    """بناء ملخص التقرير اليومي من Supabase أو استخدام نص احتياطي."""
    override_summary = get_env_var("DAILY_REPORT_SUMMARY", required=False)
    if override_summary:
        return override_summary

    if len(sys.argv) > 1:
        cli_summary = " ".join(sys.argv[1:]).strip()
        if cli_summary:
            return cli_summary

    supabase_url = get_env_var("SUPABASE_URL", required=False)
    supabase_key = (
        get_env_var("SUPABASE_SERVICE_ROLE_KEY", required=False)
        or get_env_var("SUPABASE_KEY", required=False)
        or get_env_var("SUPABASE_ANON_KEY", required=False)
    )

    if not supabase_url or not supabase_key:
        return f"تقرير Clean and Care GmbH ليوم {target_date_iso} جاهز."

    daily_table = get_env_var("SUPABASE_DAILY_TABLE", required=False) or "daily_hours"
    trains_table = get_env_var("SUPABASE_TRAINS_TABLE", required=False) or "trains_data"
    date_column = get_env_var("SUPABASE_DATE_COLUMN", required=False) or "work_date"

    daily_rows = fetch_supabase_rows(
        supabase_url=supabase_url,
        supabase_key=supabase_key,
        table_name=daily_table,
        date_column=date_column,
        target_date_iso=target_date_iso,
    )

    train_rows = []
    if trains_table:
        try:
            train_rows = fetch_supabase_rows(
                supabase_url=supabase_url,
                supabase_key=supabase_key,
                table_name=trains_table,
                date_column=date_column,
                target_date_iso=target_date_iso,
            )
        except RuntimeError as exc:
            print(f"تنبيه بخصوص جدول القطارات ({trains_table}): {exc}")

    total_daily_hours = sum(extract_hours(r) for r in daily_rows)
    total_train_hours = sum(extract_hours(r) for r in train_rows)
    total_hours = total_daily_hours + total_train_hours

    workers = {
        name
        for r in (daily_rows + train_rows)
        if (name := extract_employee_name(r))
    }
    workers_count = len(workers) if workers else len(daily_rows)

    parts = [
        f"السجلات اليومية: {len(daily_rows)}",
        f"العاملون: {workers_count}",
        f"ساعات العمل: {total_hours:.2f}",
    ]
    if train_rows:
        parts.append(f"ساعات القطارات: {total_train_hours:.2f}")

    return " | ".join(parts)


def format_variable_text(raw_text: str) -> str:
    """تنظيف نص المتغير من الأسطر الفارغة والأسطر الجديدة لتوافق متطلبات Meta."""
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

    tz = ZoneInfo("Europe/Berlin")
    now_berlin = datetime.now(tz)

    target_date_iso = (
        get_env_var("REPORT_DATE_ISO", required=False)
        or now_berlin.strftime("%Y-%m-%d")
    )
    report_date_display = (
        get_env_var("REPORT_DATE", required=False)
        or now_berlin.strftime("%d.%m.%Y")
    )

    recipients = parse_recipients(manager_whatsapp)
    report_summary = build_daily_report_summary(target_date_iso=target_date_iso)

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


