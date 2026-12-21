"""Project time ledger. No mouse positions, keystrokes or document data."""
import csv
from datetime import date, datetime, time, timedelta
from io import StringIO
from time import time as timestamp
from uuid import UUID
from zoneinfo import ZoneInfo

from flask import Response, jsonify
from sqlalchemy import select

from extensions import db
from models.project_time import ProjectTime
from models.users import AppUser

BERLIN = ZoneInfo("Europe/Berlin")
WORKSPACES = {
    "project", "map", "3d", "2d", "lv", "qs", "files", "mail", "structural_calculation",
    "energy_calculation", "sound_protection_calculation",
}
# Accept older manual entries without exposing their technical workspace in reports.
MANUAL_TITLES = {"office": "Büroarbeit", "meeting": "Besprechung", "site": "Ortstermin"}
MANUAL = WORKSPACES | MANUAL_TITLES.keys() | {"planning"}


def _title(value):
    if not isinstance(value, str) or len(value.strip()) > 300 or "\x00" in value:
        raise ValueError("Bitte einen Titel mit maximal 300 Zeichen eingeben.")
    return " ".join(value.split())


def day(value):
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        raise ValueError("Bitte ein gültiges Datum wählen.") from None


def _uncovered(start, end, recorded):
    for row in recorded:
        if start < row.started:
            yield start, min(row.started, end)
        start = max(start, row.ended)
        if start >= end:
            return
    if start < end:
        yield start, end


def activity(project_id, uid, body):
    start, end = body.get("start"), body.get("end")
    mode = body.get("workspace")
    now = int(timestamp())
    if (type(start) is not int or type(end) is not int or not 0 < end - start <= 90
            or start < now - 300 or end > now + 5 or not isinstance(mode, str) or mode not in WORKSPACES):
        raise ValueError("Ungültiges Zeitintervall. Bitte die Systemzeit prüfen.")
    # Serialize overlapping tabs and retries, even across projects. Read after locking.
    db.session.execute(select(AppUser.id).where(AppUser.id == uid).with_for_update()).scalar_one()
    recorded = list(db.session.scalars(select(ProjectTime).where(
        ProjectTime.user_id == uid, ProjectTime.ended >= start, ProjectTime.started < end
    ).order_by(ProjectTime.started)))
    added = 0
    for a, b in _uncovered(start, end, recorded):
        while a < b:
            work_day = datetime.fromtimestamp(a, BERLIN).date()
            midnight = datetime.combine(work_day + timedelta(days=1), time.min, BERLIN)
            stop = min(b, int(midnight.timestamp()))
            previous = next((r for r in recorded if r.ended == a and r.work_day == work_day
                             and r.project_id == project_id and r.workspace == mode), None)
            if previous:
                previous.ended = stop
                previous.seconds += stop - a
            else:
                db.session.add(ProjectTime(project_id=project_id, user_id=uid, workspace=mode,
                                           work_day=work_day, started=a, ended=stop, seconds=stop-a))
            added += stop - a
            a = stop
    db.session.commit()
    return jsonify(added=added)


def manual(project_id, uid, body):
    work_day = day(body.get("date"))
    minutes, mode = body.get("minutes"), body.get("workspace", "planning")
    note = _title(body.get("note", ""))
    if (work_day > datetime.now(BERLIN).date() or type(minutes) is not int or not 1 <= minutes <= 1440
            or not isinstance(mode, str) or mode not in MANUAL):
        raise ValueError("Bitte Datum und Dauer (1 Minute bis 24 Stunden) prüfen.")
    try:
        request_id = str(UUID(str(body.get("requestId"))))
    except ValueError:
        raise ValueError("Ungültige Buchungs-ID.") from None
    db.session.execute(select(AppUser.id).where(AppUser.id == uid).with_for_update()).scalar_one()
    prior = ProjectTime.query.filter_by(user_id=uid, request_id=request_id).first()
    if prior is None:
        db.session.add(ProjectTime(project_id=project_id, user_id=uid, work_day=work_day,
                                   workspace=mode, seconds=minutes*60, note=note, request_id=request_id))
        db.session.commit()
    elif (prior.project_id, prior.work_day, prior.workspace, prior.seconds, prior.note) != (
            project_id, work_day, mode, minutes*60, note):
        raise ValueError("Buchungs-ID bereits verwendet.")
    return jsonify(ok=True)


def update_title(project_id, uid, body):
    entry_id = body.get("entryId")
    if type(entry_id) is not int or entry_id <= 0 or entry_id > 2147483647:
        raise ValueError("Ungültige Buchungs-ID.")
    title = _title(body.get("note"))
    entry = ProjectTime.query.filter_by(id=entry_id, project_id=project_id, user_id=uid).first()
    if not entry:
        return jsonify(message="Buchung nicht gefunden."), 404
    if entry.started is not None:
        # The first interval holds the daily caption, even if later tools add more time.
        entry = ProjectTime.query.filter_by(
            project_id=project_id, user_id=uid, work_day=entry.work_day
        ).filter(ProjectTime.started.is_not(None)).order_by(ProjectTime.id).first()
    entry.note = title
    db.session.commit()
    return jsonify(ok=True)


def entries(project_id, uid, team, args):
    query = select(ProjectTime, AppUser.display_name, AppUser.username).join(
        AppUser, AppUser.id == ProjectTime.user_id).where(ProjectTime.project_id == project_id)
    if not team:
        query = query.where(ProjectTime.user_id == uid)
    first, last = args.get("from"), args.get("to")
    if first and last and day(first) > day(last):
        raise ValueError("Das Startdatum liegt nach dem Enddatum.")
    if first:
        query = query.where(ProjectTime.work_day >= day(first))
    if last:
        query = query.where(ProjectTime.work_day <= day(last))
    groups = {}
    for entry, name, username in db.session.execute(query.order_by(
            ProjectTime.work_day.desc(), ProjectTime.id.asc())):
        auto = entry.started is not None
        key = (entry.work_day, entry.user_id, None if auto else entry.id)
        row = groups.setdefault(key, dict(
            date=entry.work_day.isoformat(), person=name or username or "Teammitglied",
            area="Planung" if auto else MANUAL_TITLES.get(entry.workspace, "Planung"),
            auto=auto, seconds=0, note=entry.note,
            editableId=entry.id if entry.user_id == uid else None,
            removableId=entry.id if not auto and entry.user_id == uid else None,
        ))
        row["seconds"] += entry.seconds
    return list(groups.values())


def _cell(value):
    # Prevent spreadsheet formula execution even with leading whitespace.
    text = " ".join(str(value).split())
    return "'" + text if text.startswith(("=", "+", "-", "@")) else text


def export(project, rows):
    from services.project_service import _project_cost_center

    buf = StringIO(newline="")
    writer = csv.writer(buf, delimiter=";")
    writer.writerow(["Projekt", "Kostenstelle", "Datum", "Bearbeiter", "Tätigkeit",
                     "Dauer (hh:mm:ss)", "Stunden"])
    identity = [_cell(project.name), _cell(_project_cost_center(project))]

    def duration(seconds):
        return [f"{seconds//3600:02}:{seconds//60%60:02}:{seconds%60:02}",
                f"{seconds/3600:.4f}".replace(".", ",")]

    for item in reversed(rows):
        writer.writerow([*identity, day(item["date"]).strftime("%d.%m.%Y"), _cell(item["person"]),
                         _cell(item["note"] or item["area"]), *duration(item["seconds"])])
    writer.writerow(["Gesamt", "", "", "", "", *duration(sum(r["seconds"] for r in rows))])
    return Response("\ufeff" + buf.getvalue(), content_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="Stundenliste-{project.public_id}.csv"'})
