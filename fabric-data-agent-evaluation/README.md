# Deep Dive · Cómo evaluar un Fabric Data Agent (sin salir de Fabric)

Demos de la sesión de Antonio Soto (enfoque «lo nativo a fondo»): evaluación de un data agent sobre AdventureWorks con `fabric-data-agent-sdk`, sin frameworks externos.

## Qué despliega

| Item | Tipo | Para qué |
|------|------|----------|
| `AdvWorksLH` | Lakehouse (con esquemas) | Las 10 tablas de AdventureWorks, el golden set en `Files/evaluation/` y las tablas de resultados (`eval_*`) |
| `AdvWorksAgent` | Data agent | Publicado con una configuración **mala a propósito** para que la línea base tenga fallos |
| `00_preparar_datos` | Notebook | Carga las tablas y calcula el ground truth con SQL escrito a mano |
| `00_crear_agente` | Notebook | Crea o **reinicia** el agente (ejecútalo antes de cada ensayo) |
| `01_evaluacion_base` | Notebook | Demo 1: `evaluate_data_agent`, resumen y fallos |
| `02_critic_prompt` | Notebook | Demo 2: juez laxo frente a juez estricto |
| `03_diagnostico_y_mejora` | Notebook | Demo 3: `_steps`, instrucciones, few-shots, validación y nueva medición |
| `04_evaluacion_programada` | Notebook | Demo 4: evaluación de production con histórico en `eval_ejecuciones` |

## Requisitos

- Capacidad F2+ de pago (o P1+ con Fabric) y los tenant settings de Copilot y de procesamiento de IA entre geografías activados.
- Rol de administrador o miembro en el workspace.
- Python 3.10+ en el equipo desde el que se despliega.

## Desplegar

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env      # revisa FDA_WORKSPACE_ID / FDA_CAPACIDAD_NOMBRE
python desplegar.py         # login por device code la primera vez
python desplegar.py --con-ensayo   # opcional: ejecuta la demo 1 completa como prueba
python desplegar.py --programar    # opcional: programa 04 a diario
```

`desplegar.py` es idempotente: si el workspace de `FDA_WORKSPACE_ID` existe lo usa, si no lo busca o lo crea por nombre (`FDA_WORKSPACE_NOMBRE`) en la capacidad `FDA_CAPACIDAD_NOMBRE`. El estado queda en `.estado.json`.

## Limpiar

```powershell
python limpiar.py                   # plan: qué items de la demo se borrarían
python limpiar.py --si              # borra agente, notebooks y lakehouse; conserva el workspace
python limpiar.py --workspace       # plan: borrar el workspace entero
python limpiar.py --workspace --si  # borra el workspace y TODO su contenido
```

## Antes de cada ensayo

1. Ejecuta `00_crear_agente` en Fabric (deja el agente en su configuración mala).
2. Ten una ejecución completa de `01_evaluacion_base` guardada como plan B.

## Regenerar los notebooks

Los `.ipynb` salen de `generar_notebooks.py`: `python generar_notebooks.py notebooks` y después `python desplegar.py --solo notebooks`.
