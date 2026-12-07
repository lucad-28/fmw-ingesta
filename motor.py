"""Motor de ingesta guiado por parametría. Corre como job serverless de Databricks.

Por cada fuente activa en fmw.param.fuente cuyo trigger "toca": lista su carpeta de Google Drive, copia a landing
los archivos nuevos que cumplen patron_archivo, descifra GPG si aplica, valida calidad (precarga), enmascara las
columnas DAC y escribe en fmw.bronce.<tabla_bronce>. Cada archivo deja una fila en fmw.log.ejecucion.

Parámetros: --fuente <id> (forzar una fuente) · --todas (forzar todas) · --run-id <id del run> · --reprocesar (con --fuente: recargar archivos ya OK)
"""
import argparse, io, json, os, re, uuid
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

LIMA = ZoneInfo("America/Lima")
DRIVE = "https://www.googleapis.com/drive/v3"
SCOPE = "fmw"  # secret scope de Databricks
TIPOS = {"string": "string", "int": "bigint", "decimal": "decimal(38,6)", "date": "date",
         "timestamp": "timestamp", "boolean": "boolean"}


# ---------- reglas puras (con tests en tests/test_motor.py) ----------
def ultimo_slot(trigger, ahora):
    """Último instante programado <= ahora para triggers D/S/M (hora de Lima)."""
    h, m = map(int, trigger["hora"].split(":"))
    s = ahora.replace(hour=h, minute=m, second=0, microsecond=0)
    p = trigger["periodicidad"]
    if p == "D":
        return s if s <= ahora else s - timedelta(days=1)
    if p == "S":
        s -= timedelta(days=(s.isoweekday() - trigger["dia"]) % 7)
        return s if s <= ahora else s - timedelta(days=7)
    s = s.replace(day=trigger["dia"])  # M
    if s > ahora:
        anterior = s.replace(day=1) - timedelta(days=1)
        s = s.replace(year=anterior.year, month=anterior.month)
    return s


def toca(trigger, ahora, ultimo_ok, forzar=False):
    if forzar:
        return True
    if not trigger["activo"] or trigger["periodicidad"] == "MAN":
        return False
    if trigger["periodicidad"] == "EV":  # evento: en cada corrida se buscan archivos nuevos
        return True
    return ultimo_ok is None or ultimo_ok < ultimo_slot(trigger, ahora)


def fecha_desde_nombre(nombre, objeto):
    f = objeto.get("fecha")
    if not f:
        return None
    m = re.search(objeto["patron_archivo"], nombre)
    return datetime.strptime(m.group(f["grupo_regex"]), f["formato"]).date()


def leer(datos, objeto):
    """Devuelve un DataFrame de pandas con todas las columnas como texto, en el orden declarado."""
    import pandas as pd

    lect, cols = objeto.get("lectura", {}), [c["nombre"] for c in objeto["columnas"]]
    if objeto["formato"] == "csv":
        df = pd.read_csv(io.BytesIO(datos), sep=lect.get("sep", ","), dtype=str, keep_default_na=False,
                         header=0 if lect.get("header", True) else None, encoding=lect.get("encoding", "utf-8"))
    else:
        df = pd.read_excel(io.BytesIO(datos), sheet_name=lect["hoja"], dtype=str).fillna("")
    if not lect.get("header", True):
        df.columns = cols[: len(df.columns)]
    df.columns = [str(c).strip().lower() for c in df.columns]
    faltan, sobran = set(cols) - set(df.columns), set(df.columns) - set(cols)
    if faltan or sobran:  # el esquema del archivo no coincide con la parametría aprobada
        raise ValueError(f"columnas distintas a la parametría: faltan {sorted(faltan)}, sobran {sorted(sobran)}")
    return df[cols].apply(lambda s: s.str.strip())


def calidad(df, reglas):
    """Reglas de precarga sobre los valores originales (antes de enmascarar). Devuelve fallos por regla."""
    out = []
    for r in reglas:
        s = df[r["columna"]]
        if r["regla"] == "not_null":
            fallos = (s == "").sum()
        elif r["regla"] == "unique":
            fallos = s[s != ""].duplicated(keep=False).sum()
        else:
            rx = re.compile(r["patron"])
            fallos = s.map(lambda v: v != "" and rx.search(v) is None).sum()
        out.append({**r, "fallos": int(fallos)})
    return out


def descifrar(datos, llave_armada, passphrase):
    import pgpy

    llave, _ = pgpy.PGPKey.from_blob(llave_armada)
    with llave.unlock(passphrase):
        msg = llave.decrypt(pgpy.PGPMessage.from_blob(datos)).message
    return msg.encode() if isinstance(msg, str) else bytes(msg)


# ---------- Google Drive (solo lectura, cuenta de servicio) ----------
def drive_sesion(sa_info):
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2 import service_account

    return AuthorizedSession(service_account.Credentials.from_service_account_info(
        sa_info, scopes=["https://www.googleapis.com/auth/drive.readonly"]))


def drive_listar(s, padre, solo_carpetas=False):
    q = f"'{padre}' in parents and trashed=false"
    q += " and mimeType='application/vnd.google-apps.folder'" if solo_carpetas else ""
    r = s.get(f"{DRIVE}/files", params={"q": q, "fields": "files(id,name)", "pageSize": 1000})
    r.raise_for_status()
    return r.json()["files"]


def drive_bajar(s, file_id):
    r = s.get(f"{DRIVE}/files/{file_id}", params={"alt": "media"})
    r.raise_for_status()
    return r.content


# ---------- Spark ----------
def a_bronce(spark, df, objeto, fecha, archivo, ejecucion_id, sal):
    from pyspark.sql import functions as F
    from pyspark.sql.types import StringType, StructField, StructType

    esquema = StructType([StructField(c, StringType()) for c in df.columns])
    filas = [[None if v == "" else v for v in fila] for fila in df.itertuples(index=False)]
    sdf = spark.createDataFrame(filas, esquema)
    for c in objeto["columnas"]:
        sdf = sdf.withColumn(c["nombre"], F.col(c["nombre"]).cast(TIPOS[c["tipo"]]))
    for c in objeto["dac"]:  # enmascarado irreversible con sal secreta
        sdf = sdf.withColumn(c, F.sha2(F.concat(F.lit(sal), F.col(c).cast("string")), 256))
    if fecha:
        sdf = sdf.withColumn(objeto["fecha"]["columna"], F.lit(fecha))
    sdf = (sdf.withColumn("_archivo", F.lit(archivo)).withColumn("_ejecucion_id", F.lit(ejecucion_id))
              .withColumn("_fecha_carga", F.current_timestamp()))
    tabla = f"fmw.bronce.{objeto['tabla_bronce']}"
    escritor = sdf.write.mode("overwrite")
    if objeto["carga"] == "incremental" and spark.catalog.tableExists(tabla):
        escritor = escritor.option("replaceWhere", f"{objeto['fecha']['columna']} = DATE'{fecha.isoformat()}'")
    else:
        escritor = escritor.option("overwriteSchema", "true")
    escritor.saveAsTable(tabla)
    return sdf.count()


def ya_procesados(log, reprocesar=None):
    """Archivos que no se vuelven a cargar (OK o DQ_ERROR). Con reprocesar=<fuente_id> se ignoran los de esa
    fuente: se recargan y el log suma una fila nueva sin borrar la anterior (auditoría)."""
    return {(r["fuente_id"], r["archivo"]) for r in log
            if r["estado"] in ("OK", "DQ_ERROR") and r["fuente_id"] != reprocesar}


def registrar(spark, filas):
    from pyspark.sql.types import LongType, StringType, StructField, StructType, TimestampType

    S, L, T = StringType(), LongType(), TimestampType()
    campos = [("ejecucion_id", S), ("run_id", S), ("fuente_id", S), ("archivo", S), ("tabla_bronce", S), ("estado", S),
              ("filas_leidas", L), ("filas_escritas", L), ("dq", S), ("error", S), ("inicio", T), ("fin", T)]
    esquema = StructType([StructField(n, t) for n, t in campos])
    spark.createDataFrame([tuple(f.get(n) for n, _ in campos) for f in filas], esquema) \
         .write.mode("append").saveAsTable("fmw.log.ejecucion")


def procesar_fuente(spark, drive, raiz, fuente, secreto, procesados, run_id, sal):
    filas, ahora = [], lambda: datetime.now(timezone.utc)
    base = {"run_id": run_id, "fuente_id": fuente["fuente_id"]}
    carpeta = [c for c in drive_listar(drive, raiz, True) if c["name"] == fuente["origen"]["carpeta"]]
    archivos = drive_listar(drive, carpeta[0]["id"]) if carpeta else []
    for objeto in fuente["objetos"]:
        nuevos = sorted((a for a in archivos if re.search(objeto["patron_archivo"], a["name"])
                         and (fuente["fuente_id"], a["name"]) not in procesados), key=lambda a: a["name"])
        if not nuevos:
            filas.append({**base, "ejecucion_id": str(uuid.uuid4()), "tabla_bronce": objeto["tabla_bronce"],
                          "estado": "SIN_ARCHIVOS", "inicio": ahora(), "fin": ahora()})
        for a in nuevos:
            fila = {**base, "ejecucion_id": str(uuid.uuid4()), "archivo": a["name"],
                    "tabla_bronce": objeto["tabla_bronce"], "inicio": ahora()}
            try:
                datos = drive_bajar(drive, a["id"])
                destino = f"/Volumes/fmw/landing/archivos/{fuente['fuente_id']}/{a['name']}"
                os.makedirs(os.path.dirname(destino), exist_ok=True)
                with open(destino, "wb") as fh:  # landing conserva el archivo tal como llegó
                    fh.write(datos)
                if "gpg" in fuente:
                    datos = descifrar(datos, secreto(fuente["gpg"]["secreto_llave"]), secreto(fuente["gpg"]["secreto_passphrase"]))
                df = leer(datos, objeto)
                dq = calidad(df, objeto["calidad"])
                fila.update(filas_leidas=len(df), dq=json.dumps(dq, ensure_ascii=False))
                if any(r["fallos"] for r in dq):
                    fila["estado"] = "DQ_ERROR"  # precarga: no se escribe en bronce
                else:
                    fila["filas_escritas"] = a_bronce(spark, df, objeto, fecha_desde_nombre(a["name"], objeto),
                                                      a["name"], fila["ejecucion_id"], sal)
                    fila["estado"] = "OK"
            except Exception as e:
                fila.update(estado="ERROR", error=f"{type(e).__name__}: {e}"[:1000])
            fila["fin"] = ahora()
            filas.append(fila)
            print(fila["estado"], fuente["fuente_id"], a["name"], fila.get("error") or "")
    return filas


def main():
    from databricks.sdk.runtime import dbutils
    from pyspark.sql import SparkSession

    ap = argparse.ArgumentParser()
    ap.add_argument("--fuente")
    ap.add_argument("--todas", action="store_true")
    ap.add_argument("--run-id", default="local")
    ap.add_argument("--reprocesar", action="store_true",
                    help="con --fuente: recarga sus archivos aunque ya estén OK (p. ej. tras corregir su parametría)")
    args = ap.parse_args()
    if args.reprocesar and not args.fuente:
        ap.error("--reprocesar exige --fuente")

    spark = SparkSession.builder.getOrCreate()
    secreto = lambda k: dbutils.secrets.get(SCOPE, k)
    drive = drive_sesion(json.loads(secreto("gdrive-sa")))
    raiz, sal = secreto("gdrive-carpeta-raiz"), secreto("mascara-sal")

    triggers = {r["nombre"]: json.loads(r["json"]) for r in spark.table("fmw.param.trigger").collect()}
    fuentes = [json.loads(r["json"]) for r in spark.table("fmw.param.fuente").where("activo").collect()]
    log = spark.table("fmw.log.ejecucion").select("fuente_id", "archivo", "estado", "inicio").collect()
    procesados = ya_procesados(log, args.fuente if args.reprocesar else None)
    ahora = datetime.now(LIMA)

    filas = []
    for f in fuentes:
        if args.fuente and f["fuente_id"] != args.fuente:
            continue
        oks = [r["inicio"].replace(tzinfo=timezone.utc) for r in log if r["fuente_id"] == f["fuente_id"] and r["estado"] == "OK"]
        t = triggers.get(f["trigger"])
        if t is None:
            print("ERROR trigger inexistente", f["fuente_id"], f["trigger"])
            continue
        if toca(t, ahora, max(oks) if oks else None, forzar=bool(args.fuente or args.todas)):
            filas += procesar_fuente(spark, drive, raiz, f, secreto, procesados, args.run_id, sal)
    if filas:
        registrar(spark, filas)
    malos = [f for f in filas if f["estado"] in ("ERROR", "DQ_ERROR")]
    print(f"Resumen: {len(filas)} registro(s), {len(malos)} con error")
    if malos:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
