import sys
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
import motor  # noqa: E402

L = ZoneInfo("America/Lima")
OBJ = {"patron_archivo": r"^clientes_(\d{8})\.csv$", "formato": "csv", "lectura": {"sep": ";", "header": True},
       "fecha": {"grupo_regex": 1, "formato": "%Y%m%d", "columna": "fecha_corte"},
       "columnas": [{"nombre": "id", "tipo": "int"}, {"nombre": "doc", "tipo": "string"}]}


def t(p, hora="06:00", dia=None, activo=True):
    return {"nombre": "tr_x", "periodicidad": p, "hora": hora, "dia": dia, "activo": activo}


@pytest.mark.parametrize("trig, ahora, esperado", [
    (t("D"), datetime(2026, 12, 7, 7, 0, tzinfo=L), datetime(2026, 12, 7, 6, 0, tzinfo=L)),
    (t("D"), datetime(2026, 12, 7, 5, 0, tzinfo=L), datetime(2026, 12, 6, 6, 0, tzinfo=L)),
    (t("S", dia=1), datetime(2026, 12, 9, 8, 0, tzinfo=L), datetime(2026, 12, 7, 6, 0, tzinfo=L)),  # mié -> lun
    (t("S", dia=1), datetime(2026, 12, 7, 5, 0, tzinfo=L), datetime(2026, 11, 30, 6, 0, tzinfo=L)),
    (t("M", dia=5), datetime(2026, 12, 3, 8, 0, tzinfo=L), datetime(2026, 11, 5, 6, 0, tzinfo=L)),
    (t("M", dia=5), datetime(2026, 1, 3, 8, 0, tzinfo=L), datetime(2025, 12, 5, 6, 0, tzinfo=L)),
])
def test_ultimo_slot(trig, ahora, esperado):
    assert motor.ultimo_slot(trig, ahora) == esperado


def test_toca():
    ahora = datetime(2026, 12, 7, 7, 0, tzinfo=L)
    assert motor.toca(t("D"), ahora, None)
    assert motor.toca(t("D"), ahora, datetime(2026, 12, 6, 6, 30, tzinfo=L))
    assert not motor.toca(t("D"), ahora, datetime(2026, 12, 7, 6, 30, tzinfo=L))
    assert not motor.toca(t("D", activo=False), ahora, None)
    assert not motor.toca(t("MAN"), ahora, None)
    assert motor.toca(t("MAN"), ahora, None, forzar=True)
    assert motor.toca(t("EV"), ahora, datetime(2026, 12, 7, 6, 59, tzinfo=L))


def test_fecha_desde_nombre():
    assert motor.fecha_desde_nombre("clientes_20261130.csv", OBJ) == date(2026, 11, 30)


def test_leer_y_calidad():
    df = motor.leer("ID;Doc\n1; 12345678\n2;\n2;abc\n".encode(), OBJ)
    assert list(df.columns) == ["id", "doc"] and df.loc[0, "doc"] == "12345678"
    dq = motor.calidad(df, [{"columna": "doc", "regla": "not_null"}, {"columna": "id", "regla": "unique"},
                            {"columna": "doc", "regla": "regex", "patron": r"^\d{8}$"}])
    assert [r["fallos"] for r in dq] == [1, 2, 1]


def test_leer_rechaza_columnas_distintas():
    with pytest.raises(ValueError, match="sobran"):
        motor.leer(b"id;doc;extra\n1;2;3\n", OBJ)


def test_leer_xlsx(tmp_path):
    p = tmp_path / "x.xlsx"
    pd.DataFrame({"id": [1], "doc": ["12345678"]}).to_excel(p, sheet_name="datos", index=False)
    obj = {**OBJ, "formato": "xlsx", "lectura": {"hoja": "datos"}}
    assert motor.leer(p.read_bytes(), obj).loc[0, "doc"] == "12345678"


def test_descifrar():
    import pgpy
    from pgpy.constants import CompressionAlgorithm, HashAlgorithm, KeyFlags, PubKeyAlgorithm, SymmetricKeyAlgorithm

    k = pgpy.PGPKey.new(PubKeyAlgorithm.RSAEncryptOrSign, 2048)
    k.add_uid(pgpy.PGPUID.new("test"), usage={KeyFlags.EncryptCommunications}, hashes=[HashAlgorithm.SHA256],
              ciphers=[SymmetricKeyAlgorithm.AES256], compression=[CompressionAlgorithm.Uncompressed])
    k.protect("pw", SymmetricKeyAlgorithm.AES256, HashAlgorithm.SHA256)
    cifrado = bytes(k.pubkey.encrypt(pgpy.PGPMessage.new(b"id;doc\n1;2\n", file=True)))
    assert motor.descifrar(cifrado, str(k), "pw") == b"id;doc\n1;2\n"


def test_ya_procesados_y_reproceso():
    log = [{"fuente_id": "a", "archivo": "a.csv", "estado": "OK"},
           {"fuente_id": "b", "archivo": "b.csv", "estado": "DQ_ERROR"},
           {"fuente_id": "c", "archivo": "c.csv", "estado": "ERROR"}]
    assert motor.ya_procesados(log) == {("a", "a.csv"), ("b", "b.csv")}
    assert motor.ya_procesados(log, reprocesar="a") == {("b", "b.csv")}
