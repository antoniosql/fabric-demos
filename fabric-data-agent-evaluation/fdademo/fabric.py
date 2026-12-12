"""Login (MSAL, device code, caché en .cache/) y cliente REST mínimo de Fabric con LRO, jobs y reintentos."""
import base64
import json
import shutil
import subprocess
import time
from pathlib import Path

import msal
import requests

from . import log
from .config import CACHE

SCOPE = "https://api.fabric.microsoft.com/.default"
BASE = "https://api.fabric.microsoft.com/v1"


def _token_azure_cli() -> str | None:
    """Token de Fabric de la sesión de Azure CLI (az login), si la hay."""
    az = shutil.which("az") or shutil.which("az.cmd")
    if not az:
        return None
    try:
        r = subprocess.run([az, "account", "get-access-token", "--resource", "https://api.fabric.microsoft.com",
                            "--query", "accessToken", "-o", "tsv"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else None


class Sesion:
    """FDA_AUTH=azcli usa la sesión de 'az login'; msal (por defecto) usa device code con caché en .cache/."""

    def __init__(self, cfg: dict):
        self.modo = cfg.get("auth", "msal")
        self._az = None
        self.ruta = CACHE / "msal.json"
        self.cache = msal.SerializableTokenCache()
        if self.ruta.exists():
            self.cache.deserialize(self.ruta.read_text(encoding="utf-8"))
        self.app = msal.PublicClientApplication(
            cfg["client_id"], authority=f"https://login.microsoftonline.com/{cfg['tenant']}", token_cache=self.cache
        )

    def token(self) -> str:
        if self.modo == "azcli":
            if self._az is None or self._az[1] < time.time():
                tok = _token_azure_cli()
                if not tok:
                    raise SystemExit("FDA_AUTH=azcli pero 'az account get-access-token' no devuelve token. Haz 'az login'.")
                self._az = (tok, time.time() + 1800)
            return self._az[0]
        cuentas = self.app.get_accounts()
        res = self.app.acquire_token_silent([SCOPE], account=cuentas[0]) if cuentas else None
        if not res:
            flujo = self.app.initiate_device_flow(scopes=[SCOPE])
            if "user_code" not in flujo:
                raise SystemExit(f"No se pudo iniciar el login: {flujo}")
            print(f"\n  {flujo['message']}\n", flush=True)
            res = self.app.acquire_token_by_device_flow(flujo)
        if self.cache.has_state_changed:
            CACHE.mkdir(parents=True, exist_ok=True)
            self.ruta.write_text(self.cache.serialize(), encoding="utf-8")
        if "access_token" not in res:
            raise SystemExit(f"Error de autenticación: {res.get('error_description', res)}")
        return res["access_token"]

    def usuario(self) -> str:
        if self.modo == "azcli":
            az = shutil.which("az") or shutil.which("az.cmd")
            r = subprocess.run([az, "account", "show", "--query", "user.name", "-o", "tsv"], capture_output=True, text=True)
            return r.stdout.strip() or "?"
        cuentas = self.app.get_accounts()
        return cuentas[0]["username"] if cuentas else "?"


class ErrorApi(Exception):
    def __init__(self, status: int, cuerpo, metodo: str, url: str):
        self.status = status
        self.cuerpo = cuerpo if isinstance(cuerpo, dict) else {"texto": str(cuerpo)[:800]}
        self.codigo = str(self.cuerpo.get("errorCode") or "")
        self.mensaje = str(self.cuerpo.get("message") or self.cuerpo.get("texto", ""))
        super().__init__(f"{metodo} {url} -> {status} {self.codigo}: {self.mensaje}")


def _cuerpo(r: requests.Response):
    if not r.content:
        return {}
    try:
        return r.json()
    except ValueError:
        return {"texto": r.text}


class Fabric:
    def __init__(self, sesion: Sesion):
        self.sesion = sesion
        self.http = requests.Session()

    def _cab(self) -> dict:
        return {"Authorization": f"Bearer {self.sesion.token()}"}

    def _url(self, ruta: str) -> str:
        return ruta if ruta.startswith("http") else f"{BASE}/{ruta.lstrip('/')}"

    def llamar(self, metodo: str, ruta: str, json_=None, params=None, esperar_lro: bool = True,
               devolver_respuesta: bool = False):
        url = self._url(ruta)
        for intento in range(7):
            r = self.http.request(metodo, url, json=json_, params=params, headers=self._cab(), timeout=180)
            if r.status_code == 429 or (r.status_code in (500, 502, 503, 504) and intento < 6):
                time.sleep(min(int(r.headers.get("Retry-After", 10 * (intento + 1))), 90))
                continue
            break
        if r.status_code >= 400:
            raise ErrorApi(r.status_code, _cuerpo(r), metodo, url)
        if devolver_respuesta:
            return r
        if r.status_code == 202 and esperar_lro and r.headers.get("Location"):
            return self._esperar_lro(r)
        return _cuerpo(r)

    def _esperar_lro(self, r: requests.Response):
        ubicacion = r.headers["Location"]
        espera = int(r.headers.get("Retry-After", 5))
        while True:
            time.sleep(min(max(espera, 2), 30))
            s = self.http.get(ubicacion, headers=self._cab(), timeout=120)
            if s.status_code == 429:
                espera = int(s.headers.get("Retry-After", 15))
                continue
            if s.status_code >= 400:
                raise ErrorApi(s.status_code, _cuerpo(s), "GET", ubicacion)
            cuerpo = _cuerpo(s)
            estado = cuerpo.get("status") if isinstance(cuerpo, dict) else None
            if estado in ("NotStarted", "Running", "Undefined") or (s.status_code == 202 and estado is None):
                continue
            if estado in ("Failed", "Cancelled"):
                raise ErrorApi(400, cuerpo.get("error") or cuerpo, "LRO", ubicacion)
            if estado == "Succeeded":
                res = self.http.get(ubicacion.rstrip("/") + "/result", headers=self._cab(), timeout=120)
                return _cuerpo(res) if res.status_code == 200 else cuerpo
            return cuerpo

    def listar(self, ruta: str, params=None) -> list:
        datos = self.llamar("GET", ruta, params=params)
        elementos = list(datos.get("value", []))
        siguiente = datos.get("continuationUri")
        while siguiente:
            datos = self.llamar("GET", siguiente)
            elementos += datos.get("value", [])
            siguiente = datos.get("continuationUri")
        return elementos

    # --- Items --------------------------------------------------------------------------------

    def buscar_item(self, ws: str, nombre: str, tipo: str) -> dict | None:
        return next((i for i in self.listar(f"workspaces/{ws}/items", params={"type": tipo})
                     if i["displayName"].lower() == nombre.lower()), None)

    def ejecutar_notebook(self, ws: str, nb_id: str, nombre: str, timeout_min: int = 45,
                          parametros: dict | None = None) -> None:
        """Lanza un notebook (RunNotebook) con parámetros opcionales y espera a que termine."""
        # En ejecuciones por job, %pip está deshabilitado salvo que se pase _inlineInstallationEnabled=True.
        params = {"_inlineInstallationEnabled": {"value": True, "type": "bool"}}
        params.update({k: {"value": str(v), "type": "string"} for k, v in (parametros or {}).items()})
        cuerpo = {"executionData": {"parameters": params}}
        r = self.llamar("POST", f"workspaces/{ws}/items/{nb_id}/jobs/instances",
                        params={"jobType": "RunNotebook"}, json_=cuerpo, devolver_respuesta=True)
        ubicacion = r.headers.get("Location")
        if not ubicacion:
            raise SystemExit(f"{nombre}: Fabric no devolvió la ubicación del job.")
        log.info(f"{nombre}: en ejecución (puede tardar varios minutos la primera vez, arranca la sesión Spark)...")
        inicio = time.time()
        while True:
            time.sleep(20)
            job = self.llamar("GET", ubicacion)
            estado = job.get("status")
            if estado in ("Completed",):
                log.cambio(f"{nombre}: completado en {int(time.time() - inicio)} s")
                return
            if estado in ("Failed", "Cancelled", "Deduped"):
                motivo = json.dumps(job.get("failureReason") or job, ensure_ascii=False)[:1500]
                raise SystemExit(f"{nombre}: el job terminó en {estado}. Motivo: {motivo}\n"
                                 f"Abre el notebook en Fabric (Monitor > Ejecuciones) para ver la celda que falla.")
            if time.time() - inicio > timeout_min * 60:
                raise SystemExit(f"{nombre}: sigue en {estado} tras {timeout_min} min. Revísalo en el Monitor de Fabric.")


def definicion_notebook(ruta: Path, ws: str, lakehouse: dict) -> dict:
    """Lee un .ipynb, le fija el lakehouse por defecto y lo devuelve como definición de item."""
    nb = json.loads(ruta.read_text(encoding="utf-8"))
    meta = nb.setdefault("metadata", {})
    meta["kernel_info"] = {"name": "synapse_pyspark"}
    meta.setdefault("language_info", {"name": "python"})
    meta["dependencies"] = {
        "lakehouse": {
            "default_lakehouse": lakehouse["id"],
            "default_lakehouse_name": lakehouse["displayName"],
            "default_lakehouse_workspace_id": ws,
            "known_lakehouses": [{"id": lakehouse["id"]}],
        }
    }
    carga = base64.b64encode(json.dumps(nb, ensure_ascii=False).encode("utf-8")).decode("ascii")
    return {"format": "ipynb", "parts": [
        {"path": "notebook-content.ipynb", "payload": carga, "payloadType": "InlineBase64"}]}
