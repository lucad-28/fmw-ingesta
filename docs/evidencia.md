# Evidencia del motor y del contrato — ensayo (E1)

> **Ensayo** con datos 100 % sintéticos. La evidencia del circuito completo del agente (PRs, aprobaciones, KPI, pruebas negativas) está en [`fmw-sql-lakehouse/docs/evidencia.md`](https://github.com/lucad-28/fmw-sql-lakehouse/blob/main/docs/evidencia.md).

## Contrato fijo e inmutable
| Control | Evidencia |
|---|---|
| El repo de parametría valida contra una versión fija del contrato | `tools/contrato.py` descarga `contrato/` desde el tag `contrato-v1` |
| El tag no se puede borrar, mover ni reescribir | Ruleset `contrato-inmutable` (deletion, update, non_fast_forward). Intento de borrado como administrador: **422 — Cannot delete this tag** |
| El agente no puede tocar el contrato ni el motor | La GitHub App del agente no está instalada en este repo: intento de escritura → **403** |
| `main` solo cambia por PR revisado | Ruleset `main-protegida` sin bypass: PR, 1 aprobación, checks `tests` y `metadatos`, solo squash |

## Tests
`pytest`: **27 tests** en verde (15 del validador del contrato, 12 del motor): reglas cruzadas del contrato, `PENDIENTE` rechazado, triggers y columnas referenciadas, regex, GPG, cálculo de slots de ejecución, fecha desde el nombre del archivo, lectura csv/xlsx, calidad y descifrado GPG.

## Motor en Databricks (job `fmw-motor-ingesta`, serverless, pausado; ejecuciones forzadas por fuente)
| Fuente | Archivos | Filas en bronce | Estado en `fmw.log.ejecucion` |
|---|---|---|---|
| productos | 1 csv | 40 | OK |
| clientes | 1 csv | 120 | OK — DAC (`nro_documento`, `nombre_completo`, `email`) como sha2 con sal: 64 caracteres, 0 correos en claro |
| movimientos | 2 csv cifrados GPG | 160 | OK ×2 — descifrado con la llave del secret scope; carga incremental por fecha |
| tipo_cambio | 2 xlsx (hoja `tc`) | 4 | OK ×2 |
| agencias | 1 csv (`\|`) | 30 | OK |

La llave privada GPG, la sal de enmascaramiento y la cuenta de servicio de Drive viven solo en el secret scope de Databricks; el JSON de parametría solo nombra los secretos.
