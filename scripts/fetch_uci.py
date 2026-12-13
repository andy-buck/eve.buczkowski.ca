"""Save Eve's current UCI ranking (road and track) into _data/uci.yml.

Runs once a week from .github/workflows/uci.yml, which commits the file if it
changed. It can also be run by hand from a home computer:
    python3 scripts/fetch_uci.py
Uses only the Python standard library.

The numbers come from UCI DataRide (dataride.uci.ch), the free public site
behind the rankings on uci.org. If anything goes wrong (the UCI site is down,
blocks GitHub, or changes its layout), _data/uci.yml is left as it is, so the
website keeps showing the last good numbers. The file can also be edited by hand.

How DataRide works (the same calls its own rankings pages make):
  GET  GetDisciplineSeasons/?disciplineId=10        seasons, with start/end dates
  GET  GetRankingsCategories/?disciplineId=..&disciplineSeasonId=..
                                                    categories (Women Elite, ...)
  POST RankingsDiscipline/                          the rankings for one category
  POST ObjectRankings/                              one ranking's rows, searchable
The POSTs take Kendo grid filters, e.g. filter[filters][0][field]=SeasonId,
filter[filters][0][operator]=eq, filter[filters][0][value]=477.
"""
import json
import re
import sys
import urllib.parse
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

LAST_NAME = "BUCZKOWSKI"
FIRST_NAME = "EVE"
UCI_ID = 10125265982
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


def call(path, form=None, query=None):
    url = f"{BASE}/{path}"
    if query:
        url += "?" + urllib.parse.urlencode(query)
    body = urllib.parse.urlencode(form).encode() if form is not None else None
    request = urllib.request.Request(url, data=body, headers=HEADERS)
    with urllib.request.urlopen(request, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def with_filters(form, filters):
    """Add filters the way DataRide's Kendo grids send them."""
    form["filter[logic]"] = "and"
    for i, (name, value) in enumerate(filters):
        form[f"filter[filters][{i}][field]"] = name
        form[f"filter[filters][{i}][operator]"] = "eq"
        form[f"filter[filters][{i}][value]"] = value
    return form


def dotnet_date(text):
    """'/Date(1792360800000)/' -> a date."""
    ms = int(re.search(r"-?\d+", text).group())
    return datetime.fromtimestamp(ms / 1000, timezone.utc).date()


def current_season(discipline_id):
    """The season running today (road seasons start in October)."""
    seasons = call("GetDisciplineSeasons/", query={"disciplineId": discipline_id})
    today = date.today()
    for s in seasons:
        if dotnet_date(s["StartDate"]) <= today <= dotnet_date(s["EndDate"]):
            return s
    return max(seasons, key=lambda s: s["Year"])


def women_rankings(discipline_id, season_id):
    """Individual women's rankings for the season (elite, U23 and junior)."""
    categories = call("GetRankingsCategories/", query={
        "disciplineId": discipline_id, "disciplineSeasonId": season_id})
    found = []
    for cat in categories:
        if not cat["Name"].startswith("Women"):
            continue
        form = with_filters(
            {"disciplineId": discipline_id, "take": 100, "skip": 0, "page": 1, "pageSize": 100},
            [("RaceTypeId", 0), ("CategoryId", cat["Id"]), ("SeasonId", season_id)])
        for group in call("RankingsDiscipline/", form):
            for r in group.get("Rankings") or []:
                # RankingTypeId 1 = riders (2 = teams, 3 = nations).
                if r.get("RankingTypeId") == 1:
                    found.append(r)
    return found


def eve_in(ranking):
    """Eve's line in one ranking, or None if she isn't in it."""
    form = with_filters(
        {"rankingId": ranking["Id"], "disciplineId": ranking["DisciplineId"],
         "rankingTypeId": ranking["RankingTypeId"],
         "take": 40, "skip": 0, "page": 1, "pageSize": 40},
        [("RaceTypeId", ranking["RaceTypeId"]), ("CategoryId", ranking["CategoryId"]),
         ("SeasonId", ranking["DisciplineSeasonId"]), ("MomentId", ranking["MomentId"]),
         ("CountryId", 0), ("IndividualName", LAST_NAME), ("TeamName", "")])
    for row in call("ObjectRankings/", form).get("data") or []:
        name = str(row.get("DisplayName") or "").upper()
        if row.get("UciId") == UCI_ID or (LAST_NAME in name and FIRST_NAME in name):
            return row
    return None


def ranking_link(r):
    q = urllib.parse.urlencode({
        "disciplineId": r["DisciplineId"], "groupId": r["GroupId"],
        "momentId": r["MomentId"], "disciplineSeasonId": r["DisciplineSeasonId"],
        "rankingTypeId": r["RankingTypeId"], "categoryId": r["CategoryId"],
        "raceTypeId": r["RaceTypeId"],
    })
    return f"{BASE}/RankingDetails/{r['Id']}?{q}"


def whole(points):
    """1011.0 -> 1011, 12.5 -> 12.5 (so the site doesn't show "1011.0 pts")."""
    if points is None:
        return None
    p = round(float(points), 2)
    return int(p) if p == int(p) else p


def main():
    results = []
    for discipline, did in DISCIPLINES.items():
        try:
            season = current_season(did)
            rankings = women_rankings(did, season["Id"])
        except Exception as err:
            print(f"::warning::Could not list UCI {discipline} rankings: {err}")
            continue
        print(f"{discipline} {season['Name']}: checking {len(rankings)} women's rankings")
        for ranking in rankings:
            name = ranking["RankingName"]
            try:
                row = eve_in(ranking)
            except Exception as err:
                print(f"  {name}: failed ({err})")
                continue
            if row is None:
                continue
            points = row.get("Points")
            print(f"  {name}: #{row['Rank']}, {points} pts")
            results.append({
                "discipline": discipline,
                "ranking": name,
                "rank": int(row["Rank"]),
                "points": whole(points),
                "url": ranking_link(ranking),
            })

    if not results:
        print("::warning::Found no UCI rankings for Eve; keeping the last saved numbers.")
        return 0

    # Road first, then each discipline's best ranking first.
    results.sort(key=lambda r: (r["discipline"] != "road", r["rank"]))
    today = date.today()
    OUT.write_text(
        "# Eve's UCI rankings. Filled in once a week by scripts/fetch_uci.py.\n"
        "# Can be edited by hand; the next successful update overwrites it.\n"
        "# The rankings box stays hidden on the site while this list is empty.\n"
        + json.dumps({"updated": f"{today:%B} {today.day}, {today.year}", "rankings": results},
                     indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8")
    print(f"Saved {len(results)} rankings")
    return 0


if __name__ == "__main__":
    sys.exit(main())
