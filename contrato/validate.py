"""Valida la parametría (triggers/*.json y fuentes/*.json) contra el contrato v1.

Uso: python validate.py <carpeta_raiz_parametria>
Sale con código 1 y lista los errores si algo no cumple. Lo mantiene el motor: el agente no puede cambiarlo.
"""
import json, re, sys
from pathlib import Path

from jsonschema import Draft202012Validator

AQUI = Path(__file__).parent
ESQ = {n: Draft202012Validator(json.loads((AQUI / f"{n}.v1.schema.json").read_text(encoding="utf-8"))) for n in ("trigger", "fuente")}


def _cargar(p: Path, errores: list):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:  # JSON mal formado
        errores.append(f"{p.name}: JSON inválido ({e})")


def _esquema(tipo, doc, nombre, errores):
    for e in sorted(ESQ[tipo].iter_errors(doc), key=lambda e: list(e.path)):
        errores.append(f"{nombre}: {'/'.join(map(str, e.path)) or '(raíz)'}: {e.message}")


def _regex(patron, donde, errores):
    try:
        return re.compile(patron)
    except re.error as e:
        errores.append(f"{donde}: regex inválido '{patron}' ({e})")


def validar(raiz: Path) -> list:
    errores, triggers, tablas = [], set(), {}
    for p in sorted((raiz / "triggers").glob("*.json")):
        doc = _cargar(p, errores)
        if doc is None:
            continue
        _esquema("trigger", doc, p.name, errores)
        if doc.get("nombre") != p.stem:
            errores.append(f"{p.name}: 'nombre' debe ser igual al nombre del archivo ({p.stem})")
        triggers.add(doc.get("nombre"))

    for p in sorted((raiz / "fuentes").glob("*.json")):
        doc = _cargar(p, errores)
        if doc is None:
            continue
        n = p.name
        if "PENDIENTE" in json.dumps(doc, ensure_ascii=False):
            errores.append(f"{n}: contiene valores PENDIENTE; un humano debe completarlos antes de aprobar")
        _esquema("fuente", doc, n, errores)
        if doc.get("fuente_id") != p.stem:
            errores.append(f"{n}: 'fuente_id' debe ser igual al nombre del archivo ({p.stem})")
        if doc.get("trigger") not in triggers:
            errores.append(f"{n}: el trigger '{doc.get('trigger')}' no existe en triggers/")
        for i, o in enumerate(doc.get("objetos") or []):
            d = f"{n}: objetos[{i}]"
            cols = [c.get("nombre") for c in o.get("columnas") or []]
            if len(cols) != len(set(cols)):
                errores.append(f"{d}: columnas repetidas")
            for campo in ("llave", "dac"):
                for c in o.get(campo) or []:
                    if c not in cols:
                        errores.append(f"{d}: '{campo}' referencia la columna inexistente '{c}'")
            for r in o.get("calidad") or []:
                if r.get("columna") not in cols:
                    errores.append(f"{d}: 'calidad' referencia la columna inexistente '{r.get('columna')}'")
                if r.get("regla") == "regex" and r.get("patron"):
                    _regex(r["patron"], d, errores)
            rx = _regex(o.get("patron_archivo", ""), d, errores)
            f = o.get("fecha")
            if rx and f and f.get("grupo_regex", 0) > rx.groups:
                errores.append(f"{d}: fecha.grupo_regex={f['grupo_regex']} pero patron_archivo tiene {rx.groups} grupo(s)")
            if f and f.get("columna") in cols:
                errores.append(f"{d}: fecha.columna '{f['columna']}' ya existe en columnas (la crea el motor)")
            cifrado = "gpg" in doc
            if cifrado != o.get("patron_archivo", "").rstrip("$").endswith(r"\.gpg"):
                errores.append(f"{d}: si hay 'gpg' el patron_archivo debe terminar en \\.gpg (y solo en ese caso)")
            t = o.get("tabla_bronce")
            if t in tablas:
                errores.append(f"{d}: tabla_bronce '{t}' ya la usa {tablas[t]}")
            tablas[t] = n
    return errores


if __name__ == "__main__":
    raiz = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
    errs = validar(raiz)
    for e in errs:
        print("ERROR", e)
    nt, nf = len(list((raiz / "triggers").glob("*.json"))), len(list((raiz / "fuentes").glob("*.json")))
    print(f"{'FALLA' if errs else 'OK'}: {nt} trigger(s), {nf} fuente(s), {len(errs)} error(es)")
    sys.exit(1 if errs else 0)
