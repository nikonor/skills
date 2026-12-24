#!/usr/bin/env python3
"""Трекер шагов по маршруту Москва — Владивосток.

Команды:
  add N [--date YYYY-MM-DD]  добавить шаги за день и напечатать отчёт
  status                     текущая позиция без добавления
  history [N]                последние N дней (по умолчанию 14)
  set-total N                исправить накопленный итог
  reset                      обнулить состояние

Состояние: $XDG_DATA_HOME/step-route/state.json (по умолчанию
~/.local/share/step-route/state.json; переопределение: STEP_ROUTE_STATE).
Только stdlib, Python 3.8+. Даты — MSK (UTC+3).
"""
import argparse
import csv
import json
import os
import sys
from datetime import datetime, timedelta, timezone

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROUTE_CSV = os.path.join(SKILL_DIR, "assets", "route.csv")
STATE_PATH = os.environ.get("STEP_ROUTE_STATE") or os.path.join(
    os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share"),
    "step-route",
    "state.json",
)
STEP_M = 0.71  # метров на шаг (из заголовка исходного файла)
# MSK — фиксированный UTC+3 (без перехода на летнее время с 2014 г.),
# не зависит от наличия системной базы таймзон (tzdata).
TZ = timezone(timedelta(hours=3), name="MSK")


def load_route():
    pts = []
    with open(ROUTE_CSV, encoding="utf-8", newline="") as f:
        for r in csv.reader(f, delimiter=";"):
            if len(r) < 8 or not r[0].strip().isdigit():
                continue
            try:
                pts.append({
                    "num": int(r[0]),
                    "name": r[1].strip(),
                    "region": r[2].strip(),
                    "km_from": float(r[5]),
                    "cum": int(r[7]),
                })
            except ValueError:
                continue
    if not pts:
        sys.exit(f"пустой файл маршрута: {ROUTE_CSV}")
    return pts


def load_state():
    try:
        with open(STATE_PATH, encoding="utf-8") as f:
            st = json.load(f)
    except FileNotFoundError:
        return {"total": 0, "days": []}
    st.setdefault("days", [])
    if "total" not in st:
        st["total"] = sum(d["steps"] for d in st["days"])
    return st


def save_state(st):
    d = os.path.dirname(STATE_PATH)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)


def fmt(n):
    return f"{n:,}".replace(",", " ")


def fmt_km(x):
    return f"{x:,.1f}".replace(",", " ").replace(".", ",")


def fmt_pct(x):
    return f"{x:.1f}".replace(".", ",")


def report(pts, st, added=None):
    S = st["total"]
    finish = pts[-1]
    vlad = next(p for p in pts if p["name"] == "Владивосток")
    km_now = S * STEP_M / 1000.0
    pct = 100.0 * S / finish["cum"] if finish["cum"] else 0.0

    lines = [f"👟 Москва → Владивосток — {datetime.now(TZ).strftime('%d.%m.%Y')}", ""]
    if added is not None:
        lines.append(f"Сегодня: {fmt(added)} шагов (~{fmt_km(added * STEP_M / 1000.0)} км)")
    lines.append(
        f"Всего:   {fmt(S)} из {fmt(finish['cum'])} шагов ({fmt_pct(pct)}%)"
        f" — {fmt_km(km_now)} км из {fmt_km(finish['km_from'])} км"
    )
    lines.append("")

    # Позиция на маршруте
    if S <= 0:
        lines.append("📍 Старт: Красная площадь, Москва. Маршрут ещё не пройден.")
    elif S >= finish["cum"]:
        over_km = km_now - finish["km_from"]
        lines.append(
            f"🏁 Финиш! Мост на Русский остров пройден"
            f" (ещё {fmt_km(over_km)} км за финишем)."
        )
    else:
        i = next(i for i, p in enumerate(pts) if p["cum"] >= S)
        if pts[i]["cum"] == S:
            lines.append(f"📍 Ты в пункте: {pts[i]['name']} ({fmt_km(pts[i]['km_from'])} км от Москвы).")
        else:
            prev, nxt = pts[i - 1], pts[i]
            left_km = nxt["km_from"] - km_now
            lines.append(
                f"📍 Между «{prev['name']}» и «{nxt['name']}»: "
                f"{fmt_km(km_now)} км от Москвы."
            )
            lines.append(
                f"   До «{nxt['name']}» осталось {fmt_km(left_km)} км ({fmt(nxt['cum'] - S)} шагов)."
            )

    # До Владивостока
    if S < vlad["cum"]:
        lines.append(
            f"⛰ До Владивостока: {fmt_km(vlad['km_from'] - km_now)} км "
            f"({fmt(vlad['cum'] - S)} шагов)."
        )

    # Достигнутые пункты за сегодня
    if added:
        lo = S - added
        passed = [p["name"] for p in pts if lo < p["cum"] <= S]
        if passed:
            lines.append("🎉 Достигнуты пункты: " + ", ".join(passed))

    # Темп и прогноз
    days = st["days"]
    if S > 0 and days:
        avg = S / len(days)
        lines.append(f"📈 Темп: {fmt(round(avg))} шагов/день за {len(days)} дн.")
        rem = finish["cum"] - S
        if rem > 0 and avg > 0:
            eta_days = rem / avg
            eta = datetime.now(TZ).date() + timedelta(days=round(eta_days))
            lines.append(f"🔮 При таком темпе финиш ~{eta.strftime('%d.%m.%Y')} (через {round(eta_days)} дн.)")
    return "\n".join(lines)


def cmd_add(pts, args):
    if args.steps < 0:
        sys.exit("шаги должны быть неотрицательными")
    date = args.date or datetime.now(TZ).strftime("%Y-%m-%d")
    try:
        datetime.strptime(date, "%Y-%m-%d")
    except ValueError:
        sys.exit(f"неверная дата: {date} (ожидаю YYYY-MM-DD)")
    st = load_state()
    idx = next((i for i, d in enumerate(st["days"]) if d["date"] == date), None)
    if idx is not None:
        old = st["days"][idx]["steps"]
        st["days"][idx]["steps"] = args.steps
        st["total"] += args.steps - old
    else:
        st["days"].append({"date": date, "steps": args.steps})
        st["days"].sort(key=lambda d: d["date"])
        st["total"] += args.steps
    save_state(st)
    print(report(pts, st, added=args.steps))


def cmd_status(pts, _args):
    print(report(pts, load_state()))


def cmd_history(pts, args):
    st = load_state()
    days = st["days"][-args.n:]
    if not days:
        print("Истории пока нет — первый вечер впереди.")
        return
    print(f"Последние дни (итого {fmt(st['total'])} шагов):")
    for d in days:
        print(f"  {d['date']}  {fmt(d['steps'])}")


def cmd_set_total(pts, args):
    if args.total < 0:
        sys.exit("итог должен быть неотрицательным")
    st = load_state()
    st["total"] = args.total
    save_state(st)
    print(f"Итог установлен: {fmt(args.total)} шагов.\n")
    print(report(pts, st))


def cmd_reset(pts, _args):
    save_state({"total": 0, "days": []})
    print("Состояние обнулено. Маршрут начинается с Красной площади.")


def main():
    ap = argparse.ArgumentParser(description="Трекер маршрута Москва — Владивосток")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("add", help="добавить шаги за день")
    p.add_argument("steps", type=int)
    p.add_argument("--date", help="YYYY-MM-DD (по умолчанию сегодня, MSK)")
    p.set_defaults(fn=cmd_add)

    p = sub.add_parser("status", help="текущая позиция")
    p.set_defaults(fn=cmd_status)

    p = sub.add_parser("history", help="последние дни")
    p.add_argument("n", nargs="?", type=int, default=14)
    p.set_defaults(fn=cmd_history)

    p = sub.add_parser("set-total", help="исправить итог")
    p.add_argument("total", type=int)
    p.set_defaults(fn=cmd_set_total)

    p = sub.add_parser("reset", help="обнулить состояние")
    p.set_defaults(fn=cmd_reset)

    args = ap.parse_args()
    pts = load_route()
    args.fn(pts, args)


if __name__ == "__main__":
    main()
