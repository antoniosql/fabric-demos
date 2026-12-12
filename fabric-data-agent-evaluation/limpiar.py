"""Limpia lo que despliega desplegar.py. Sin --si solo enseña lo que borraría.

Uso:
    python limpiar.py                  # plan: items de la demo que se borrarían
    python limpiar.py --si             # borra data agent, notebooks y lakehouse (con sus tablas de evaluación)
    python limpiar.py --workspace      # plan: borrar el workspace entero
    python limpiar.py --workspace --si # borra el workspace entero, con TODO lo que contenga

Borrar el workspace o el lakehouse no se puede deshacer desde este script.
"""
import argparse

from desplegar import NOTEBOOKS_DEMO
from fdademo import log
from fdademo.config import ESTADO, cargar, guardar_estado, leer_estado
from fdademo.fabric import ErrorApi, Fabric, Sesion


def _workspace(f: Fabric, cfg: dict, est: dict) -> dict | None:
    ws_id = est.get("workspace", {}).get("id") or cfg["workspace_id"]
    if ws_id:
        try:
            return f.llamar("GET", f"workspaces/{ws_id}")
        except ErrorApi as e:
            if e.status not in (403, 404):
                raise
            if cfg["workspace_id"]:
                log.aviso(f"El workspace {ws_id} no existe o tu cuenta no tiene acceso (¿otro tenant?); no se busca por nombre.")
                return None
    return next((w for w in f.listar("workspaces") if w["displayName"].lower() == cfg["workspace_nombre"].lower()), None)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--env", help="fichero de entorno (por defecto .env)")
    p.add_argument("--workspace", action="store_true", help="borra el workspace completo")
    p.add_argument("--si", action="store_true", help="ejecuta el borrado (sin esto solo muestra el plan)")
    args = p.parse_args()

    cfg, est = cargar(args.env), leer_estado()
    f = Fabric(Sesion(cfg))
    ws = _workspace(f, cfg, est)
    if not ws:
        log.ok("No encuentro el workspace: no hay nada que limpiar.")
        return

    if args.workspace:
        items = f.listar(f"workspaces/{ws['id']}/items")
        log.paso(f"Workspace {ws['displayName']} ({ws['id']}) con {len(items)} items")
        for i in items:
            log.info(f"{i['type']:<16} {i['displayName']}")
        if not args.si:
            log.aviso("Plan solamente. Repite con --si para borrar el workspace y todo su contenido.")
            return
        f.llamar("DELETE", f"workspaces/{ws['id']}")
        log.cambio(f"workspace borrado: {ws['displayName']}")
        if ESTADO.exists():
            ESTADO.unlink()
        return

    # Solo los items de la demo, en orden: agente, notebooks y lakehouse (el SQL endpoint cae con él).
    objetivos = [(cfg["agente"], "DataAgent")] + [(n, "Notebook") for n in NOTEBOOKS_DEMO] + [(cfg["lakehouse"], "Lakehouse")]
    encontrados = [i for n, t in objetivos if (i := f.buscar_item(ws["id"], n, t))]
    log.paso(f"Items de la demo en {ws['displayName']}")
    if not encontrados:
        log.ok("No queda ningún item de la demo.")
        return
    for i in encontrados:
        log.info(f"{i['type']:<16} {i['displayName']}")
    if not args.si:
        log.aviso("Plan solamente. Repite con --si para borrarlos (el workspace se conserva).")
        return
    for i in encontrados:
        f.llamar("DELETE", f"workspaces/{ws['id']}/items/{i['id']}")
        log.cambio(f"borrado {i['type']}: {i['displayName']}")
    for clave in ("lakehouse", "notebooks", "agente", "datos_cargados"):
        est.pop(clave, None)
    guardar_estado(est)


if __name__ == "__main__":
    main()
