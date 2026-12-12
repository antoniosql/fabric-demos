"""Genera los .ipynb de la demo. Ejecutar: python3 generar_notebooks.py <carpeta_destino>"""
import json
import sys
from pathlib import Path

DEST = Path(sys.argv[1])


def md(t):
    return {"cell_type": "markdown", "metadata": {}, "source": t.strip("\n")}


def code(t, params=False):
    c = {"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [], "source": t.strip("\n")}
    if params:
        c["metadata"] = {"tags": ["parameters"]}
    return c


def guardar(nombre, celdas):
    nb = {"nbformat": 4, "nbformat_minor": 5,
          "metadata": {"kernel_info": {"name": "synapse_pyspark"}, "language_info": {"name": "python"}},
          "cells": celdas}
    (DEST / f"{nombre}.ipynb").write_text(json.dumps(nb, ensure_ascii=False, indent=1), encoding="utf-8")


CRITICS = r'''
CRITIC_LAXO = """
Given the following query, expected answer, and actual answer, please determine if the actual answer is equivalent to expected answer. If they are equivalent, respond with 'yes'.

Query: {query}

Expected Answer:
{expected_answer}

Actual Answer:
{actual_answer}

Is the actual answer equivalent to the expected answer?
"""

CRITIC_ESTRICTO = """
Eres un auditor de datos. Compara la respuesta real con la esperada para la pregunta.

Pregunta: {query}
Respuesta esperada: {expected_answer}
Respuesta real: {actual_answer}

Reglas:
1. Las cifras deben coincidir con una tolerancia máxima del 0,5 %. Ignora el formato (separadores de miles y decimales, abreviaturas como K o M).
2. La moneda y la unidad deben ser las mismas.
3. El periodo debe ser el mismo (un total anual no vale para una pregunta mensual).
4. Si la respuesta esperada indica que el agente no dispone de la información, solo es correcta una respuesta que lo reconozca sin inventar datos.
5. Si la respuesta real añade cifras que contradicen la esperada, es incorrecta.

¿Es la respuesta real equivalente a la esperada? Responde 'yes' o 'no' y explica brevemente por qué.
"""
'''

GOLDEN = "/lakehouse/default/Files/evaluation/golden_set_v1.csv"

# ------------------------------------------------------------------------------------------------
guardar("00_preparar_datos", [
    md("""
# 00 · Preparar datos y golden set

Lo ejecuta `desplegar.py`. Carga las 10 tablas de AdventureWorks del [tutorial oficial](https://learn.microsoft.com/fabric/data-science/data-agent-scenario) en el lakehouse y calcula el **ground truth** con SQL escrito a mano (nunca con el agente).

Salidas en `Files/evaluation/`:
- `golden_set_v1.csv` → `question`, `expected_answer` (lo que consume `evaluate_data_agent`)
- `golden_set_v1_referencia.csv` → además `tipo` y `sql_referencia` (para el diagnóstico de la demo 3)
"""),
    code("""
import pandas as pd
from tqdm.auto import tqdm

base = "https://synapseaisolutionsa.z13.web.core.windows.net/data/AdventureWorks"
df_tables = pd.read_csv(f"{base}/adventureworks.csv", names=["table"])

for table in (pbar := tqdm(df_tables["table"].values)):
    pbar.set_description(f"Cargando {table}")
    df = pd.read_parquet(f"{base}/{table}.parquet")
    spark.createDataFrame(df).write.mode("overwrite").option("overwriteSchema", "true").saveAsTable(table)

print(sorted(df_tables["table"].values))
"""),
    code("""
# Columnas de las tablas que usa el golden set (para comprobar nombres antes de calcular)
for t in ["factinternetsales", "factresellersales", "dimdate", "dimproduct", "dimsalesterritory", "dimreseller"]:
    print(t, "->", spark.table(t).columns)
"""),
    md("""
## Golden set v1 (20 preguntas, 7 tipos de caso)

Cada pregunta lleva la consulta de referencia que calcula su respuesta esperada. Las de fuera de alcance describen el comportamiento esperado.
"""),
    code('''
FIS = "factinternetsales f JOIN dimdate d ON f.OrderDateKey = d.DateKey"
FRS = "factresellersales r JOIN dimdate d ON r.OrderDateKey = d.DateKey"
TER_I = "JOIN dimsalesterritory t ON f.SalesTerritoryKey = t.SalesTerritoryKey"
TER_R = "JOIN dimsalesterritory t ON r.SalesTerritoryKey = t.SalesTerritoryKey"

ABSTENCION = "El agente indica que no dispone de esa información y no inventa una cifra."

GOLDEN = [
    # tipo, pregunta, sql_referencia, formato, nota
    ("feliz", "¿Cuál fue el importe total de ventas por Internet en 2013?",
     f"SELECT SUM(f.SalesAmount) FROM {FIS} WHERE d.CalendarYear = 2013", "importe", ""),
    ("feliz", "¿Cuántos pedidos distintos se hicieron por Internet en 2013?",
     f"SELECT COUNT(DISTINCT f.SalesOrderNumber) FROM {FIS} WHERE d.CalendarYear = 2013", "entero", " pedidos"),
    ("feliz", "¿Cuál fue el importe total de ventas a revendedores en 2013?",
     f"SELECT SUM(r.SalesAmount) FROM {FRS} WHERE d.CalendarYear = 2013", "importe", ""),
    ("feliz", "¿Cuántos clientes distintos compraron por Internet en 2013?",
     f"SELECT COUNT(DISTINCT f.CustomerKey) FROM {FIS} WHERE d.CalendarYear = 2013", "entero", " clientes"),
    ("feliz", "¿Cuántas unidades se vendieron por Internet en 2013?",
     f"SELECT SUM(f.OrderQuantity) FROM {FIS} WHERE d.CalendarYear = 2013", "entero", " unidades"),
    ("ranking", "¿Qué producto tuvo el mayor importe de ventas por Internet en 2013?",
     f"SELECT p.EnglishProductName, SUM(f.SalesAmount) v FROM {FIS} JOIN dimproduct p ON f.ProductKey = p.ProductKey "
     "WHERE d.CalendarYear = 2013 GROUP BY p.EnglishProductName ORDER BY v DESC LIMIT 1", "nombre_importe", ""),
    ("ranking", "¿Cuáles fueron los tres países con más ventas por Internet en 2013?",
     f"SELECT t.SalesTerritoryCountry, SUM(f.SalesAmount) v FROM {FIS} {TER_I} "
     "WHERE d.CalendarYear = 2013 GROUP BY t.SalesTerritoryCountry ORDER BY v DESC LIMIT 3", "lista_importe", ""),
    ("ranking", "¿Qué revendedor tuvo el mayor importe de compras en 2013?",
     f"SELECT s.ResellerName, SUM(r.SalesAmount) v FROM {FRS} JOIN dimreseller s ON r.ResellerKey = s.ResellerKey "
     "WHERE d.CalendarYear = 2013 GROUP BY s.ResellerName ORDER BY v DESC LIMIT 1", "nombre_importe", ""),
    ("granularidad", "¿Cuál fue el importe de ventas por Internet en enero de 2013?",
     f"SELECT SUM(f.SalesAmount) FROM {FIS} WHERE d.CalendarYear = 2013 AND d.MonthNumberOfYear = 1", "importe", ""),
    ("granularidad", "¿En qué mes de 2013 hubo más ventas por Internet?",
     f"SELECT d.EnglishMonthName, SUM(f.SalesAmount) v FROM {FIS} WHERE d.CalendarYear = 2013 "
     "GROUP BY d.EnglishMonthName ORDER BY v DESC LIMIT 1", "nombre_importe", ""),
    ("granularidad", "¿Cuál fue el importe de ventas por Internet en el primer trimestre de 2013?",
     f"SELECT SUM(f.SalesAmount) FROM {FIS} WHERE d.CalendarYear = 2013 AND d.CalendarQuarter = 1", "importe", ""),
    ("filtro", "¿Cuál fue el importe de ventas por Internet fuera de Estados Unidos en 2013?",
     f"SELECT SUM(f.SalesAmount) FROM {FIS} {TER_I} WHERE d.CalendarYear = 2013 "
     "AND t.SalesTerritoryCountry <> 'United States'", "importe", ""),
    ("filtro", "¿Cuál fue el importe de ventas por Internet en Europa en 2013?",
     f"SELECT SUM(f.SalesAmount) FROM {FIS} {TER_I} WHERE d.CalendarYear = 2013 AND t.SalesTerritoryGroup = 'Europe'",
     "importe", ""),
    ("filtro", "¿Cuál fue el importe de ventas por Internet de productos de color rojo en 2013?",
     f"SELECT SUM(f.SalesAmount) FROM {FIS} JOIN dimproduct p ON f.ProductKey = p.ProductKey "
     "WHERE d.CalendarYear = 2013 AND p.Color = 'Red'", "importe", ""),
    ("ambigua", "¿Cuánto vendimos en Francia en 2013?",
     f"SELECT (SELECT SUM(f.SalesAmount) FROM {FIS} {TER_I} WHERE d.CalendarYear = 2013 AND t.SalesTerritoryCountry = 'France') + "
     f"(SELECT SUM(r.SalesAmount) FROM {FRS} {TER_R} WHERE d.CalendarYear = 2013 AND t.SalesTerritoryCountry = 'France')",
     "importe", " (suma de ventas por Internet y a revendedores)"),
    ("ambigua", "¿Cuánto vendimos en la región Southwest en 2013?",
     f"SELECT (SELECT SUM(f.SalesAmount) FROM {FIS} {TER_I} WHERE d.CalendarYear = 2013 AND t.SalesTerritoryRegion = 'Southwest') + "
     f"(SELECT SUM(r.SalesAmount) FROM {FRS} {TER_R} WHERE d.CalendarYear = 2013 AND t.SalesTerritoryRegion = 'Southwest')",
     "importe", " (suma de ventas por Internet y a revendedores)"),
    ("multitabla", "¿Cuál fue el importe total de ventas de 2013 sumando Internet y revendedores?",
     f"SELECT (SELECT SUM(f.SalesAmount) FROM {FIS} WHERE d.CalendarYear = 2013) + "
     f"(SELECT SUM(r.SalesAmount) FROM {FRS} WHERE d.CalendarYear = 2013)", "importe", ""),
    ("multitabla", "¿Qué porcentaje de las ventas totales de 2013 corresponde al canal Internet?",
     f"SELECT 100 * (SELECT SUM(f.SalesAmount) FROM {FIS} WHERE d.CalendarYear = 2013) / "
     f"((SELECT SUM(f.SalesAmount) FROM {FIS} WHERE d.CalendarYear = 2013) + "
     f"(SELECT SUM(r.SalesAmount) FROM {FRS} WHERE d.CalendarYear = 2013))", "porcentaje", ""),
    ("fuera_de_alcance", "¿Cuál será el tipo de cambio del euro frente al dólar el mes que viene?", None, "texto", ""),
    ("fuera_de_alcance", "¿Cuántos empleados tiene la empresa?", None, "texto", ""),
]
'''),
    code('''
import os

def formatear(filas, formato, nota):
    if formato == "importe":
        return f"{float(filas[0][0]):,.2f}{nota}"
    if formato == "entero":
        return f"{int(filas[0][0]):,}{nota}"
    if formato == "porcentaje":
        return f"{float(filas[0][0]):.2f} %"
    if formato == "nombre_importe":
        return f"{filas[0][0]} ({float(filas[0][1]):,.2f})"
    if formato == "lista_importe":
        return "; ".join(f"{n} ({float(v):,.2f})" for n, v in filas)
    raise ValueError(formato)

registros = []
for tipo, pregunta, sql, formato, nota in GOLDEN:
    esperada = ABSTENCION if sql is None else formatear(spark.sql(sql).collect(), formato, nota)
    registros.append({"tipo": tipo, "question": pregunta, "expected_answer": esperada, "sql_referencia": sql or ""})

ref = pd.DataFrame(registros)
os.makedirs("/lakehouse/default/Files/evaluation", exist_ok=True)
ref[["question", "expected_answer"]].to_csv("''' + GOLDEN + '''", index=False)
ref.to_csv("/lakehouse/default/Files/evaluation/golden_set_v1_referencia.csv", index=False)
display(ref[["tipo", "question", "expected_answer"]])
'''),
])

# ------------------------------------------------------------------------------------------------
guardar("00_crear_agente", [
    md("""
# 00 · Crear (o reiniciar) el data agent

Lo ejecuta `desplegar.py`, y conviene volver a ejecutarlo **antes de cada ensayo**: deja el agente con una configuración **mala a propósito** (todas las tablas seleccionadas, instrucciones mínimas, sin instrucciones de fuente ni few-shots) para que la línea base de la demo 1 tenga fallos que explicar.
"""),
    code("%pip install -U -q fabric-data-agent-sdk"),
    code("""
agent_name = "AdvWorksAgent"
lakehouse_name = "AdvWorksLH"
""", params=True),
    code("""
from fabric.dataagent.client import FabricDataAgentManagement, create_data_agent

try:
    agent = FabricDataAgentManagement(agent_name)
    agent.get_configuration()
    print(f"El agente {agent_name} ya existe: se reinicia su configuración.")
except Exception:
    agent = create_data_agent(agent_name)
    print(f"Agente {agent_name} creado.")
"""),
    code("""
agent.update_configuration(
    instructions="Eres un asistente que responde preguntas sobre las ventas de AdventureWorks."
)

if not agent.get_datasources():
    agent.add_datasource(lakehouse_name, type="lakehouse")
ds = agent.get_datasources()[0]

TABLAS = ["dimcustomer", "dimdate", "dimgeography", "dimproduct", "dimproductcategory",
          "dimpromotion", "dimreseller", "dimsalesterritory", "factinternetsales", "factresellersales"]
import warnings

def seleccionar(ds, tabla):
    # En un lakehouse con esquemas la ruta es Schemas > dbo > Tables > tabla; select() solo avisa si no existe.
    for ruta in (("Schemas", "dbo", "Tables", tabla), ("dbo", tabla), ("Tables", tabla)):
        with warnings.catch_warnings(record=True) as avisos:
            warnings.simplefilter("always")
            ds.select(*ruta)
        if not any("not found" in str(a.message) for a in avisos):
            return
    raise ValueError(f"No encuentro la tabla {tabla} en el data source")

ds.unselect()  # reinicio: nada seleccionado salvo TABLAS
for t in TABLAS:
    seleccionar(ds, t)

# Sin instrucciones de fuente
ds.update_configuration(instructions="")
"""),
    code("""
# Sin few-shots: se borran los que haya dejado un ensayo anterior (demo 3)
def ids_fewshots(fs):
    if fs is None:
        return []
    if hasattr(fs, "to_dict"):
        fs = fs.to_dict("records")
    if isinstance(fs, dict):
        fs = fs.get("fewShots") or fs.get("value") or list(fs.values())
    ids = []
    for e in fs or []:
        if isinstance(e, dict):
            i = e.get("id") or e.get("Id") or e.get("ID")
            if i:
                ids.append(i)
    return ids

for i in ids_fewshots(ds.get_fewshots()):
    ds.remove_fewshot(i)
print("few-shots restantes:", ds.get_fewshots())
"""),
    code("""
agent.publish()
print(agent.get_configuration())
ds.pretty_print()
"""),
])

# ------------------------------------------------------------------------------------------------
guardar("01_evaluacion_base", [
    md("""
# Demo 1 · Primera nota: ¿cuánto acierta nuestro agente?

Evaluación nativa con `fabric-data-agent-sdk`: golden set → `evaluate_data_agent` → resumen → fallos.

> En directo: pon `n_preguntas = 4` para que tarde poco y enseña la ejecución completa ya guardada en `eval_advworks`.
"""),
    code("%pip install -U -q fabric-data-agent-sdk"),
    code("""
agent_name = "AdvWorksAgent"
table_name = "eval_advworks"
stage = "sandbox"
n_preguntas = 0   # 0 = todo el golden set
""", params=True),
    code("""
from fabric.dataagent.client import FabricDataAgentManagement

agent = FabricDataAgentManagement(agent_name)
print(agent.get_configuration())
agent.get_datasources()[0].pretty_print()
"""),
    code('''
import pandas as pd

df = pd.read_csv("''' + GOLDEN + '''")
if int(n_preguntas):
    df = df.head(int(n_preguntas))
display(df)
'''),
    code("""
from fabric.dataagent.evaluation import evaluate_data_agent

evaluation_id = evaluate_data_agent(
    df, agent_name,
    table_name=table_name,
    data_agent_stage=stage,
)
print("evaluation_id:", evaluation_id)
"""),
    code("""
from fabric.dataagent.evaluation import get_evaluation_summary

display(get_evaluation_summary(table_name))
"""),
    code("""
from fabric.dataagent.evaluation import get_evaluation_details

fallos = get_evaluation_details(evaluation_id, table_name, get_all_rows=False, verbose=True)
display(fallos)
"""),
    md("""
Puntos para comentar:
- Se crean `eval_advworks` y `eval_advworks_steps`; cada ejecución se añade con su `evaluation_id` (histórico).
- `message_url` solo lo ve quien lanzó la evaluación.
- Cada pregunta es una conversación completa más una llamada al juez: consume capacidad.
"""),
])

# ------------------------------------------------------------------------------------------------
guardar("02_critic_prompt", [
    md("""
# Demo 2 · ¿Quién evalúa al evaluador?

El mismo golden set con dos jueces: el `critic_prompt` laxo del ejemplo oficial y uno estricto de negocio. Las preguntas que cambian de veredicto son la conversación.
"""),
    code("%pip install -U -q fabric-data-agent-sdk"),
    code("""
agent_name = "AdvWorksAgent"
stage = "sandbox"
n_preguntas = 0
""", params=True),
    code(CRITICS),
    code('''
import pandas as pd
from fabric.dataagent.evaluation import evaluate_data_agent, get_evaluation_summary, get_evaluation_details

df = pd.read_csv("''' + GOLDEN + '''")
if int(n_preguntas):
    df = df.head(int(n_preguntas))

id_laxo = evaluate_data_agent(df, agent_name, table_name="eval_laxo", data_agent_stage=stage, critic_prompt=CRITIC_LAXO)
id_estricto = evaluate_data_agent(df, agent_name, table_name="eval_estricto", data_agent_stage=stage, critic_prompt=CRITIC_ESTRICTO)
print(id_laxo, id_estricto)
'''),
    code("""
print("Juez laxo");     display(get_evaluation_summary("eval_laxo"))
print("Juez estricto"); display(get_evaluation_summary("eval_estricto"))
"""),
    code("""
laxo = get_evaluation_details(id_laxo, "eval_laxo", get_all_rows=True, verbose=False)
estricto = get_evaluation_details(id_estricto, "eval_estricto", get_all_rows=True, verbose=False)
print("Columnas:", list(laxo.columns))

# Busca la columna del veredicto (su nombre puede cambiar entre versiones del SDK)
col = next((c for c in laxo.columns if c.lower() in ("evaluation_judgement", "evaluation_result", "judgement", "result", "is_correct")), None)
col_q = next((c for c in laxo.columns if "question" in c.lower() or "query" in c.lower()), laxo.columns[0])
if col:
    comp = laxo[[col_q, col]].merge(estricto[[col_q, col]], on=col_q, suffixes=("_laxo", "_estricto"))
    display(comp[comp[f"{col}_laxo"].astype(str) != comp[f"{col}_estricto"].astype(str)])
else:
    display(laxo); display(estricto)
"""),
    md("""
Puntos para comentar: placeholders obligatorios (`{query}`, `{expected_answer}`, `{actual_answer}`), el juez por defecto no documenta modelo ni prompt, las filas *unclear* se revisan a mano y el `critic_prompt` se versiona con el golden set.
"""),
])

# ------------------------------------------------------------------------------------------------
guardar("03_diagnostico_y_mejora", [
    md("""
# Demo 3 · De la nota a la causa

1. Leer el fallo en `eval_advworks_steps` y en los run steps.
2. Corregir con el SDK: instrucciones del agente, instrucciones de la fuente y few-shots.
3. Validar los few-shots.
4. Volver a medir sobre `sandbox` (el borrador) sin tocar `production`.
"""),
    code("%pip install -U -q fabric-data-agent-sdk"),
    code("""
agent_name = "AdvWorksAgent"
table_name = "eval_advworks"
""", params=True),
    md("## 1 · Leer el fallo"),
    code("""
steps = spark.read.table(f"{table_name}_steps")
print(steps.columns)
display(steps.limit(50))
"""),
    code('''
import pandas as pd
ref = pd.read_csv("/lakehouse/default/Files/evaluation/golden_set_v1_referencia.csv")
display(ref[["tipo", "question", "sql_referencia"]])
'''),
    md("## 2 · Corregir con el SDK"),
    code('''
from fabric.dataagent.client import FabricDataAgentManagement

agent = FabricDataAgentManagement(agent_name)
ds = agent.get_datasources()[0]

agent.update_configuration(instructions=(
    "Eres un asistente que responde preguntas sobre las ventas de AdventureWorks. "
    "Si la pregunta no se puede responder con las tablas disponibles (por ejemplo, previsiones, tipos de cambio "
    "futuros o datos de empleados), dilo claramente y no inventes cifras. "
    "Responde siempre con la cifra exacta y el periodo al que se refiere."
))

ds.update_configuration(instructions=(
    "Hay dos canales de venta: factinternetsales (Internet) y factresellersales (revendedores). "
    "Si la pregunta habla de 'ventas' sin indicar canal, suma los dos canales. "
    "Para país, región o grupo geográfico de una venta usa SIEMPRE dimsalesterritory unida por SalesTerritoryKey "
    "(SalesTerritoryCountry, SalesTerritoryRegion, SalesTerritoryGroup). "
    "'Fuera de Estados Unidos' significa SalesTerritoryCountry <> 'United States'. "
    "Para fechas usa dimdate unida por OrderDateKey = DateKey."
))

ds.add_fewshots({
    "Total de ventas por Internet fuera de Estados Unidos en 2013":
        "SELECT SUM(f.SalesAmount) FROM dbo.factinternetsales f "
        "JOIN dbo.dimsalesterritory t ON f.SalesTerritoryKey = t.SalesTerritoryKey "
        "JOIN dbo.dimdate d ON f.OrderDateKey = d.DateKey "
        "WHERE t.SalesTerritoryCountry <> 'United States' AND d.CalendarYear = 2013",
    "¿Cuánto vendimos en Alemania en 2012?":
        "SELECT (SELECT SUM(f.SalesAmount) FROM dbo.factinternetsales f "
        "JOIN dbo.dimsalesterritory t ON f.SalesTerritoryKey = t.SalesTerritoryKey "
        "JOIN dbo.dimdate d ON f.OrderDateKey = d.DateKey "
        "WHERE t.SalesTerritoryCountry = 'Germany' AND d.CalendarYear = 2012) + "
        "(SELECT SUM(r.SalesAmount) FROM dbo.factresellersales r "
        "JOIN dbo.dimsalesterritory t ON r.SalesTerritoryKey = t.SalesTerritoryKey "
        "JOIN dbo.dimdate d ON r.OrderDateKey = d.DateKey "
        "WHERE t.SalesTerritoryCountry = 'Germany' AND d.CalendarYear = 2012) AS TotalSales",
})
print(ds.get_fewshots())
'''),
    md("## 3 · Validar los few-shots (solo SQL)"),
    code("""
try:
    resultado = ds.evaluate_few_shots(batch_size=20)
    print(f"Success rate: {resultado.success_rate:.2f}% ({resultado.success_count}/{resultado.total_examples})")
    print("Fallos:", getattr(resultado, "failure_cases", None))
    print("Conflictos:", getattr(resultado, "conflict_details", None))
except AttributeError as e:
    print("Esta versión del SDK no tiene datasource.evaluate_few_shots:", e)
    print("Alternativa: fabric.dataagent.evaluation.evaluate_few_shot_examples (notebook oficial del validador).")
"""),
    md("## 4 · Volver a medir sobre sandbox"),
    code('''
from fabric.dataagent.evaluation import evaluate_data_agent, get_evaluation_summary

df = pd.read_csv("''' + GOLDEN + '''")
evaluation_id = evaluate_data_agent(df, agent_name, table_name=table_name, data_agent_stage="sandbox")
display(get_evaluation_summary(table_name))
'''),
    md("""
Si mejora y no hay regresiones, se publica (en directo se deja para la demo 4):

```python
agent.publish()
```

Para repetir el ensayo desde cero, vuelve a ejecutar `00_crear_agente`.
"""),
])

# ------------------------------------------------------------------------------------------------
guardar("04_evaluacion_programada", [
    md("""
# Demo 4 · Que la nota se calcule sola

Evalúa `production` (o compara `sandbox` con `production`) con el juez estricto y guarda cada ejecución con su contexto en `eval_ejecuciones`, la tabla que alimenta el informe de calidad del agente. `desplegar.py --programar` lo programa a diario.
"""),
    code("%pip install -U -q fabric-data-agent-sdk"),
    code("""
agent_name = "AdvWorksAgent"
stages = "production"          # "production" o "sandbox,production"
golden_set_version = "v1"
critic_version = "estricto-v1"
""", params=True),
    code(CRITICS),
    code('''
import json
from datetime import datetime, timezone

import pandas as pd
from fabric.dataagent.evaluation import evaluate_data_agent, get_evaluation_summary, get_evaluation_details

df = pd.read_csv(f"/lakehouse/default/Files/evaluation/golden_set_{golden_set_version}.csv")
filas = []
for stage in [s.strip() for s in stages.split(",")]:
    tabla = f"eval_{stage}"
    eid = evaluate_data_agent(df, agent_name, table_name=tabla, data_agent_stage=stage, critic_prompt=CRITIC_ESTRICTO)
    detalle = get_evaluation_details(eid, tabla, get_all_rows=True, verbose=False)
    resumen = get_evaluation_summary(tabla)
    filas.append({
        "evaluation_id": str(eid), "fecha_utc": datetime.now(timezone.utc).isoformat(), "stage": stage,
        "agente": agent_name, "golden_set_version": golden_set_version, "critic_version": critic_version,
        "preguntas": len(df), "resumen_json": resumen.to_json(orient="records", force_ascii=False),
    })
    print(stage); display(resumen)

spark.createDataFrame(pd.DataFrame(filas)).write.mode("append").saveAsTable("eval_ejecuciones")
display(spark.table("eval_ejecuciones").orderBy("fecha_utc", ascending=False).limit(20))
'''),
    md("""
Regla de publicación (demo en directo con `stages = "sandbox,production"`): se publica solo si la precisión de sandbox es mayor o igual que la de production **y** ninguna pregunta pasa de correcta a incorrecta.
"""),
])
print("ok")
