# fmw-ingesta

Motor de ingesta guiado por parametría, el **contrato** que esa parametría debe cumplir y su **validador**. Proyecto de demostración: todos los datos son sintéticos.

El repo hermano [`fmw-sql-lakehouse`](https://github.com/lucad-28/fmw-sql-lakehouse) guarda la parametría (un JSON por trigger y por fuente) y las herramientas del agente que la propone. Este repo **no** lo toca el agente: el agente no puede cambiar qué se acepta ni cómo se ingiere.

```
contrato/fuente.v1.schema.json   qué campos tiene una fuente (JSON Schema 2020-12)
contrato/trigger.v1.schema.json  qué campos tiene un trigger
contrato/validate.py             esquema + reglas cruzadas (trigger existe, llave/DAC/calidad apuntan a columnas, regex compila,
                                 PENDIENTE no pasa, gpg ⇔ .gpg, tabla bronce única). La CI del repo A lo usa en el tag contrato-v1
ddl/01_param_log.sql             fmw.param.{periodicidad,trigger,fuente}, fmw.log.ejecucion, volume de landing (idempotente)
motor.py                         job serverless: trigger → Drive → landing → GPG → DQ precarga → bronce (DAC con sha2+sal) → log
job.json                         definición del job (git_source = main, pausado por defecto)
```

> **Evidencia del ensayo:** [`docs/evidencia.md`](docs/evidencia.md)

## Flujo del motor
```mermaid
flowchart LR
  P[(fmw.param.fuente<br/>fmw.param.trigger)] --> T{¿toca el trigger?}
  T -- no --> X[fin]
  T -- sí --> D[Google Drive<br/>carpeta de la fuente] --> L[/Volume landing/]
  L --> G{¿gpg?} -- sí --> DG[descifrar con secret scope] --> R
  G -- no --> R[leer y validar columnas]
  R --> Q{DQ precarga} -- falla --> LOG
  Q -- ok --> B[(fmw.bronce.br_*<br/>DAC = sha2)] --> LOG[(fmw.log.ejecucion)]
```

## Uso
```bash
pip install -r requirements.txt
python -m pytest -q tests                      # validador y reglas del motor
python contrato/validate.py ../fmw-sql-lakehouse
python ddl/aplicar.py <perfil-databricks>      # crea o actualiza las tablas
databricks jobs create --json @job.json
```
Secretos que lee el motor (scope `fmw`, solo por nombre): `gdrive-sa`, `gdrive-carpeta-raiz`, `mascara-sal` y los que nombre cada fuente en `gpg`.

Licencia MIT.
