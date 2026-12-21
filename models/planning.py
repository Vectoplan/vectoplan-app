"""One versioned set of inputs per discipline and building element."""
from .base import db


class PlanningInput(db.Model):
    __tablename__ = "planning_inputs"
    project_id = db.Column(db.Integer, db.ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True)
    discipline = db.Column(db.String(24), primary_key=True)
    element = db.Column(db.String(512), primary_key=True)
    version = db.Column(db.Integer, nullable=False)
    actor = db.Column(db.Integer, nullable=False)
    model = db.Column(db.String(256), nullable=False)
    payload = db.Column(db.JSON, nullable=False)
    outline = db.Column(db.JSON, nullable=True)
    changed = db.Column(db.DateTime(timezone=True), nullable=False)


class AcousticBook(db.Model):
    """Immutable acoustic assumptions and the exact committed CAD input per save."""
    __tablename__ = "acoustic_books"
    project_id = db.Column(db.Integer, db.ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True)
    version = db.Column(db.Integer, primary_key=True)
    model = db.Column(db.String(256), nullable=False)
    actor = db.Column(db.Integer, nullable=False)
    changed = db.Column(db.DateTime(timezone=True), nullable=False)
    changes = db.Column(db.JSON, nullable=False)
    design = db.Column(db.JSON, nullable=False)
    geometry_hash = db.Column(db.String(64), nullable=False)


class AcousticResult(db.Model):
    """Slot zero holds the last successful analysis. Positive slots freeze book outputs."""
    __tablename__ = "acoustic_results"
    project_id = db.Column(db.Integer, db.ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True)
    slot = db.Column(db.Integer, primary_key=True)
    version = db.Column(db.Integer, nullable=False)
    model = db.Column(db.String(256), nullable=False)
    engine = db.Column(db.String(40), nullable=False)
    payload = db.Column(db.LargeBinary, nullable=False)
    calculated = db.Column(db.DateTime(timezone=True), nullable=False)


class StructuralBook(db.Model):
    """Append-only revisions. The composite primary key resolves concurrent saves."""
    __tablename__ = "structural_books"
    project_id = db.Column(db.Integer, db.ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True)
    version = db.Column(db.Integer, primary_key=True)
    model = db.Column(db.String(256), nullable=False)
    actor = db.Column(db.Integer, nullable=False)
    changed = db.Column(db.DateTime(timezone=True), nullable=False)
    elements = db.Column(db.JSON, nullable=False)
    changes = db.Column(db.JSON, nullable=False)
    stamps = db.Column(db.JSON, nullable=False)
