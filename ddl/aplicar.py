"""Aplica ddl/*.sql en el SQL warehouse. Uso: python ddl/aplicar.py [perfil_databricks]"""
import sys, time
from pathlib import Path

from databricks.sdk import WorkspaceClient

w = WorkspaceClient(profile=sys.argv[1] if len(sys.argv) > 1 else None)
wh = next(iter(w.warehouses.list())).id

for f in sorted(Path(__file__).parent.glob("*.sql")):
    texto = "\n".join(l for l in f.read_text(encoding="utf-8").splitlines() if not l.strip().startswith("--"))
    for st in filter(None, (s.strip() for s in texto.split(";"))):
        r = w.statement_execution.execute_statement(statement=st, warehouse_id=wh, wait_timeout="50s")
        while r.status.state.value in ("PENDING", "RUNNING"):
            time.sleep(2)
            r = w.statement_execution.get_statement(r.statement_id)
        msg = r.status.error.message if r.status.error else ""
        if r.status.state.value != "SUCCEEDED" and "already exists" not in msg.lower():  # CHECK ya creado: se ignora
            sys.exit(f"FALLA en {f.name}: {st[:80]}...\n{msg}")
        print("OK" if not msg else "YA EXISTE", st.split("(")[0][:70].replace("\n", " "))
