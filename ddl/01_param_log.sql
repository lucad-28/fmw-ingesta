-- Tablas del framework en el catálogo fmw (Databricks / Delta). Idempotente: se puede reejecutar.
CREATE SCHEMA IF NOT EXISTS fmw.param;
CREATE SCHEMA IF NOT EXISTS fmw.log;
CREATE SCHEMA IF NOT EXISTS fmw.bronce;
CREATE SCHEMA IF NOT EXISTS fmw.landing;
CREATE VOLUME IF NOT EXISTS fmw.landing.archivos;

-- Catálogo de periodicidades que el motor sabe ejecutar (lo mantiene el motor, no el agente)
CREATE TABLE IF NOT EXISTS fmw.param.periodicidad (
  codigo STRING NOT NULL,
  descripcion STRING NOT NULL
);
MERGE INTO fmw.param.periodicidad t
USING (SELECT * FROM VALUES ('D','diaria'), ('S','semanal'), ('M','mensual'), ('EV','evento: archivo nuevo'), ('MAN','manual') AS s(codigo, descripcion)) s
ON t.codigo = s.codigo
WHEN MATCHED THEN UPDATE SET descripcion = s.descripcion
WHEN NOT MATCHED THEN INSERT (codigo, descripcion) VALUES (s.codigo, s.descripcion);

-- Triggers y fuentes: el JSON completo más la procedencia del despliegue
CREATE TABLE IF NOT EXISTS fmw.param.trigger (
  nombre STRING NOT NULL,
  periodicidad STRING NOT NULL,
  hora STRING,
  dia INT,
  activo BOOLEAN NOT NULL,
  json STRING NOT NULL,
  hash STRING NOT NULL,
  commit_sha STRING,
  pr INT,
  autor_pr STRING,
  aprobador_pr STRING,
  aprobador_despliegue STRING,
  fecha_actualizacion TIMESTAMP NOT NULL
);
ALTER TABLE fmw.param.trigger ADD CONSTRAINT ck_periodicidad CHECK (periodicidad IN ('D','S','M','EV','MAN'));

CREATE TABLE IF NOT EXISTS fmw.param.fuente (
  fuente_id STRING NOT NULL,
  trigger STRING NOT NULL,
  activo BOOLEAN NOT NULL,
  json STRING NOT NULL,
  hash STRING NOT NULL,
  commit_sha STRING,
  pr INT,
  autor_pr STRING,
  aprobador_pr STRING,
  aprobador_despliegue STRING,
  fecha_actualizacion TIMESTAMP NOT NULL
);

-- Auditoría de cada archivo procesado por el motor
CREATE TABLE IF NOT EXISTS fmw.log.ejecucion (
  ejecucion_id STRING NOT NULL,
  run_id STRING,
  fuente_id STRING NOT NULL,
  archivo STRING,
  tabla_bronce STRING,
  estado STRING NOT NULL,
  filas_leidas BIGINT,
  filas_escritas BIGINT,
  dq STRING,
  error STRING,
  inicio TIMESTAMP NOT NULL,
  fin TIMESTAMP
);
ALTER TABLE fmw.log.ejecucion ADD CONSTRAINT ck_estado CHECK (estado IN ('OK','ERROR','DQ_ERROR','SIN_ARCHIVOS'));
