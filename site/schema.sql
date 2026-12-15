-- The update checks counted: for each day (UTC) and version, how many. Nothing else is kept.
CREATE TABLE IF NOT EXISTS checks (
  day TEXT NOT NULL,
  version TEXT NOT NULL,
  n INTEGER NOT NULL,
  PRIMARY KEY (day, version)
) WITHOUT ROWID;
