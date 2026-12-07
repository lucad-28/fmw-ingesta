# Evidencia del motor y del contrato

> Datos 100 % sintéticos. Etapas: ensayo (E1) y cierre con aprobación humana (E2). La evidencia del circuito completo del agente (PRs, aprobaciones, KPI, pruebas negativas) está en [`fmw-sql-lakehouse/docs/evidencia.md`](https://github.com/lucad-28/fmw-sql-lakehouse/blob/main/docs/evidencia.md).

## Contrato fijo e inmutable
| Control | Evidencia |
|---|---|
| El repo de parametría valida contra una versión fija del contrato | `tools/contrato.py` descarga `contrato/` desde el tag `contrato-v1` |
| El tag no se puede borrar, mover ni reescribir | Ruleset `contrato-inmutable` (deletion, update, non_fast_forward). Intento de borrado como administrador: **422 — Cannot delete this tag** |
| El agente no puede tocar el contrato ni el motor | La GitHub App del agente no está instalada en este repo: intento de escritura → **403** |
| `main` solo cambia por PR revisado | Ruleset `main-protegida` sin bypass: PR, 1 aprobación, checks `tests` y `metadatos`, solo squash |

## Tests
`pytest`: **28 tests** en verde (15 del validador del contrato, 13 del motor): reglas cruzadas del contrato, `PENDIENTE` rechazado, triggers y columnas referenciadas, regex, GPG, cálculo de slots de ejecución, fecha desde el nombre del archivo, lectura csv/xlsx, calidad, descifrado GPG y reproceso.

## Motor en Databricks (job `fmw-motor-ingesta`, serverless, pausado; ejecuciones forzadas por fuente)

### Ensayo (E1)
| Fuente | Archivos | Filas en bronce | Estado en `fmw.log.ejecucion` |
|---|---|---|---|
| productos | 1 csv | 40 | OK |
| clientes | 1 csv | 120 | OK — DAC (`nro_documento`, `nombre_completo`, `email`) como sha2 con sal: 64 caracteres, 0 correos en claro |
| movimientos | 2 csv cifrados GPG | 160 | OK ×2 — descifrado con la llave del secret scope; carga incremental por fecha |
| tipo_cambio | 2 xlsx (hoja `tc`) | 4 | OK ×2 |
| agencias | 1 csv (`\|`) | 30 | OK |

### Cierre (E2): fuentes aprobadas y desplegadas por una persona
| Fuente | Archivos | Filas en bronce | Estado en `fmw.log.ejecucion` |
|---|---|---|---|
| proveedores | 1 csv | 60 | OK — DAC (`nombre_contacto`, `email_contacto`, `telefono_contacto`) como sha2 con sal |
| pagos | 2 csv cifrados GPG (`;`) | 140 | OK ×2 — incremental por fecha; DAC `nro_tarjeta` |
| tasas | 2 xlsx (hoja `tasas`) | 24 | OK ×2 — llave compuesta `producto` + `plazo_dias` |
| cajeros | 1 csv (`\|`) | 40 | OK, y OK de nuevo tras `--reprocesar` (ver abajo) — DAC `custodio_nombre`, `custodio_dni` |

**Reproceso de cajeros.** La primera carga tipó `ubigeo` como entero (hallazgo de E2; 25 de 40 perdieron el cero a la izquierda). Tras desplegar la parametría corregida ([fmw-sql-lakehouse#17](https://github.com/lucad-28/fmw-sql-lakehouse/pull/17)), el motor no volvía a leer un archivo ya `OK`, y `ck_estado` no permite otro estado. Se agregó `--reprocesar` ([#3](https://github.com/lucad-28/fmw-ingesta/pull/3)): la fuente se recarga y el log suma una fila nueva sin borrar la anterior. Resultado: `ubigeo` `string`, 40/40 con 6 dígitos.

La llave privada GPG, la sal de enmascaramiento y la cuenta de servicio de Drive viven solo en el secret scope de Databricks; el JSON de parametría solo nombra los secretos.
