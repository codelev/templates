#!/usr/bin/env python3
import argparse
import calendar
import datetime
import html
import re
import sys
import urllib.request
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

DEFS = Path(__file__).resolve().parent / "defs.local.typ"

MIN_INCOME = Decimal("620.20")
RATE_PENSION = Decimal("14.80")
RATE_UPF = Decimal("5.00")
RATE_HEALTH = Decimal("8.00")

EXTRA_NON_WORKING = {datetime.date(2026, 1, 2)}
EXTRA_WORKING = set()

HOLIDAYS_URL = "https://www.gov.bg/en/About-Bulgaria/BULGARIAN-PUBLIC-HOLIDAYS/Bulgarian-public-holidays"
MONTHS = {name: i for i, name in enumerate(calendar.month_name) if name}
_holidays_cache = []


def orthodox_easter(year):
    a = year % 4
    b = year % 7
    c = year % 19
    d = (19 * c + 15) % 30
    e = (2 * a + 4 * b - d + 34) % 7
    month, day = divmod(d + e + 114, 31)
    julian = datetime.date(year, month, day + 1)
    return julian + datetime.timedelta(days=(year // 100) - (year // 400) - 2)


def fetch_holidays():
    if _holidays_cache:
        return _holidays_cache
    request = urllib.request.Request(HOLIDAYS_URL, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            page = response.read().decode("utf-8")
    except OSError as error:
        sys.exit("cannot fetch %s: %s" % (HOLIDAYS_URL, error))
    page = re.sub(r"<script.*?</script>|<style.*?</style>", "", page, flags=re.S)
    text = html.unescape(re.sub(r"<[^>]+>", "\n", page))
    pattern = re.compile(r"^\s*(\d{1,2})(?: and (\d{1,2}))? (%s)\s+[–-]\s+(.+)$" % "|".join(MONTHS), re.M)
    for first, second, month, title in pattern.findall(text):
        if "educational" in title:
            continue
        for day in (first, second):
            if day:
                _holidays_cache.append((MONTHS[month], int(day)))
    if len(_holidays_cache) < 10 or "Good Friday, Holy Saturday and Easter" not in text:
        sys.exit("unexpected page layout at %s" % HOLIDAYS_URL)
    return _holidays_cache


def non_working_days(year):
    extra = {d for d in EXTRA_NON_WORKING if d.year == year}
    easter = orthodox_easter(year)
    easter_days = {easter + datetime.timedelta(days=n) for n in (-2, -1, 0, 1)}
    fixed = sorted(datetime.date(year, m, d) for m, d in fetch_holidays())
    off = set(easter_days) | set(fixed) | extra
    for h in fixed:
        if h.weekday() >= 5:
            r = h
            while True:
                r += datetime.timedelta(days=1)
                if r.weekday() < 5 and r not in off:
                    off.add(r)
                    break
    return off


def working_days(year, month, first, last):
    off = non_working_days(year)
    days = (datetime.date(year, month, d) for d in range(first, last + 1))
    return sum(1 for d in days if (d.weekday() < 5 and d not in off) or d in EXTRA_WORKING)


def money(value):
    return "%.2f" % Decimal(value).quantize(Decimal("0.01"), ROUND_HALF_UP)


def q(value):
    if '"' in value or "," in value:
        sys.exit("text fields must not contain quotes or commas")
    return '"%s"' % value.upper()


def insurable_income(a, month_workdays):
    base = MIN_INCOME
    if a.worked_days < month_workdays:
        base = base * a.worked_days / month_workdays
    return base


def build_record(a, month_workdays):
    last_day = calendar.monthrange(a.year, a.month)[1]
    periods = [a.first_day, a.last_day]
    periods += [0] * 8
    total_days = a.worked_days + a.sick_days
    fields = [
        a.month,
        a.year,
        q(a.eik),
        q(a.person_id),
        a.id_type,
        q(a.surname),
        q(a.initials),
        a.insured_type,
        *["%02d" % x for x in periods],
        q("%02d00" % total_days),
        "%02d" % a.worked_days,
        "%02d" % a.sick_days,
        "00",
        "00",
        "00",
        "00",
        "000",
        "000",
        0,
        q(""),
        0,
        q("0000"),
        money(0),
        money(0),
        money(insurable_income(a, month_workdays)),
        money(0),
        money(a.rate_pension),
        money(0),
        money(a.rate_health),
        money(0),
        money(0),
        money(0),
        money(0),
        money(a.rate_upf),
        *[money(0)] * 7,
        0,
        a.correction,
        q(a.source),
    ]
    if len(fields) != 53:
        sys.exit("internal error: %d fields" % len(fields))
    return ",".join(str(f) for f in fields)


def load_defs(path):
    if not path.exists():
        sys.exit("missing %s" % path)
    return dict(re.findall(r'#let (\w+) = "([^"]*)"', path.read_text(encoding="utf-8")))


def ask(label, help_text, example, default=None, cast=str, fmt="%s"):
    print()
    print(label)
    print("  " + help_text)
    print("  example: " + example)
    suffix = " [%s]" % (fmt % default) if default is not None else ""
    while True:
        raw = input("> %s" % suffix + " ").strip()
        if not raw and default is not None:
            return default
        if not raw:
            continue
        try:
            return cast(raw)
        except ValueError:
            print("  invalid value")


def previous_month(today):
    first = today.replace(day=1)
    prev = first - datetime.timedelta(days=1)
    return prev.year, prev.month


def main():
    p = argparse.ArgumentParser(description="Generate НАП Декларация образец № 1 file (Empl2021 format) for СОЛ")
    p.add_argument("--defs", default=str(DEFS))
    p.add_argument("--non-working", action="append", default=[], type=datetime.date.fromisoformat, metavar="YYYY-MM-DD")
    p.add_argument("--working-saturday", action="append", default=[], type=datetime.date.fromisoformat, metavar="YYYY-MM-DD")
    p.add_argument("--month", type=int)
    p.add_argument("--year", type=int)
    p.add_argument("--first-day", type=int)
    p.add_argument("--last-day", type=int)
    p.add_argument("--sick-days", type=int)
    p.add_argument("--worked-days", type=int)
    p.add_argument("--out-dir", default=".")
    a = p.parse_args()

    EXTRA_NON_WORKING.update(a.non_working)
    EXTRA_WORKING.update(a.working_saturday)
    d = load_defs(Path(a.defs))
    a.eik = d.get("COMPANY_UIC") or ask("ЕИК", "9, 10 or 13 digits, field 'Код на задълженото лице'", "208848628")
    a.person_id = d.get("LNCH") or ask("ЛНЧ", "10 digits", "1006106507")
    a.id_type = 2
    a.insured_type = 12
    a.correction = 0
    a.source = "NRAD12008"
    a.surname = d.get("LAST_NAME_BG") or ask("Surname in Cyrillic", "converted to capitals automatically", "Иванов")
    first = d.get("FIRST_NAME_BG") or ask("First name in Cyrillic", "only the first letter is written (initials)", "Иван")
    a.initials = first[:1]

    print("Defaults")
    print("  ЕИК:            %s" % a.eik)
    print("  ЛНЧ:            %s" % a.person_id)
    print("  Name:           %s %s" % (a.surname, first))
    print("  Min income:     %s EUR" % MIN_INCOME)
    print("  Rates:          фонд „Пенсии“ %s%%, УПФ %s%%, здравно осигуряване %s%%" % (RATE_PENSION, RATE_UPF, RATE_HEALTH))
    print("  Holidays from:  %s" % HOLIDAYS_URL)

    year, month = previous_month(datetime.date.today())
    if a.year is None:
        a.year = ask("Year", "reporting year", "2026", year, int)
    if a.month is None:
        a.month = ask("Month", "reporting month 1-12; default is last month", "11", month, int)
    last_day = calendar.monthrange(a.year, a.month)[1]
    if a.first_day is None:
        a.first_day = ask("First day of insurance, or 00 whole month", "day of month when insurance started or resumed; 00 if insured from the start of the month", "16", 0, int, "%02d")
    if a.last_day is None:
        a.last_day = ask("Last day of insurance, or 00", "day of month when insurance ended; 00 if insurance continues to the end of the month", "20", 0, int, "%02d")
    if a.sick_days is None:
        a.sick_days = ask("Sick days", "days of temporary incapacity or benefit rights inside the insured period", "0", 0, int)
    month_workdays = working_days(a.year, a.month, 1, last_day)
    period_workdays = working_days(a.year, a.month, a.first_day or 1, a.last_day or last_day)
    print()
    print("Days in %04d-%02d" % (a.year, a.month))
    print("  calendar days:  %d" % last_day)
    off = sorted(d for d in non_working_days(a.year) if d.year == a.year and d.month == a.month and d.weekday() < 5)
    period_off = [x for x in off if (a.first_day or 1) <= x.day <= (a.last_day or last_day)]
    print("  insured period: %s to %s, working days in it: %d" % ("day %d" % a.first_day if a.first_day else "month start", a.last_day or "month end", period_workdays))
    print("  sick days: %d" % a.sick_days)
    print("  worked days calculated: %d" % max(period_workdays - a.sick_days, 0))
    if a.worked_days is None:
        estimate = max(period_workdays - a.sick_days, 0)
        a.worked_days = ask(
            "Worked days with contributions",
            "weekends and holidays excluded; holidays in the insured period: %s; %d working days in the month" % (", ".join(x.strftime("%d.%m") for x in period_off) or "none", month_workdays),
            "11",
            estimate,
            int,
        )
    a.rate_pension = RATE_PENSION
    a.rate_upf = RATE_UPF
    a.rate_health = RATE_HEALTH

    record = build_record(a, month_workdays)
    data = (record + "\r\n").encode("cp1251") + b"\x1a"
    out = Path(a.out_dir) / ("Empl2021_%s.txt" % a.eik)
    out.write_bytes(data)
    print()
    print(out)


if __name__ == "__main__":
    main()
