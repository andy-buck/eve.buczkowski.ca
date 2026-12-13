"""Save Eve's current UCI ranking (road and track) into _data/uci.yml.

Runs once a week from .github/workflows/uci.yml, which commits the file if it
changed. It can also be run by hand from a home computer:
    python3 scripts/fetch_uci.py
Uses only the Python standard library.

The numbers come from UCI DataRide (dataride.uci.ch), the free public site
behind the rankings on uci.org. If anything goes wrong (the UCI site is down,
blocks GitHub, or changes its layout), _data/uci.yml is left as it is, so the
website keeps showing the last good numbers. The file can also be edited by hand.
"""
import json
import re
import sys
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

LAST_NAME = "BUCZKOWSKI"
FIRST_NAME = "EVE"
BASE = "https://dataride.uci.ch/iframe"
DISCIPLINES = {"road": 10, "track": 9}
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "_data" / "uci.yml"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/126.0 Safari/537.36",
    "Accept": "application/json, text/javascript, */*; q=0.01",
    "X-Requested-With": "XMLHttpRequest",
}


def post(path, form):
    body = urllib.parse.urlencode(form).encode()
    request = urllib.request.Request(f"{BASE}/{path}", data=body, headers=HEADERS)
    with urllib.request.urlopen(request, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def field(d, *names):
    """Read a value from a DataRide record, whatever the capitalisation."""
    lower = {k.lower(): v for k, v in d.items()}
    for n in names:
        if n.lower() in lower and lower[n.lower()] not in (None, ""):
            return lower[n.lower()]
    return None


def records(data):
    """Every dict inside a DataRide answer (they nest lists in different ways)."""
    if isinstance(data, dict):
        yield data
        for v in data.values():
            yield from records(v)
    elif isinstance(data, list):
        for v in data:
            yield from records(v)


def get_text(path):
    request = urllib.request.Request(f"{BASE}/{path}", headers=HEADERS)
    with urllib.request.urlopen(request, timeout=30) as resp:
        return resp.read().decode("utf-8", "replace")


def try_json(label, fn):
    """Run one lookup, log a short preview, and return its answer (or None)."""
    try:
        answer = fn()
    except Exception as err:
        print(f"  {label}: failed ({err})")
        return None
    print(f"  {label}: {json.dumps(answer)[:600]}")
    return answer


def season_ids(discipline_id):
    """Season ids for a discipline, newest first. UCI wants one to list rankings."""
    ids = []
    for label, fn in (
        ("GetDisciplineSeasons POST", lambda: post("GetDisciplineSeasons/", {"disciplineId": discipline_id})),
        ("GetDisciplineSeasons GET", lambda: json.loads(get_text(f"GetDisciplineSeasons/?disciplineId={discipline_id}"))),
    ):
        answer = try_json(label, fn)
        for r in records(answer):
            sid = field(r, "Id", "DisciplineSeasonId", "SeasonId", "Value")
            year = field(r, "Year", "Season", "Name", "Text")
            if isinstance(sid, int) and sid not in [i for _, i in ids]:
                ids.append((str(year or ""), sid))
        if ids:
            break
    if not ids:
        # Fall back to the season menu on the rankings page itself.
        try:
            html = get_text(f"Rankings/{discipline_id}")
            print(f"  Rankings page: {len(html)} chars; iframe paths: "
                  f"{sorted(set(re.findall(r'/iframe/[A-Za-z]+', html)))[:30]}")
            for value, text in re.findall(r'<option[^>]*value="(\d+)"[^>]*>\s*([^<]*)', html):
                ids.append((text.strip(), int(value)))
        except Exception as err:
            print(f"  Rankings page: failed ({err})")
    # Newest season first: prefer the label with the highest year, then the highest id.
    ids.sort(key=lambda t: (max(map(int, re.findall(r"20\d\d", t[0])), default=0), t[1]), reverse=True)
    print(f"  seasons found: {ids[:6]}")
    return [sid for _, sid in ids]


def women_rankings(discipline_id):
    """The individual women's rankings for a discipline (junior and elite)."""
    base = {"disciplineId": discipline_id, "take": 200, "skip": 0, "page": 1, "pageSize": 200}
    attempts = [dict(base)]
    for sid in season_ids(discipline_id)[:2]:
        attempts.append(dict(base, disciplineSeasonId=sid, raceTypeId=0, categoryId=0))
        attempts.append(dict(base, disciplineSeasonId=sid))
    found = {}
    for form in attempts:
        data = try_json(f"RankingsDiscipline {form}", lambda: post("RankingsDiscipline/", form))
        for r in records(data):
            rid = field(r, "Id", "RankingId")
            name = field(r, "RankingName", "Name", "Title")
            if rid is None or not isinstance(name, str):
                continue
            low = name.lower()
            if "women" not in low or any(w in low for w in ("team", "nation", "para")):
                continue
            if form.get("disciplineSeasonId") and field(r, "DisciplineSeasonId", "SeasonId") is None:
                r["DisciplineSeasonId"] = form["disciplineSeasonId"]
            found[rid] = r
        if found:
            break
    if not found:
        print("::warning::No women's rankings recognised in any UCI answer above.")
    return list(found.values())


def eve_in(ranking, discipline_id):
    """Eve's line in one ranking, or None if she isn't in it."""
    rid = field(ranking, "Id", "RankingId")
    filters = [
        ("RaceTypeId", field(ranking, "RaceTypeId") or 0),
        ("CategoryId", field(ranking, "CategoryId") or 0),
        ("SeasonId", field(ranking, "DisciplineSeasonId", "SeasonId") or 0),
        ("MomentId", field(ranking, "MomentId") or 0),
        ("CountryId", 0),
        ("IndividualName", LAST_NAME),
        ("TeamName", ""),
    ]
    form = {"rankingId": rid, "disciplineId": discipline_id,
            "rankingTypeId": field(ranking, "RankingTypeId") or 1,
            "take": 40, "skip": 0, "page": 1, "pageSize": 40}
    for i, (name, value) in enumerate(filters):
        form[f"filter[filters][{i}][field]"] = name
        form[f"filter[filters][{i}][value]"] = value
    answer = post("ObjectRankings/", form)
    print(f"    {field(ranking, 'RankingName', 'Name', 'Title')}: {json.dumps(answer)[:400]}")
    for row in records(answer):
        who = str(field(row, "DisplayName", "FullName", "IndividualFullName", "Name") or "").upper()
        if LAST_NAME in who and FIRST_NAME in who and field(row, "Rank") is not None:
            return row
    return None


def ranking_link(ranking, discipline_id):
    q = urllib.parse.urlencode({
        "disciplineId": discipline_id,
        "groupId": field(ranking, "GroupId") or 0,
        "momentId": field(ranking, "MomentId") or 0,
        "disciplineSeasonId": field(ranking, "DisciplineSeasonId", "SeasonId") or 0,
        "rankingTypeId": field(ranking, "RankingTypeId") or 1,
        "categoryId": field(ranking, "CategoryId") or 0,
        "raceTypeId": field(ranking, "RaceTypeId") or 0,
    })
    return f"{BASE}/RankingDetails/{field(ranking, 'Id', 'RankingId')}?{q}"


def main():
    results = []
    for discipline, did in DISCIPLINES.items():
        try:
            rankings = women_rankings(did)
        except Exception as err:
            print(f"::warning::Could not list UCI {discipline} rankings: {err}")
            continue
        print(f"{discipline}: checking {len(rankings)} women's rankings")
        for ranking in rankings:
            name = field(ranking, "RankingName", "Name")
            try:
                row = eve_in(ranking, did)
            except Exception as err:
                print(f"  {name}: failed ({err})")
                continue
            if row is None:
                continue
            points = field(row, "Points")
            print(f"  {name}: #{field(row, 'Rank')}, {points} pts")
            results.append({
                "discipline": discipline,
                "ranking": name,
                "rank": int(field(row, "Rank")),
                "points": round(float(points), 2) if points is not None else None,
                "url": ranking_link(ranking, did),
            })

    if not results:
        print("::warning::Found no UCI rankings for Eve; keeping the last saved numbers.")
        return 0

    # Road first, then each discipline's best ranking first.
    results.sort(key=lambda r: (r["discipline"] != "road", r["rank"]))
    OUT.write_text(
        "# Eve's UCI rankings. Filled in once a week by scripts/fetch_uci.py.\n"
        "# Can be edited by hand; the next successful update overwrites it.\n"
        + json.dumps({"updated": date.today().strftime("%B %-d, %Y"), "rankings": results},
                     indent=2, ensure_ascii=False) + "\n")
    print(f"Saved {len(results)} rankings")
    return 0


if __name__ == "__main__":
    sys.exit(main())
