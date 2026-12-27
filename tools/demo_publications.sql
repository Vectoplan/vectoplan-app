-- Run once on existing vectoplan-app databases. New installations use db.create_all().
CREATE TABLE IF NOT EXISTS demo_publications (
    project_id INTEGER PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
    publisher VARCHAR(160) NOT NULL,
    slug VARCHAR(40) NOT NULL UNIQUE
);
