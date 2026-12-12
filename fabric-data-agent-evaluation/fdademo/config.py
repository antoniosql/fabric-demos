"""Configuración desde .env (o variables de entorno) y estado del despliegue en .estado.json."""
import json
import os
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
CACHE = RAIZ / ".cache"
ESTADO = RAIZ / ".estado.json"
NOTEBOOKS = RAIZ / "notebooks"

AZURE_CLI_CLIENT_ID = "04b07795-8ddb-461a-bbee-02f9e1bf7b46"


def _leer_env(ruta: Path) -> None:
    if not ruta.exists():
        return
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        clave, valor = linea.split("=", 1)
        os.environ.setdefault(clave.strip(), valor.strip())


def cargar(env: str | None = None) -> dict:
    _leer_env(Path(env) if env else RAIZ / ".env")
    g = os.environ.get
    return {
        "auth": (g("FDA_AUTH") or "msal").lower(),
        "tenant": g("FDA_TENANT") or "organizations",
        "client_id": g("FDA_CLIENT_ID") or AZURE_CLI_CLIENT_ID,
        "workspace_id": g("FDA_WORKSPACE_ID") or "",
        "workspace_nombre": g("FDA_WORKSPACE_NOMBRE") or "Deep Dive - Evaluar Data Agents",
        "capacidad_nombre": g("FDA_CAPACIDAD_NOMBRE") or "",
        "lakehouse": g("FDA_LAKEHOUSE") or "AdvWorksLH",
        "agente": g("FDA_AGENTE") or "AdvWorksAgent",
        "zona_horaria": g("FDA_ZONA_HORARIA") or "Romance Standard Time",
        "hora_programada": g("FDA_HORA_PROGRAMADA") or "06:00",
    }


def leer_estado() -> dict:
    return json.loads(ESTADO.read_text(encoding="utf-8")) if ESTADO.exists() else {}


def guardar_estado(est: dict) -> None:
    ESTADO.write_text(json.dumps(est, indent=2, ensure_ascii=False), encoding="utf-8")
