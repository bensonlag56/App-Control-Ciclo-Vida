# Control de activos — aplicación web con agentes de IA

Aplicación web monolítica (Flask + Jinja2 + Bootstrap) con base de datos PostgreSQL en Neon para controlar el ciclo de
vida de activos críticos de MYPE de Trujillo. Indicadores de la investigación: **TD** (MTTD), **TE** (IRA) y **TC**
(tasa de cumplimiento del mantenimiento preventivo).

## Estructura

```
control-activos/
├── app/
│   ├── __init__.py          fábrica de la app, Blueprints, comandos (init-db, demo, tareas)
│   ├── config.py            configuración por variables de entorno (RNF-12)
│   ├── models.py            modelo de datos (12 tablas de la tesis + 7 de apoyo)
│   ├── routes/              un Blueprint por módulo
│   ├── services/            reglas de negocio, indicadores, reportes, almacenamiento…
│   │   └── ia/              cliente de Gemini, RAG, orquestador
│   │       └── agentes/     registro, diagnóstico, mantenimiento, vida útil, revisión y reportes
│   ├── static/              css, js, librerías (Bootstrap, Chart.js, lector QR)
│   ├── templates/           pantallas Jinja2
│   └── test/                pruebas unitarias y de integración (pytest)
├── requirements.txt  ·  wsgi.py  ·  render.yaml  ·  .env.example  ·  pytest.ini
```

## Probarlo en tu computadora

Requiere Python 3.11 o superior (se probó con 3.13).

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate     macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # en Windows: copy .env.example .env
flask --app wsgi demo           # crea las tablas y carga datos de ejemplo
flask --app wsgi run --debug    # abre http://127.0.0.1:5000
```

Sin `DATABASE_URL` usa SQLite (`instance/local.db`); sin `GEMINI_API_KEY` el asistente funciona solo con sus agentes
deterministas y busca en los manuales por palabras.

Usuarios de ejemplo (contraseña `demo123`, datos **ficticios**):

| Usuario | Rol | Empresa |
| --- | --- | --- |
| `propietario` | Propietario | Lavandería Demo E.I.R.L. |
| `operario`, `operario.b` | Operario | Lavandería Demo E.I.R.L. |
| `distribuidora` | Propietario | Distribuidora Demo S.A.C. |
| `operario.d` | Operario | Distribuidora Demo S.A.C. |

Para usar el sistema con una empresa real: entra a `/registro` (o usa `flask --app wsgi crear-empresa`).
No cargues los datos de ejemplo en la base de la evaluación.

## Conectar Neon

1. Crea un proyecto en Neon y copia la cadena de conexión (Connect) en `DATABASE_URL`.
2. `flask --app wsgi init-db` crea la extensión `pgvector`, las tablas y el índice HNSW de los embeddings.
3. Documentos: con `ALMACENAMIENTO=local` se guardan en `instance/archivos` (en Render ese disco se borra al reiniciar).
   Para guardarlos en Neon Object Storage (compatible con S3) pon `ALMACENAMIENTO=s3` y las variables
   `S3_BUCKET`, `AWS_ENDPOINT_URL_S3`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` y `AWS_REGION` que entrega Neon.
   Neon Object Storage es un producto nuevo: revisen en su panel si está disponible en su plan.

## Desplegar en Render

Sube el proyecto a GitHub y crea el servicio desde `render.yaml` (Blueprint) o como Web Service:

- Build: `pip install -r requirements.txt && flask --app wsgi init-db`
- Start: `gunicorn -w 2 -t 120 wsgi:app`
- Variables: `DATABASE_URL`, `SECRET_KEY`, `GEMINI_API_KEY`, `BASE_URL` (la URL pública, para los QR), `COOKIE_SEGURA=1`.

En el plan gratuito el servicio se duerme sin visitas; mientras duerme no corren las tareas programadas. Por eso las
alertas y propuestas también se recalculan al abrir el inicio. Para un aviso puntual pueden programar un cron que llame
`flask --app wsgi tareas`. Revisen las condiciones actuales del plan gratuito de Render antes de la evaluación.

## Agentes y RAG

- **Orquestador** (`services/ia/orquestador.py`): limita la consulta a la empresa del usuario, reconoce la intención con
  reglas (y con Gemini solo si las reglas no alcanzan) y deriva al agente. Responde por partes (RNF-03).
- **Agentes deterministas**: mantenimiento (propone órdenes preventivas), vida útil (E[y₁] = E[Z] − t) y revisión y
  reportes (estado, riesgo, indicadores, costos, tablas). Las cifras salen de SQL y Python, nunca del modelo (RNF-13).
- **Agentes con LLM**: diagnóstico (RAG sobre manuales con cita de página), registro (extrae la ficha borrador) y la
  redacción en lenguaje sencillo. Si el modelo cambia una cifra, se descarta su versión.
- **RAG solo para documentos**: los manuales y fichas técnicas (PDF con texto o TXT) se fragmentan, se vectorizan con
  `gemini-embedding-2` (768 dimensiones) y se guardan en `pgvector`. Los datos de los activos no pasan por RAG: se
  consultan con SQL filtrado por empresa.
- **RF-030**: crear activos, reportar fallas por chat y crear órdenes son *propuestas* que una persona aprueba.
- **RNF-09**: antes de enviar texto a Gemini se quitan montos, DNI, RUC, teléfonos, correos y nombres de personas.
- **RNF-06**: sin clave, sin cuota o sin internet, el asistente responde con los agentes deterministas.

Los nombres de modelo (`gemini-3.6-flash`, `gemini-embedding-2`) se verificaron en la documentación de Google el
30/11/2026; cambian con frecuencia, por eso se configuran en `.env`. Si cambian la dimensión de los embeddings, vuelvan
a crear la tabla `fragmento_documento`.

## Pruebas

```bash
pytest                                   # SQLite en memoria
TEST_DATABASE_URL=postgresql+psycopg://usuario:clave@host/basededatos pytest   # PostgreSQL con pgvector
```

Cubren reglas con casos resueltos a mano (criticidad, prioridad, MTTD, IRA, TC, anomalías, vida útil, reparar o
reemplazar), seguridad (roles, separación por empresa, hash, CSRF, privacidad), operación (fallas, lecturas, conteo,
mantenimiento, repuestos, sincronización sin conexión), asistente (intenciones, RAG, aprobaciones, fallos de la IA,
datos sensibles) y reportes. No usan internet: Gemini se reemplaza por un modelo falso.

## Indicador TC

`TC (%) = preventivos ejecutados a tiempo / preventivos programados × 100`. Se cuentan las órdenes preventivas no
canceladas cuya fecha programada cae en el periodo y ya llegó; una orden está «a tiempo» si se cerró hasta N días después
de lo programado (N = *tolerancia* en Configuración, 2 por defecto). Definan N en la tesis y no lo cambien durante la
evaluación. La ficha de observación de TC se exporta en Reportes → Fichas de observación.

## Modelo de datos

Las 12 tablas de la Figura 6 se mantienen. Se agregaron 7 tablas de apoyo y algunas columnas para cubrir los
requisitos; conviene actualizar la Figura 6 y la Tabla 5:

| Tabla | Para qué |
| --- | --- |
| `fragmento_documento` | fragmentos y embeddings de los manuales (RAG) |
| `vencimiento` | garantías, licencias, inspecciones y calibraciones (RF-025) |
| `conteo_fisico`, `conteo_detalle` | conteos con QR y su IRA (RF-012) |
| `alerta` | centro de alertas y escalamiento (RF-031) |
| `propuesta` | acciones de los agentes pendientes de aprobación (RF-030) |
| `auditoria` | registro de actividad (RNF-10) |
