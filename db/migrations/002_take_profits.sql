ALTER TABLE signals ADD COLUMN tp1 double precision;
ALTER TABLE signals ADD COLUMN tp2 double precision;
ALTER TABLE signals ADD COLUMN tp3 double precision;
ALTER TABLE signals ADD COLUMN tp_hit integer DEFAULT 0;
ALTER TABLE signals ADD COLUMN trend text;
