# Vistas semánticas en Fabric con Apache Ossie

Código de la demo de la sesión **«Vistas semánticas en Fabric · Implementación de Apache Ossie»**
(Fabric User Group España, Fabric Christmas Presents 2026).
[Diapositivas en PDF](<FUGE - Vistas semánticas en Fabric - Apache Ossie.pdf>).

Con este repositorio puedes repetir la demo en tu propio tenant: define las métricas oficiales de FraSoHome,
un retailer ficticio, en YAML con formato Apache Ossie dentro del lakehouse; Fabric las compila a un modelo
Direct Lake de solo lectura, y un Data Agent responde con ellas.

> ⚠️ **Preview.** Las vistas semánticas están en preview pública desde noviembre de 2026, así que los menús y
> los mensajes pueden cambiar. El despliegue y los notebooks se probaron el 26-11-2026 con el formato
> `version: 0.2.0.dev0`.

## El problema: ¿cuánto vendió FraSoHome?

La misma tabla de movimientos da tres respuestas, y las tres consultas son correctas:

| Cifra | Quién | Cómo la calcula |
|---:|---|---|
| 1.602.458 € | Marketing | Suma las líneas de venta |
| 1.474.494 € | Finanzas | Resta las devoluciones |
| 1.463.929 € | Informe anual | Suma 2024, 2025 y 2026, y pierde 40 movimientos sin fecha válida |

La vista semántica fija una sola definición oficial de «ventas netas» (la segunda), junto al dato, para los
informes y para los agentes.

## Qué necesitas

- Una capacidad de Fabric **F2 o superior**. El Data Agent no funciona en una capacidad trial.
- Copilot y el Data Agent activados en la configuración del tenant.
- Un usuario que pueda crear workspaces y asignarlos a la capacidad.
- Python 3.11 o superior y [Azure CLI](https://learn.microsoft.com/cli/azure/install-azure-cli).

La demo crea su propio workspace. No uses uno conectado a Git, a pipelines de despliegue o a soluciones de
Power Platform, ni con private links a nivel de workspace: la preview no publica vistas semánticas en ellos.

## Despliegue

```powershell
git clone https://github.com/antoniosql/fabric-demos
cd fabric-demos/fabric-semantic-views

python -m venv .venv
.\.venv\Scripts\Activate.ps1      # en macOS o Linux: source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env              # y rellena al menos la capacidad
az login --tenant <tenant-id>

python scripts/fabdemo.py check              # comprueba configuración, login y capacidad
python scripts/fabdemo.py --dry-run deploy   # opcional: imprime cada llamada sin tocar Fabric
python scripts/fabdemo.py deploy --run       # crea todo y ejecuta los notebooks 00 y 01
```

`deploy --run` crea el workspace y el lakehouse, sube los datos y el código a OneLake, publica los notebooks y
ejecuta los dos que construyen las tablas (unos 4 minutos). Puedes repetirlo: reutiliza lo que ya exista.

La configuración está en `.env`, que no se sube a git:

| Variable | Para qué | Por defecto |
|---|---|---|
| `FABRIC_CAPACITY_ID` o `FABRIC_CAPACITY_NAME` | Capacidad donde se crea el workspace (rellena una de las dos) | — |
| `FABRIC_TENANT_ID` | Tenant de Entra; opcional si tu cuenta solo tiene uno | — |
| `FABRIC_WORKSPACE_NAME` | Workspace de la demo | `ws_frasohome_semantic_views` |
| `FABRIC_LAKEHOUSE_NAME` | Lakehouse con los datos y las tablas | `lh_frasohome` |
| `FABRIC_LAKEHOUSE_SCHEMAS` | Lakehouse con esquemas. Con `false`, quita `dbo.` de los `source` de `schema.yaml` | `true` |
| `FABRIC_AUTH_MODE` | `cli` (usa `az login`), `browser` o `devicecode` | `cli` |

<details>
<summary>Despliegue manual, sin el script</summary>

1. Crea un workspace en la capacidad y, dentro, un lakehouse con esquemas.
2. Sube `data/*.csv` a `Files/bronze` y `src/frasohome_fabric/` a `Files/src/frasohome_fabric`.
3. Copia `notebooks/00_build_lakehouse.py` y `notebooks/01_prep_vista_semantica.py` en dos notebooks de Fabric
   (cada `# %%` es una celda), con ese lakehouse por defecto, y ejecútalos en orden.

</details>

## Demo 1 · De tabla gold a vista publicada

1. Abre el lakehouse `lh_frasohome`, pulsa **New semantic view** en la cinta y llámala `frasohome_ventas`. El
   nombre tiene que ser ese, porque es el `name` de los YAML.
2. Borra el YAML de inicio que crea Fabric. Después, clic derecho en la carpeta de la vista → **Upload** →
   `schema.yaml` y `metrics-ventas.yaml`.
3. Clic derecho en la carpeta → **Publish**. La primera publicación tarda más.
4. Abre `SystemContext/Semantic Views/frasohome_ventas/` para ver el TMDL generado. No lo edites: el YAML es la
   fuente de verdad. En el workspace aparece también el modelo semántico `frasohome_ventas`.
5. Abre el modelo en **DAX query view** y valida las métricas:

   ```dax
   EVALUATE ROW("Brutas", [Ventas brutas], "Devoluciones", [Importe devoluciones], "Netas", [Ventas netas])
   ```

   | Brutas | Devoluciones | Netas |
   |---:|---:|---:|
   | 1.602.458,02 | 127.963,92 | 1.474.494,10 |

   Son las mismas cifras que calcula en SQL el notebook `01_prep_vista_semantica`.

## Demo 2 · El agente responde con la definición

1. En el workspace, crea un **Data Agent** y añade como fuente el modelo semántico `frasohome_ventas`, no el
   lakehouse.
2. Pregúntale, sin darle ninguna instrucción sobre cómo calcular las ventas:

   | Pregunta | Respuesta esperada |
   |---|---|
   | ¿Cuáles fueron las ventas netas por canal en 2025? | Online 288.162,16 € y tienda (POS) 844.940,26 € |
   | ¿Cuánto crecieron las ventas netas en 2025 frente a 2024? | Alrededor del +239 % |

3. Despliega los pasos de la respuesta y mira la DAX generada: debe usar la medida `[Ventas netas]`, no sumar
   `importe_signed`.

El +239 % no es crecimiento del negocio: los datos de 2024 casi no tienen ventas en tienda.

## Extra · ¿Cuánto Ossie entiende Fabric?

Sube `metrics-portabilidad.yaml` a la carpeta de la vista y vuelve a publicar. Según la documentación de la
preview, Fabric publica lo que sabe ejecutar y avisa del resto:

| En el YAML | Qué hace Fabric |
|---|---|
| Métrica con dos dialectos, `DAX` y `ANSI_SQL` | Publica la versión DAX e ignora la de SQL |
| Métrica solo con `ANSI_SQL` | La omite |
| `ai_context` (sinónimos para la IA) | Lo descarta |

Dos pruebas más:

- Crea una métrica que se llame `movimientos`, igual que una tabla: ahí el publish falla.
- Desde otro lakehouse, crea un shortcut de OneLake a `Context/Semantic Views/frasohome_ventas` para reutilizar
  la vista.

## Si algo no sale

| Síntoma | Qué mirar |
|---|---|
| No aparece **New semantic view** o el publish no está disponible | Que la preview haya llegado a tu tenant y que el workspace no esté conectado a Git ni a un pipeline |
| El publish no encuentra una tabla | Que exista `dbo.gold_fact_movimientos` en el lakehouse. Si no, ejecuta `python scripts/fabdemo.py run` |
| No puedes crear el Data Agent | Que la capacidad sea F2 o superior y que Copilot y el Data Agent estén activados en el tenant |
| El notebook 00 imprime `DIFIERE` | Es lo esperado. Compara con una referencia que trata de otra forma los importes vacíos o mal escritos. Las cifras buenas para esta demo son las de este README |

## Limpieza y coste

```powershell
python scripts/fabdemo.py teardown --yes
```

Borra el workspace entero si lo creó el script. Si ya existía, solo borra el lakehouse y los notebooks: elimina a
mano el modelo `frasohome_ventas` y el Data Agent.

Para repetir solo la parte de la vista, borra su carpeta en `Context/Semantic Views/`, el modelo generado (borrar
la carpeta no lo borra) y el Data Agent. Las tablas te sirven para la siguiente vez.

No hay recursos de Azure aparte de la capacidad de Fabric. Las vistas semánticas no tienen medidor propio: usan
almacenamiento de OneLake y Direct Lake, y el Data Agent consume CU de la capacidad. Si es de pago por uso,
ponla en pausa al terminar.

## Qué hay en la carpeta

| Fichero | Para qué |
|---|---|
| `schema.yaml` | Tablas y relaciones de la vista `frasohome_ventas` |
| `metrics-ventas.yaml` | Las once métricas oficiales en DAX |
| `metrics-portabilidad.yaml` | Métricas del apartado extra, con partes de Ossie que Fabric omite |
| `notebooks/00_build_lakehouse.py` | De los CSV a las tablas bronze, silver y gold |
| `notebooks/01_prep_vista_semantica.py` | Crea `gold_fact_movimientos` y `gold_dim_fecha`, y calcula las cifras para validar la vista |
| `notebooks/99_reset_vista_semantica.py` | Borra esas dos tablas. Para recuperarlas, vuelve a ejecutar el 01 |
| `src/frasohome_fabric/` | Código PySpark de limpieza que usan los notebooks |
| `data/` | Los 8 CSV de FraSoHome |
| `scripts/fabdemo.py` | Despliegue: `check`, `deploy`, `run`, `status` y `teardown` |
| `scripts/register_claude_app.ps1` | Opcional: registra en Entra la aplicación para conectar Claude con el Data Agent |
| `tests/test_offline.py` | Pruebas sin tenant: `python -m unittest discover -s tests` |

## Datos

FraSoHome es una empresa ficticia. Los CSV son el caso `retail_omnicanal` de
[frasohome-demos](https://github.com/antoniosql/frasohome-demos) e incluyen errores de calidad: fechas
fuera de rango, importes mal escritos y claves sin pareja. La limpieza parte del pipeline de
[Tenerife Summer Sessions 2026](https://github.com/antoniosql/materiales-sesiones/tree/main/tenerife-summer-sessions-2026),
simplificado para que la demo no dependa de nada más.

## Recursos

- [Apache Ossie](https://ossie.apache.org)
- [Artículos de Antonio Soto en Medium](https://medium.com/@antoniosql), entre ellos el de Apache Ossie y las
  metric views de Databricks
