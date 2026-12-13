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


def women_rankings(discipline_id):
    """The individual women's rankings for a discipline (junior and elite)."""
    data = post("RankingsDiscipline/", {"disciplineId": discipline_id, "take": 200,
                                        "skip": 0, "page": 1, "pageSize": 200})
    found = {}
    for r in records(data):
        rid = field(r, "Id", "RankingId")
        name = field(r, "RankingName", "Name", "Title")
        if rid is None or not isinstance(name, str):
            continue
        low = name.lower()
        if "women" not in low or any(w in low for w in ("team", "nation", "para")):
            continue
        found[rid] = r
    if not found:
        # Show what UCI sent back, so the matching above can be fixed.
        print(f"::warning::No women's rankings recognised. UCI answered: "
              f"{json.dumps(data)[:3000]}")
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
