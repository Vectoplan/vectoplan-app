"""Permanent Filecloud offer numbers. Reservations outlive even a hard delete."""
from datetime import timezone
from hashlib import sha256
from zoneinfo import ZoneInfo

from sqlalchemy import event, func, select, text

from .base import db


numbers = db.Table(
    "filecloud_project_numbers",
    db.Column("public_id", db.String(120), primary_key=True),
    db.Column("scope", db.String(64), nullable=False),
    db.Column("year", db.Integer, nullable=False),
    db.Column("serial", db.Integer, nullable=False),
    db.UniqueConstraint("scope", "year", "serial"),
)


def _series(project):
    owner = ("company:" + project.auth_account_id.strip() if project.auth_account_id
             else "user:" + str(project.auth_owner_user_id or project.owner_user_id))
    created = project.created_at
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    return sha256(owner.encode()).hexdigest(), created.astimezone(ZoneInfo("Europe/Berlin")).year


def reserve(mapper, connection, project):
    if project.is_demo:
        return
    scope, year = _series(project)
    # PostgreSQL writers for the same series wait until commit. SQLite already
    # holds its writer lock because this runs after the project INSERT.
    if connection.dialect.name == "postgresql":
        connection.execute(text("SELECT pg_advisory_xact_lock(:company, :year)"),
                           dict(company=int(scope[:7], 16), year=year))
    last = connection.scalar(select(func.max(numbers.c.serial)).where(
        numbers.c.scope == scope, numbers.c.year == year))
    connection.execute(numbers.insert().values(public_id=project.public_id, scope=scope,
                                              year=year, serial=(last or 0) + 1))


def register(project_model):
    projects = project_model.__table__
    # DDL ordering only. An FK with cascading deletes would release old numbers.
    numbers.add_is_dependent_on(projects)

    @event.listens_for(numbers, "after_create")
    def backfill(table, connection, **kwargs):
        p = projects.c
        rows = connection.execute(select(p.public_id, p.created_at, p.auth_account_id,
                                         p.auth_owner_user_id, p.owner_user_id)
                                  .where(p.is_demo.is_(False)).order_by(p.created_at, p.id))
        counts, records = {}, []
        for project in rows:
            scope, year = _series(project)
            serial = counts[scope, year] = counts.get((scope, year), 0) + 1
            records.append(dict(public_id=project.public_id, scope=scope, year=year, serial=serial))
        if records:
            connection.execute(numbers.insert(), records)

    event.listen(project_model, "after_insert", reserve)


def reference(project):
    from sqlalchemy.orm import object_session

    if not getattr(project, "_sa_instance_state", None) or project.is_demo:
        return ""
    session = object_session(project)
    if session is None:
        return ""
    row = session.execute(select(numbers.c.year, numbers.c.serial).where(
        numbers.c.public_id == project.public_id)).first()
    return f"{row.year % 100:02d}AN-{row.serial:03d}" if row else ""
