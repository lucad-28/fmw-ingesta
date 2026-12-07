import copy, json, sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "contrato"))
from validate import validar  # noqa: E402

TRIGGER = {"nombre": "tr_diario_0600", "periodicidad": "D", "hora": "06:00", "activo": True}
FUENTE = {
    "version": 1, "fuente_id": "demo_x", "descripcion": "Fuente de prueba", "responsable": "equipo-datos",
    "activo": True, "origen": {"conector": "gdrive", "carpeta": "demo_x"}, "trigger": "tr_diario_0600",
    "objetos": [{
        "patron_archivo": r"^(\d{8})_x\.csv$", "formato": "csv", "lectura": {"sep": ",", "header": True},
        "fecha": {"grupo_regex": 1, "formato": "%Y%m%d", "columna": "fecha_corte"},
        "carga": "incremental", "tabla_bronce": "br_demo_x", "llave": ["id"], "dac": ["doc"],
        "columnas": [{"nombre": "id", "tipo": "int"}, {"nombre": "doc", "tipo": "string"}],
        "calidad": [{"columna": "id", "regla": "not_null"}, {"columna": "doc", "regla": "regex", "patron": r"^\d{8}$"}],
    }],
}


def armar(tmp_path, fuente=None, trigger=None):
    (tmp_path / "triggers").mkdir(exist_ok=True)
    (tmp_path / "fuentes").mkdir(exist_ok=True)
    t = trigger or TRIGGER
    (tmp_path / "triggers" / f"{t['nombre']}.json").write_text(json.dumps(t), encoding="utf-8")
    f = fuente or FUENTE
    (tmp_path / "fuentes" / f"{f['fuente_id']}.json").write_text(json.dumps(f), encoding="utf-8")
    return validar(tmp_path)


def mutar(fn):
    f = copy.deepcopy(FUENTE)
    fn(f)
    return f


def test_valida_ok(tmp_path):
    assert armar(tmp_path) == []


@pytest.mark.parametrize("cambio, esperado", [
    (lambda f: f.update(trigger="tr_no_existe"), "no existe en triggers"),
    (lambda f: f["objetos"][0].update(llave=["zzz"]), "columna inexistente 'zzz'"),
    (lambda f: f["objetos"][0].update(dac=["zzz"]), "columna inexistente 'zzz'"),
    (lambda f: f["objetos"][0].update(descripcion_extra="x"), "Additional properties"),
    (lambda f: f["objetos"][0].update(formato="parquet"), "parquet"),
    (lambda f: f["objetos"][0].pop("fecha"), "'fecha' is a required property"),
    (lambda f: f["objetos"][0]["fecha"].update(grupo_regex=2), "grupo(s)"),
    (lambda f: f["objetos"][0].update(patron_archivo="(["), "regex inválido"),
    (lambda f: f.update(descripcion="PENDIENTE"), "PENDIENTE"),
    (lambda f: f.update(gpg={"secreto_llave": "gpg-a", "secreto_passphrase": "gpg-b"}), "gpg"),
    (lambda f: f.update(gpg={"secreto_llave": "clave-real", "secreto_passphrase": "gpg-pass"}), "does not match"),
    (lambda f: f["objetos"][0]["columnas"].append({"nombre": "fecha_corte", "tipo": "date"}), "la crea el motor"),
])
def test_rechaza(tmp_path, cambio, esperado):
    errores = armar(tmp_path, mutar(cambio))
    assert any(esperado in e for e in errores), errores


def test_trigger_semanal_sin_dia(tmp_path):
    t = {"nombre": "tr_semanal", "periodicidad": "S", "hora": "06:00", "activo": True}
    errores = armar(tmp_path, mutar(lambda f: f.update(trigger="tr_semanal")), t)
    assert any("'dia' is a required property" in e for e in errores), errores


def test_gpg_ok(tmp_path):
    def cifrar(f):
        f["gpg"] = {"secreto_llave": "gpg-demo-priv", "secreto_passphrase": "gpg-demo-pass"}
        f["objetos"][0]["patron_archivo"] = r"^(\d{8})_x\.csv\.gpg$"
    assert armar(tmp_path, mutar(cifrar)) == []
