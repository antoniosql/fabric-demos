"""Despliega (o comprueba) todo lo que necesita la demo del Deep Dive "Cómo evaluar un Fabric Data Agent". Idempotente.

Uso:
    python desplegar.py                        # todos los pasos
    python desplegar.py --solo notebooks       # solo un paso (puede repetirse)
    python desplegar.py --desde datos          # desde un paso en adelante
    python desplegar.py --forzar-datos         # vuelve a cargar tablas y golden set aunque existan
    python desplegar.py --con-ensayo           # además ejecuta 01_evaluacion_base como prueba de humo
    python desplegar.py --programar            # además programa 04_evaluacion_programada a diario

Pasos: comprobar, workspace, lakehouse, notebooks, datos, agente
"""
import argparse
from datetime import datetime, timedelta, timezone

from fdademo import log
from fdademo.config import NOTEBOOKS, cargar, guardar_estado, leer_estado
from fdademo.fabric import ErrorApi, Fabric, Sesion, definicion_notebook

PASOS = ["comprobar", "workspace", "lakehouse", "notebooks", "datos", "agente"]

# Notebooks que se suben al workspace, en orden. Los dos primeros los ejecuta el despliegue.
NOTEBOOKS_DEMO = [
    "00_preparar_datos",
    "00_crear_agente",
    "01_evaluacion_base",
    "02_critic_prompt",
    "03_diagnostico_y_mejora",
    "04_evaluacion_programada",
]


class Contexto:
    def __init__(self, cfg: dict, args):
        self.cfg, self.args = cfg, args
        self.est = leer_estado()
        self.sesion = Sesion(cfg)
        self.f = Fabric(self.sesion)

    @property
    def ws(self) -> str:
        return self.est["workspace"]["id"]


def _capacidad_por_nombre(c: Contexto, nombre: str) -> dict:
    capacidades = c.f.listar("capacities")
    cap = next((x for x in capacidades if x.get("displayName", "").lower() == nombre.lower()), None)
    if not cap:
        visibles = ", ".join(sorted(f"{x.get('displayName')} ({x.get('sku')})" for x in capacidades)) or "ninguna"
        raise SystemExit(f"No veo la capacidad '{nombre}'. Capacidades visibles: {visibles}")
    return cap


def paso_comprobar(c: Contexto) -> None:
    c.sesion.token()
    log.ok(f"ejecutor: {c.sesion.usuario()}")
    capacidades = c.f.listar("capacities")
    if capacidades:
        for cap in capacidades:
            log.info(f"capacidad visible: {cap.get('displayName')} · {cap.get('sku')} · {cap.get('region')} · {cap.get('state')}")
    else:
        log.aviso("No ves ninguna capacidad: necesitas al menos permiso de asignación sobre una F2+ (o P1+).")
    # Tenant settings: solo se pueden leer siendo administrador de Fabric. Es informativo.
    try:
        ajustes = c.f.listar("admin/tenantsettings")
    except ErrorApi as e:
        log.info(f"tenant settings no consultables con tu usuario ({e.status}); se asume que están activos.")
        return
    claves = ("copilot", "cross-geo", "geographic", "data agent", "ai ", "azure openai")
    for a in ajustes:
        titulo = a.get("title", "")
        if any(k in titulo.lower() for k in claves):
            marca = log.ok if a.get("enabled") else log.aviso
            marca(f"tenant setting '{titulo}': {'activado' if a.get('enabled') else 'DESACTIVADO'}")


def paso_workspace(c: Contexto) -> None:
    ws = None
    if c.cfg["workspace_id"]:
        try:
            ws = c.f.llamar("GET", f"workspaces/{c.cfg['workspace_id']}")
            log.ok(f"workspace existente: {ws['displayName']} ({ws['id']})")
        except ErrorApi as e:
            if e.status not in (403, 404):
                raise
            raise SystemExit(f"El workspace {c.cfg['workspace_id']} (FDA_WORKSPACE_ID) no existe o tu cuenta no tiene "
                             f"acceso (¿otro tenant?). Inicia sesión con la cuenta correcta o vacía FDA_WORKSPACE_ID "
                             f"para buscarlo o crearlo por nombre.")
    if not ws:
        nombre = c.cfg["workspace_nombre"]
        ws = next((w for w in c.f.listar("workspaces") if w["displayName"].lower() == nombre.lower()), None)
        if ws:
            log.ok(f"workspace existente por nombre: {nombre} ({ws['id']})")
        else:
            cuerpo = {"displayName": nombre,
                      "description": "Demo del Deep Dive 'Cómo evaluar un Fabric Data Agent'."}
            if c.cfg["capacidad_nombre"]:
                cuerpo["capacityId"] = _capacidad_por_nombre(c, c.cfg["capacidad_nombre"])["id"]
            ws = c.f.llamar("POST", "workspaces", json_=cuerpo)
            log.cambio(f"workspace creado: {nombre} ({ws['id']})")
        ws = c.f.llamar("GET", f"workspaces/{ws['id']}")

    if not ws.get("capacityId"):
        if not c.cfg["capacidad_nombre"]:
            raise SystemExit("El workspace no tiene capacidad. Pon FDA_CAPACIDAD_NOMBRE en .env (F2 o superior).")
        cap = _capacidad_por_nombre(c, c.cfg["capacidad_nombre"])
        c.f.llamar("POST", f"workspaces/{ws['id']}/assignToCapacity", json_={"capacityId": cap["id"]})
        ws = c.f.llamar("GET", f"workspaces/{ws['id']}")
        log.cambio(f"capacidad asignada: {cap['displayName']}")

    cap = next((x for x in c.f.listar("capacities") if x["id"] == ws.get("capacityId")), None)
    if cap:
        sku = str(cap.get("sku", ""))
        log.ok(f"capacidad del workspace: {cap.get('displayName')} · {sku} · {cap.get('region')} · {cap.get('state')}")
        if cap.get("state") != "Active":
            raise SystemExit("La capacidad está pausada. Reanúdala en Azure antes de seguir.")
        if sku.upper().startswith("FT") or sku.lower().startswith("trial"):
            log.aviso("Capacidad de prueba (trial): los data agents necesitan una F2+ de pago o P1+.")
    else:
        log.aviso("No puedo leer la capacidad del workspace (sin permiso sobre ella); sigo.")
    c.est["workspace"] = {"id": ws["id"], "nombre": ws["displayName"], "capacityId": ws.get("capacityId"),
                          "creado_por_script": c.est.get("workspace", {}).get("creado_por_script", False)
                          or ws["id"] != c.cfg["workspace_id"]}


def paso_lakehouse(c: Contexto) -> None:
    nombre = c.cfg["lakehouse"]
    lh = c.f.buscar_item(c.ws, nombre, "Lakehouse")
    if lh:
        log.ok(f"lakehouse existente: {nombre}")
    else:
        lh = c.f.llamar("POST", f"workspaces/{c.ws}/lakehouses",
                        json_={"displayName": nombre, "creationPayload": {"enableSchemas": True}})
        lh = lh if lh.get("id") else c.f.buscar_item(c.ws, nombre, "Lakehouse")
        log.cambio(f"lakehouse creado (con esquemas): {nombre}")
    c.est["lakehouse"] = {"id": lh["id"], "displayName": nombre}


def paso_notebooks(c: Contexto) -> None:
    c.est.setdefault("notebooks", {})
    for nombre in NOTEBOOKS_DEMO:
        ruta = NOTEBOOKS / f"{nombre}.ipynb"
        definicion = definicion_notebook(ruta, c.ws, c.est["lakehouse"])
        nb = c.f.buscar_item(c.ws, nombre, "Notebook")
        if nb:
            c.f.llamar("POST", f"workspaces/{c.ws}/notebooks/{nb['id']}/updateDefinition",
                       json_={"definition": definicion})
            log.ok(f"notebook actualizado: {nombre}")
        else:
            nb = c.f.llamar("POST", f"workspaces/{c.ws}/notebooks",
                            json_={"displayName": nombre, "definition": definicion})
            nb = nb if nb.get("id") else c.f.buscar_item(c.ws, nombre, "Notebook")
            log.cambio(f"notebook creado: {nombre}")
        c.est["notebooks"][nombre] = nb["id"]


def paso_datos(c: Contexto) -> None:
    if c.est.get("datos_cargados") and not c.args.forzar_datos:
        log.ok("tablas de AdventureWorks y golden set ya cargados (usa --forzar-datos para repetir)")
        return
    c.f.ejecutar_notebook(c.ws, c.est["notebooks"]["00_preparar_datos"], "00_preparar_datos")
    c.est["datos_cargados"] = datetime.now(timezone.utc).isoformat()


def paso_agente(c: Contexto) -> None:
    c.f.ejecutar_notebook(c.ws, c.est["notebooks"]["00_crear_agente"], "00_crear_agente",
                         parametros={"agent_name": c.cfg["agente"], "lakehouse_name": c.cfg["lakehouse"]})
    ag = c.f.buscar_item(c.ws, c.cfg["agente"], "DataAgent")
    if ag:
        c.est["agente"] = {"id": ag["id"], "nombre": ag["displayName"]}
        log.ok(f"data agent publicado: {ag['displayName']} ({ag['id']})")
    else:
        log.aviso("El notebook terminó pero no encuentro el item DataAgent por la API; revísalo en el workspace.")


def paso_ensayo(c: Contexto) -> None:
    c.f.ejecutar_notebook(c.ws, c.est["notebooks"]["01_evaluacion_base"], "01_evaluacion_base", timeout_min=60,
                         parametros={"agent_name": c.cfg["agente"]})
    log.info("Resultados en las tablas eval_advworks y eval_advworks_steps del lakehouse.")


def paso_programar(c: Contexto) -> None:
    nb_id = c.est["notebooks"]["04_evaluacion_programada"]
    ruta = f"workspaces/{c.ws}/items/{nb_id}/jobs/RunNotebook/schedules"
    existentes = c.f.listar(ruta)
    if existentes:
        log.ok(f"04_evaluacion_programada ya tiene {len(existentes)} programación(es)")
        return
    inicio = datetime.now(timezone.utc).replace(microsecond=0)
    cuerpo = {"enabled": True, "configuration": {
        "type": "Daily", "times": [c.cfg["hora_programada"]],
        "startDateTime": inicio.strftime("%Y-%m-%dT%H:%M:%S"),
        "endDateTime": (inicio + timedelta(days=90)).strftime("%Y-%m-%dT%H:%M:%S"),
        "localTimeZoneId": c.cfg["zona_horaria"]}}
    c.f.llamar("POST", ruta, json_=cuerpo)
    log.cambio(f"04_evaluacion_programada programado a diario a las {c.cfg['hora_programada']} durante 90 días")


FUNCIONES = {n: globals()[f"paso_{n}"] for n in PASOS + ["ensayo", "programar"]}


def resumen(c: Contexto) -> None:
    log.paso("Resumen")
    ws = c.est.get("workspace", {})
    if ws:
        log.info(f"Workspace: https://app.fabric.microsoft.com/groups/{ws['id']}")
    log.info("Demo: abre 01_evaluacion_base en Fabric y ejecútalo celda a celda.")
    log.info("Después de la sesión: python limpiar.py (items) o python limpiar.py --workspace (todo).")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--env", help="fichero de entorno (por defecto .env)")
    p.add_argument("--solo", action="append", choices=PASOS)
    p.add_argument("--desde", choices=PASOS)
    p.add_argument("--forzar-datos", action="store_true")
    p.add_argument("--con-ensayo", action="store_true", help="ejecuta 01_evaluacion_base al final")
    p.add_argument("--programar", action="store_true", help="programa 04_evaluacion_programada a diario")
    args = p.parse_args()

    c = Contexto(cargar(args.env), args)
    pasos = args.solo or (PASOS[PASOS.index(args.desde):] if args.desde else list(PASOS))
    for imprescindible in ("lakehouse", "workspace", "comprobar"):
        if imprescindible not in pasos and (imprescindible != "lakehouse" or "notebooks" in pasos):
            pasos.insert(0, imprescindible)
    pasos = [p_ for p_ in PASOS if p_ in pasos]
    if args.con_ensayo:
        pasos.append("ensayo")
    if args.programar:
        pasos.append("programar")
    try:
        for nombre in pasos:
            log.paso(nombre.capitalize())
            FUNCIONES[nombre](c)
            guardar_estado(c.est)
    finally:
        guardar_estado(c.est)
    resumen(c)


if __name__ == "__main__":
    main()
