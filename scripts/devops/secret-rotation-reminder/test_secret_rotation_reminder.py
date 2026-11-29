import json
from datetime import date

import pytest
import secret_rotation_reminder as srr

TODAY = date(2026, 11, 28)
CSV = """name,owner,type,last_rotated,rotate_every_days
stripe-api-key,payments,api key,2026-06-01,90
database-password,platform,password,2026-09-20,90
github-deploy-token,devops,token,2026-10-25,30
tls-private-key,platform,certificate,2025-12-01,365
jwt-signing-key,backend,signing key,2026-11-10,
analytics-token,data,token,not-recorded,90
odd-date,data,token,last tuesday,90
"""


@pytest.fixture
def inventory(tmp_path):
    path = tmp_path / "inventory.csv"
    path.write_text(CSV, encoding="utf-8")
    return path


def test_parse_date_is_forgiving_but_not_silly():
    assert srr.parse_date("2026-11-28") == date(2026, 11, 28)
    assert srr.parse_date("2026/11/28") == date(2026, 11, 28)
    assert [srr.parse_date(x) for x in ("", None, "soon", "2026-13-01", "2026-1-5")] == [None] * 5


def test_assess_dates_and_statuses(inventory):
    items = {i["name"]: i for i in srr.assess(srr.load(inventory), TODAY, 90, 14)}
    stripe = items["stripe-api-key"]  # June 1 + 90 days = August 30
    assert (stripe["due"], stripe["days_left"], stripe["status"]) == ("2026-08-30", -90, "overdue")
    token = items["github-deploy-token"]  # October 25 + 30 days = November 24
    assert (token["due"], token["days_left"], token["status"]) == ("2026-11-24", -4, "overdue")
    tls = items["tls-private-key"]  # 2025-12-01 + 365 days = 2026-12-01
    assert (tls["due"], tls["days_left"], tls["status"]) == ("2026-12-01", 3, "soon")
    assert items["database-password"]["days_left"] == 21
    assert items["database-password"]["status"] == "ok"  # 21 days is outside the 14 day warning
    jwt = items["jwt-signing-key"]  # no days given, so the 90 day default applies
    assert (jwt["every_days"], jwt["due"], jwt["status"]) == (90, "2027-02-08", "ok")


def test_missing_and_unreadable_dates_are_flagged_not_hidden(inventory):
    items = {i["name"]: i for i in srr.assess(srr.load(inventory), TODAY, 90, 14)}
    assert items["analytics-token"]["status"] == "unknown"
    assert items["analytics-token"]["note"] == "no rotation date recorded"
    assert items["odd-date"]["note"] == "can't read the date 'last tuesday'"
    assert items["odd-date"]["due"] is None and items["odd-date"]["days_left"] is None


def test_the_most_urgent_comes_first(inventory):
    items = srr.assess(srr.load(inventory), TODAY, 90, 14)
    assert [i["name"] for i in items] == [
        "stripe-api-key", "github-deploy-token",  # overdue, worst first
        "analytics-token", "odd-date",  # no usable date
        "tls-private-key",  # due soon
        "database-password", "jwt-signing-key"]  # fine, soonest first


def test_bad_rotation_days_fall_back_to_the_default(tmp_path):
    rows = [{"name": "a", "last_rotated": "2026-11-01", "rotate_every_days": "soon"},
            {"name": "b", "last_rotated": "2026-11-01", "rotate_every_days": "0"},
            {"name": "c", "last_rotated": "2026-11-01", "rotate_every_days": "30.0"}]
    days = {i["name"]: i["every_days"] for i in srr.assess(rows, TODAY, 60, 14)}
    assert days == {"a": 60, "b": 60, "c": 30}


def test_when_wording():
    base = {"status": "ok", "note": ""}
    assert srr.when({**base, "days_left": 0}) == "due today"
    assert srr.when({**base, "days_left": 5}) == "due in 5 day(s)"
    assert srr.when({**base, "days_left": -2}) == "overdue by 2 day(s)"
    assert srr.when({"status": "unknown", "note": "no rotation date recorded"}) == (
        "no rotation date recorded")


def test_json_inventories(tmp_path):
    listing = tmp_path / "a.json"
    listing.write_text(json.dumps([{"Name": "x", "Last_Rotated": "2026-11-01"}]))
    wrapped = tmp_path / "b.json"
    wrapped.write_text(json.dumps({"secrets": [{"name": "y"}]}))
    assert srr.load(listing)[0] == {"name": "x", "last_rotated": "2026-11-01"}  # keys lower-cased
    assert srr.load(wrapped)[0]["name"] == "y"
    bad = tmp_path / "c.json"
    bad.write_text('{"secrets": "nope"}')
    with pytest.raises(ValueError):
        srr.load(bad)


@pytest.mark.parametrize("column", ["value", "Secret", "password", "api_key", "private_key"])
def test_a_file_containing_secrets_is_refused(tmp_path, column):
    path = tmp_path / "bad.csv"
    path.write_text(f"name,last_rotated,{column}\nx,2026-01-01,hunter2\n")
    with pytest.raises(ValueError, match="looks like the secrets themselves"):
        srr.check_for_real_secrets(srr.load(path))


def test_render_formats(inventory):
    items = srr.assess(srr.load(inventory), TODAY, 90, 14)
    text = srr.render(items, "text", False)
    assert text.splitlines()[0].startswith("  OVERDUE  stripe-api-key")
    assert "overdue by 90 day(s)  (last 2026-06-01, every 90d)" in text
    grouped = srr.render(items, "text", True)
    assert "\nplatform\n" in "\n" + grouped and "(no owner)" not in grouped
    markdown = srr.render(items, "markdown", False)
    assert markdown.startswith("| Secret | Type | Last rotated | Due | Status |")
    row = "| tls-private-key | certificate | 2025-12-01 | 2026-12-01 | due in 3 day(s) |"
    assert row in markdown
    csv_text = srr.render(items, "csv", False).splitlines()
    assert csv_text[0] == "name,owner,type,last_rotated,due,status,days_left"
    assert csv_text[1] == ('"stripe-api-key","payments","api key",2026-06-01,2026-08-30,'
                           'overdue,-90')
    assert json.loads(srr.render(items, "json", False))[0]["name"] == "stripe-api-key"


def test_cli_exit_codes_follow_fail_on(inventory, capsys):
    base = [str(inventory), "--today", "2026-11-28"]
    assert srr.main(base) == 1
    out = capsys.readouterr().out
    summary = "2 overdue, 2 with no usable date, 1 due within 14 days, 2 fine (as of 2026-11-28)."
    assert summary in out
    assert srr.main([*base, "--fail-on", "none"]) == 0
    capsys.readouterr()
    assert srr.main([*base, "--owner", "platform", "--fail-on", "overdue"]) == 0  # soon and ok only
    assert srr.main([*base, "--owner", "platform", "--fail-on", "soon"]) == 1
    assert srr.main([*base, "--owner", "data", "--fail-on", "unknown"]) == 1
    assert srr.main([*base, "--owner", "DATA", "--fail-on", "overdue"]) == 0  # case-insensitive


def test_cli_options_and_errors(inventory, tmp_path, capsys):
    assert srr.main([str(inventory), "--today", "2026-11-28", "--warn-days", "100",
                     "--fail-on", "none"]) == 0
    assert "3 due within 100 days, 0 fine" in capsys.readouterr().out  # database, tls and jwt
    assert srr.main([str(inventory), "--owner", "nobody"]) == 1
    assert "No secrets listed" in capsys.readouterr().err
    assert srr.main([str(tmp_path / "missing.csv")]) == 1
    leaky = tmp_path / "leaky.csv"
    leaky.write_text("name,last_rotated,password\nx,2026-01-01,oops\n")
    assert srr.main([str(leaky)]) == 1
    assert "Can't use that inventory" in capsys.readouterr().err
    for argv in (["--today", "tomorrow"], ["--default-days", "0"], ["--warn-days", "-1"]):
        with pytest.raises(SystemExit):
            srr.main([str(inventory), *argv])
