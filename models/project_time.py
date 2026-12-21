"""Active intervals are disjoint per user. Manual work has a duration and a day."""
from .base import db


class ProjectTime(db.Model):
    __tablename__ = "project_time_entries"
    __table_args__ = (
        db.Index("ix_project_time_day", "project_id", "work_day"),
        db.Index("ix_project_time_activity", "user_id", "ended"),
        db.UniqueConstraint("user_id", "request_id"),
        db.CheckConstraint("seconds > 0"),
    )

    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("app_users.id"), nullable=False)
    work_day = db.Column(db.Date, nullable=False)
    workspace = db.Column(db.String(40), nullable=False)
    seconds = db.Column(db.Integer, nullable=False)
    note = db.Column(db.String(300), nullable=False, default="")
    started = db.Column(db.BigInteger)
    ended = db.Column(db.BigInteger)
    request_id = db.Column(db.String(36))
