"""Generate the SEMI-SYNTHETIC service desk dataset as RAW dbt seeds.

Stdlib only, plus h3 for the location seed. Deterministic: the same seed writes
byte-identical CSVs on any machine, so the RAW layer can be committed and rebuilt.

What is real, and what is not
-----------------------------
Real:      New Zealand national public holidays, 1 Jul 2025 to 31 Dec 2026, with
           Mondayisation (raw_public_holidays.csv). They shape the whole flow:
           demand drops on the day, catches up the day after, and the business
           hours SLA clock does not run on them.
Synthetic: everything else. "Kōwhai Cloud" is a fictional software company. Its
           customers, agents, tickets, events and survey scores are generated.
           No record represents a real person, organisation or call. Categories
           and subjects are enumerated codes; there is no free text.

The RAW layer is deliberately a little dirty, as landed data usually is, so the
staging layer has real work to do. See SOURCE_QUIRKS below; each one is counted
and printed when the script runs.

    python -I scripts/generate_raw.py            writes seeds/raw/*.csv
"""

from __future__ import annotations

import csv
import math
import random
from datetime import date, datetime, time, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "seeds" / "raw"

SEED = 20261203
START = date(2025, 7, 1)
END = date(2026, 11, 30)                       # last day tickets are raised
EXTRACT_AT = datetime(2026, 11, 30, 18, 0)     # the landing snapshot: later events are not in RAW
OPEN_HOUR, CLOSE_HOUR = 8, 18                  # business hours, NZ local time

SOURCE_QUIRKS = {
    "channel_case": "channel arrives in mixed case with stray spaces ('Email ', 'PORTAL')",
    "priority_format": "priority arrives as 'P2', 'p2' or '2'",
    "duplicate_events": "about 0.3% of events are delivered twice with the same event_id",
    "customer_name_spaces": "some customer names carry leading or trailing spaces",
    "blank_agent": "assignment events for auto-routed tickets have an empty agent_id",
}

# ====================REAL_ANCHOR====================
# New Zealand national public holidays, as published by Employment New Zealand.
# Mondayised dates are the days the holiday is observed. Regional anniversary
# days are left out: they differ by region and this is a national desk.
PUBLIC_HOLIDAYS = [
    ("2025-10-27", "Labour Day", "N"),
    ("2025-12-25", "Christmas Day", "N"),
    ("2025-12-26", "Boxing Day", "N"),
    ("2026-01-01", "New Year's Day", "N"),
    ("2026-01-02", "Day after New Year's Day", "N"),
    ("2026-02-06", "Waitangi Day", "N"),
    ("2026-04-03", "Good Friday", "N"),
    ("2026-04-06", "Easter Monday", "N"),
    ("2026-04-27", "ANZAC Day (observed)", "Y"),
    ("2026-06-01", "King's Birthday", "N"),
    ("2026-07-10", "Matariki", "N"),
    ("2026-10-26", "Labour Day", "N"),
    ("2026-12-25", "Christmas Day", "N"),
    ("2026-12-28", "Boxing Day (observed)", "Y"),
]
HOLIDAYS = {date.fromisoformat(d) for d, _, _ in PUBLIC_HOLIDAYS}

# ====================REFERENCE_DATA====================
SLA_POLICIES = [
    # priority, clock, first response target, resolution target (minutes on that clock)
    ("P1", "24x7", 30, 240),
    ("P2", "business_hours", 120, 1200),
    ("P3", "business_hours", 480, 3000),
    ("P4", "business_hours", 1200, 6000),
]
POLICY = {p: (clock, resp, res) for p, clock, resp, res in SLA_POLICIES}

CATEGORIES = {
    # category: (team, weight, subjects)
    "access": ("Service Desk", 22, ["password_reset", "mfa_device", "account_locked", "sso_error"]),
    "how_to": ("Service Desk", 24, ["report_builder", "export_data", "user_roles", "notifications"]),
    "billing": ("Billing", 14, ["invoice_query", "plan_change", "refund_request", "payment_failed"]),
    "integration": ("Platform", 14, ["api_error", "webhook_failure", "rate_limit", "token_expiry"]),
    "performance": ("Platform", 10, ["slow_dashboard", "timeout", "sync_delay"]),
    "data_request": ("Service Desk", 10, ["bulk_import", "data_deletion", "audit_extract"]),
    "outage": ("Platform", 6, ["service_unavailable", "partial_outage", "login_outage"]),
}
CHANNELS = [("portal", 45), ("email", 30), ("chat", 15), ("phone", 10)]
SEGMENTS = [("Enterprise", 15, 3.0), ("Business", 45, 1.2), ("Starter", 40, 0.5)]
REGIONS = [
    ("Auckland", 34), ("Wellington", 11), ("Canterbury", 13), ("Waikato", 10), ("Bay of Plenty", 7),
    ("Otago", 5), ("Manawatū-Whanganui", 5), ("Hawke's Bay", 4), ("Northland", 3), ("Taranaki", 3),
    ("Nelson", 2), ("Southland", 2), ("Gisborne", 1),
]
NAME_A = ["Aroha", "Kauri", "Tōtara", "Harbour", "Southern", "Ridgeline", "Matai", "Riverstone",
          "Kea", "Rimu", "Tasman", "Pīwakawaka", "Summit", "Coastal", "Kahikatea", "Ōtaki",
          "Bluestone", "Fernleaf", "Kōtare", "Pounamu"]
NAME_B = ["Analytics", "Freight", "Health", "Logistics", "Retail", "Engineering", "Foods",
          "Learning", "Energy", "Legal", "Design", "Property", "Media", "Labs", "Supplies"]
NAME_C = ["Ltd", "Limited", "Group", "Co", "Holdings"]
FIRST = ["Aria", "Ben", "Chloe", "Daniel", "Ella", "Finn", "Grace", "Hemi", "Isla", "Jack",
         "Kiri", "Liam", "Mia", "Nikau", "Olivia", "Priya", "Quinn", "Rangi", "Sophie", "Tama",
         "Uma", "Vikram", "Wiremu", "Xin", "Yasmin", "Zoe"]
LAST = ["Anderson", "Brown", "Chen", "Davies", "Edwards", "Fifita", "Gupta", "Harris", "Ioane",
        "Jones", "Kumar", "Lee", "Morris", "Ngata", "O'Connor", "Patel", "Reid", "Smith",
        "Tuhiwai", "Walker", "Wong", "Young"]
TEAMS = [("Service Desk", 14), ("Platform", 7), ("Billing", 5)]

rng = random.Random(SEED)


def weighted(options):
    names = [o[0] for o in options]
    weights = [o[1] for o in options]
    return rng.choices(names, weights=weights, k=1)[0]


def fmt(ts: datetime) -> str:
    return ts.strftime("%Y-%m-%d %H:%M:%S")


def minute(ts: datetime) -> datetime:
    return ts.replace(second=0, microsecond=0)


# ====================BUSINESS_CLOCK====================
def is_business_day(d: date) -> bool:
    return d.weekday() < 5 and d not in HOLIDAYS


def next_business_moment(ts: datetime) -> datetime:
    d = ts.date()
    if is_business_day(d):
        open_at = datetime.combine(d, time(OPEN_HOUR))
        if ts < open_at:
            return open_at
        if ts < datetime.combine(d, time(CLOSE_HOUR)):
            return ts
    d += timedelta(days=1)
    while not is_business_day(d):
        d += timedelta(days=1)
    return datetime.combine(d, time(OPEN_HOUR))


def add_clock_minutes(ts: datetime, minutes: float, clock: str) -> datetime:
    """Move ts forward by `minutes` on the policy clock."""
    if clock == "24x7":
        return minute(ts + timedelta(minutes=minutes))
    ts = next_business_moment(ts)
    while True:
        close = datetime.combine(ts.date(), time(CLOSE_HOUR))
        available = (close - ts).total_seconds() / 60
        if minutes <= available:
            return minute(ts + timedelta(minutes=minutes))
        minutes -= available
        ts = next_business_moment(close)


# ====================CUSTOMERS====================
def build_customers():
    rows, used = [], set()
    for i in range(1, 121):
        while True:
            name = f"{rng.choice(NAME_A)} {rng.choice(NAME_B)} {rng.choice(NAME_C)}"
            if name not in used:
                used.add(name)
                break
        if rng.random() < 0.06:
            name = rng.choice([" ", "  "]) + name if rng.random() < 0.5 else name + " "
        segment = weighted([(s, w) for s, w, _ in SEGMENTS])
        since = START - timedelta(days=rng.randint(30, 1500)) if i <= 100 else \
            START + timedelta(days=rng.randint(0, (END - START).days - 60))
        rows.append({
            "customer_id": f"C{i:04d}",
            "customer_name": name,
            "segment": segment,
            "region": weighted(REGIONS),
            "customer_since": since.isoformat(),
        })
    return rows


# ====================AGENTS====================
def build_agents():
    rows, n = [], 0
    for team, size in TEAMS:
        for k in range(size + 2):                 # two extra per team join or leave mid-period
            n += 1
            started = START - timedelta(days=rng.randint(60, 1200))
            ended = ""
            if k == size:                            # a leaver
                ended = (START + timedelta(days=rng.randint(90, 400))).isoformat()
            elif k == size + 1:                      # a joiner
                started = START + timedelta(days=rng.randint(60, 380))
            rows.append({
                "agent_id": f"A{n:03d}",
                "agent_name": f"{rng.choice(FIRST)} {rng.choice(LAST)}",
                "team": team,
                "started_on": started.isoformat(),
                "left_on": ended,
            })
    return rows


def active_agents(agents, team, on: date):
    return [a for a in agents if a["team"] == team
            and date.fromisoformat(a["started_on"]) <= on
            and (not a["left_on"] or date.fromisoformat(a["left_on"]) > on)]


# ====================DEMAND====================
WEEKDAY_FACTOR = [1.25, 1.1, 1.0, 0.95, 0.8, 0.15, 0.12]


def daily_mean(d: date, incident_days: set) -> float:
    progress = (d - START).days / (END - START).days
    mean = 30 * (1 + 0.3 * progress) * WEEKDAY_FACTOR[d.weekday()]
    if d in HOLIDAYS:
        mean *= 0.2
    elif (d - timedelta(days=1)) in HOLIDAYS or (d.weekday() == 0 and (d - timedelta(days=3)) in HOLIDAYS):
        mean *= 1.35                                 # catch-up after a holiday
    if (d.month == 12 and d.day >= 20) or (d.month == 1 and d.day <= 12):
        mean *= 0.6                                  # summer holidays
    if d in incident_days:
        mean *= 1.8
    return mean


def created_time(d: date) -> datetime:
    if is_business_day(d) and rng.random() < 0.9:
        hour = rng.choices(range(OPEN_HOUR, CLOSE_HOUR), weights=[3, 6, 8, 7, 5, 6, 7, 6, 4, 2])[0]
    else:
        hour = rng.randint(0, 23)
    return datetime.combine(d, time(hour, rng.randint(0, 59)))


def pick_priority(category: str, incident: bool) -> str:
    if category == "outage":
        return weighted([("P1", 55 if incident else 20), ("P2", 35), ("P3", 10)])
    return weighted([("P1", 1), ("P2", 13), ("P3", 54), ("P4", 32)])


def lognormal(mean_factor: float, sigma: float) -> float:
    return math.exp(rng.gauss(math.log(mean_factor), sigma))


# ====================TICKETS_AND_EVENTS====================
def build_tickets(customers, agents):
    business_days = [START + timedelta(days=i) for i in range((END - START).days + 1)
                     if is_business_day(START + timedelta(days=i))]
    incident_days = set(rng.sample(business_days, 6))
    customer_weights = [dict((s, m) for s, _, m in SEGMENTS)[c["segment"]] for c in customers]
    category_options = [(c, w) for c, (_, w, _) in CATEGORIES.items()]

    tickets, events, csat = [], [], []
    seq = 0
    d = START
    while d <= END:
        incident = d in incident_days
        count = max(0, round(rng.gauss(daily_mean(d, incident_days), math.sqrt(daily_mean(d, incident_days)))))
        backlog_pressure = 1.0
        if incident or (d - timedelta(days=1)) in HOLIDAYS:
            backlog_pressure = 1.4
        for _ in range(count):
            seq += 1
            ticket_id = f"T{seq:06d}"
            customer = rng.choices(customers, weights=customer_weights, k=1)[0]
            if date.fromisoformat(customer["customer_since"]) > d:
                customer = customers[rng.randint(0, 99)]
            category = "outage" if incident and rng.random() < 0.35 else weighted(category_options)
            team, _, subjects = CATEGORIES[category]
            priority = pick_priority(category, incident)
            channel = "phone" if priority == "P1" and rng.random() < 0.5 else weighted(CHANNELS)
            created = created_time(d)
            if created > EXTRACT_AT:                   # raised after the snapshot: not in RAW yet
                seq -= 1
                continue
            clock, resp_target, res_target = POLICY[priority]

            tickets.append({
                "ticket_id": ticket_id,
                "customer_id": customer["customer_id"],
                "created_at": fmt(created),
                "channel": channel,
                "priority": priority,
                "category": category,
                "subject_code": rng.choice(subjects),
            })

            ev = []                                         # (ts, type, status, agent)
            ev.append((created, "created", "new", ""))

            pool = active_agents(agents, team, d) or active_agents(agents, "Service Desk", d)
            agent = rng.choice(pool)["agent_id"]
            assigned = add_clock_minutes(created, rng.uniform(1, 12 if priority == "P1" else 45), clock)
            auto_routed = rng.random() < 0.15
            ev.append((assigned, "assigned", "", "" if auto_routed else agent))

            responded = add_clock_minutes(assigned, resp_target * lognormal(0.5 * backlog_pressure, 0.65), clock)
            ev.append((responded, "responded", "open", agent))

            # Escalation: about 8% of desk tickets move to Platform part-way.
            cursor = responded
            if team == "Service Desk" and rng.random() < 0.08:
                cursor = add_clock_minutes(cursor, rng.uniform(30, 300), clock)
                platform = active_agents(agents, "Platform", cursor.date())
                if platform:
                    agent = rng.choice(platform)["agent_id"]
                    ev.append((cursor, "assigned", "", agent))

            # Work, with an optional wait on the customer that pauses the SLA clock.
            work = res_target * lognormal(0.45 * backlog_pressure, 0.75)
            if rng.random() < 0.35:
                first = work * rng.uniform(0.2, 0.6)
                cursor = add_clock_minutes(cursor, first, clock)
                ev.append((cursor, "status_changed", "pending_customer", agent))
                cursor = minute(cursor + timedelta(hours=rng.uniform(1, 96)))
                ev.append((cursor, "status_changed", "open", ""))
                work -= first
            cursor = add_clock_minutes(cursor, work, clock)
            ev.append((cursor, "status_changed", "resolved", agent))

            reopened = rng.random() < 0.05
            if reopened:
                cursor = minute(cursor + timedelta(hours=rng.uniform(4, 120)))
                ev.append((cursor, "status_changed", "open", ""))
                cursor = add_clock_minutes(cursor, res_target * lognormal(0.2, 0.6), clock)
                ev.append((cursor, "status_changed", "resolved", agent))
            resolved_at = cursor
            ev.append((minute(cursor + timedelta(days=3)), "status_changed", "closed", ""))

            # The snapshot is taken at EXTRACT_AT: later events have not happened yet.
            ev = [e for e in ev if e[0] <= EXTRACT_AT]
            for ts, etype, status, ag in ev:
                events.append({"ticket_id": ticket_id, "event_at": fmt(ts), "event_type": etype,
                               "new_status": status, "agent_id": ag})

            # Satisfaction survey: about 30% answer, scores fall when the ticket was slow.
            if resolved_at <= EXTRACT_AT and rng.random() < 0.3:
                slow = work > res_target * 0.9 or responded > add_clock_minutes(created, resp_target, clock)
                score = max(1, min(5, round(rng.gauss(3.0 if slow else 4.3, 0.9) - (0.6 if reopened else 0))))
                answered = minute(resolved_at + timedelta(hours=rng.uniform(1, 72)))
                if answered <= EXTRACT_AT:
                    csat.append({"ticket_id": ticket_id, "responded_at": fmt(answered), "score": score})
        d += timedelta(days=1)

    events.sort(key=lambda e: (e["event_at"], e["ticket_id"]))
    for i, e in enumerate(events, start=1):
        e["event_id"] = f"E{i:07d}"
    return tickets, events, csat, sorted(incident_days)


# ====================SOURCE_QUIRKS====================
def dirty(tickets, events):
    counts = dict.fromkeys(SOURCE_QUIRKS, 0)
    for t in tickets:
        r = rng.random()
        if r < 0.12:
            t["channel"] = t["channel"].upper(); counts["channel_case"] += 1
        elif r < 0.2:
            t["channel"] = t["channel"].capitalize() + " "; counts["channel_case"] += 1
        r = rng.random()
        if r < 0.1:
            t["priority"] = t["priority"].lower(); counts["priority_format"] += 1
        elif r < 0.18:
            t["priority"] = t["priority"][1:]; counts["priority_format"] += 1
    duplicated = []
    for e in events:
        duplicated.append(e)
        if rng.random() < 0.003:
            duplicated.append(dict(e)); counts["duplicate_events"] += 1
        if e["event_type"] == "assigned" and e["agent_id"] == "":
            counts["blank_agent"] += 1
    return duplicated, counts


# ====================LOCATIONS====================
# Synthetic, but valid: every ticket carries the Wellington site it was raised
# from. Points are drawn around the centre of a Wellington suburb, weighted
# roughly by where office workers are, with a small jitter (at most about 220 m)
# so they stay on land. The suburb centres are approximate; no point is a real
# address. A separate random stream is used, so adding locations leaves every
# other seed byte-identical.
#
# H3 cells at resolutions 8 to 12 are pre-computed here with h3-py, so no
# warehouse needs an H3 function (BigQuery has none built in).
WELLINGTON_SUBURBS = [
    # suburb, latitude, longitude, weight
    ("Wellington Central", -41.2865, 174.7762, 18),
    ("Te Aro", -41.2935, 174.7745, 14),
    ("Thorndon", -41.2765, 174.7775, 6),
    ("Kelburn", -41.2875, 174.7640, 4),
    ("Mount Cook", -41.3000, 174.7720, 5),
    ("Mount Victoria", -41.2955, 174.7850, 4),
    ("Newtown", -41.3125, 174.7790, 7),
    ("Berhampore", -41.3200, 174.7700, 3),
    ("Island Bay", -41.3330, 174.7725, 4),
    ("Brooklyn", -41.3055, 174.7640, 3),
    ("Hataitai", -41.3050, 174.7930, 3),
    ("Kilbirnie", -41.3185, 174.7945, 5),
    ("Miramar", -41.3160, 174.8150, 5),
    ("Karori", -41.2840, 174.7370, 6),
    ("Wadestown", -41.2655, 174.7710, 2),
    ("Ngaio", -41.2525, 174.7735, 2),
    ("Khandallah", -41.2450, 174.7910, 3),
    ("Johnsonville", -41.2235, 174.8045, 6),
    ("Newlands", -41.2240, 174.8200, 2),
    ("Tawa", -41.1690, 174.8290, 4),
]
LOCATION_SEED = SEED + 1
JITTER_DEGREES = 0.0010        # one standard deviation: about 110 m north-south
JITTER_CLIP = 2.0              # in standard deviations
H3_RESOLUTIONS = (8, 9, 10, 11, 12)
WELLINGTON_BOUNDS = (-41.36, -41.14, 174.70, 174.86)   # lat min, lat max, lon min, lon max


def build_locations(tickets):
    import h3                  # only this step needs it: pip install h3

    loc_rng = random.Random(LOCATION_SEED)
    names = [s[0] for s in WELLINGTON_SUBURBS]
    weights = [s[3] for s in WELLINGTON_SUBURBS]
    centres = {s[0]: (s[1], s[2]) for s in WELLINGTON_SUBURBS}
    lat_min, lat_max, lon_min, lon_max = WELLINGTON_BOUNDS

    def jitter():
        return max(-JITTER_CLIP, min(JITTER_CLIP, loc_rng.gauss(0, 1))) * JITTER_DEGREES

    rows = []
    for t in tickets:
        suburb = loc_rng.choices(names, weights)[0]
        lat0, lon0 = centres[suburb]
        lat = round(lat0 + jitter(), 6)
        lon = round(lon0 + jitter() / math.cos(math.radians(lat0)), 6)
        if not (lat_min <= lat <= lat_max and lon_min <= lon <= lon_max):
            raise ValueError(f"{t['ticket_id']} at {lat}, {lon} is outside Wellington")
        row = {"ticket_id": t["ticket_id"], "suburb": suburb, "latitude": f"{lat:.6f}", "longitude": f"{lon:.6f}"}
        for res in H3_RESOLUTIONS:
            row[f"h3_res_{res}"] = h3.latlng_to_cell(lat, lon, res)
        rows.append(row)
    return rows


# ====================WRITE====================
def write(name, rows, columns):
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / f"{name}.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=columns, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    print(f"  {name:<24} {len(rows):>7,} rows")


def main():
    customers = build_customers()
    agents = build_agents()
    tickets, events, csat, incident_days = build_tickets(customers, agents)
    events, counts = dirty(tickets, events)
    counts["customer_name_spaces"] = sum(1 for c in customers if c["customer_name"] != c["customer_name"].strip())

    print(f"seed {SEED}, {START} to {END}, extract at {EXTRACT_AT}")
    write("raw_public_holidays", [{"holiday_date": d, "holiday_name": n, "is_mondayised": m}
                                  for d, n, m in PUBLIC_HOLIDAYS],
          ["holiday_date", "holiday_name", "is_mondayised"])
    write("raw_sla_policies", [{"priority": p, "clock": c, "first_response_minutes": r, "resolution_minutes": s}
                               for p, c, r, s in SLA_POLICIES],
          ["priority", "clock", "first_response_minutes", "resolution_minutes"])
    write("raw_customers", customers, ["customer_id", "customer_name", "segment", "region", "customer_since"])
    write("raw_agents", agents, ["agent_id", "agent_name", "team", "started_on", "left_on"])
    write("raw_tickets", tickets, ["ticket_id", "customer_id", "created_at", "channel", "priority",
                                   "category", "subject_code"])
    write("raw_ticket_events", events, ["event_id", "ticket_id", "event_at", "event_type", "new_status", "agent_id"])
    write("raw_csat_responses", csat, ["ticket_id", "responded_at", "score"])
    write("raw_ticket_locations", build_locations(tickets),
          ["ticket_id", "suburb", "latitude", "longitude"] + [f"h3_res_{r}" for r in H3_RESOLUTIONS])
    print("synthetic incident days:", ", ".join(d.isoformat() for d in incident_days))
    print("source quirks:")
    for key, text in SOURCE_QUIRKS.items():
        print(f"  {counts[key]:>6,}  {text}")


if __name__ == "__main__":
    main()
