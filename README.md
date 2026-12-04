<h1 align="center">Flujo de leads y CRM con n8n</h1>

<p align="center"><i>Ningún lead se pierde, ninguna carpeta queda sin su paciente y nadie copia datos a mano</i></p>

<p align="center">
  <img alt="tests" src="https://img.shields.io/badge/tests-116%20passed-brightgreen">
  <img alt="n8n" src="https://img.shields.io/badge/n8n-self--hosted-EA4B71">
  <img alt="Zoho" src="https://img.shields.io/badge/Zoho-CRM%20%C2%B7%20Deluge%20%C2%B7%20Desk%20%C2%B7%20Flow-E42527">
  <img alt="python" src="https://img.shields.io/badge/python-3.12-3776AB">
  <img alt="licencia" src="https://img.shields.io/badge/licencia-MIT-blue">
</p>

---

## Qué resuelve

El repositorio tiene **dos casos**. El principal es una clínica de rehabilitación ficticia con Zoho CRM:

- **Captar pacientes sin perder ninguno.** Cada consulta entra por webhook, se valida (con consentimiento de salud), se descarta si ya existe y se da de alta en el CRM.
- **Puntuar y avisar.** Un score de 0 a 100 con desglose explicable decide si el lead es caliente, tibio o frío. Los calientes avisan a coordinación; si nadie contacta a un lead en 48 horas, salta un recordatorio.
- **Vincular miles de carpetas de historia clínica de Drive con el CRM sin renombrarlas.** 3.200 carpetas con nombres escritos a mano durante años se emparejan con 3.000 pacientes. Lo seguro se vincula solo, lo dudoso va a una cola de revisión y nunca se vincula a ciegas.
- **Tickets de atención vinculados al paciente.** Cada ticket de Zoho Desk se asocia al paciente por email, con tipo, prioridad y departamento.

El segundo caso, el flujo de leads del Club STEM, sigue [más abajo](#caso-2-flujo-de-leads-del-club-stem).

> **Origen.** Réplica pública, con datos sintéticos, de flujos que desarrollé para un CRM de clínicas (código privado). Aquí están llevados a Zoho CRM con n8n y Deluge.

| Caso | Datos | Qué prueba |
| --- | --- | --- |
| **Clínica Ejemplo de Rehabilitación** (ficticia, España) | 80 consultas, 3.000 pacientes, 3.200 carpetas de Drive | Captación, scoring, emparejado de carpetas, tickets. Zoho CRM + Drive + Desk |
| **Club STEM** (ficticio, Perú) | 44 leads | Webhook, deduplicado, segmentación, newsletter, seguimiento a 48 h |

---

## Arquitectura general

```mermaid
flowchart LR
    LP["Landing<br/>formulario_clinica"] -->|POST clinica/lead| WH["n8n<br/>webhooks"]
    WH --> LD["Zoho CRM<br/>Leads"]
    LD -->|convertir| CT["Zoho CRM<br/>Contacts = Pacientes"]
    CT --> TR["Zoho CRM<br/>Tratamientos"]
    WH -->|nurturing| MK["Zoho Campaigns<br/>Marketing Automation"]
    DR["Google Drive<br/>3.200 carpetas"] --> EM["Emparejador<br/>n8n y Python"]
    EM -->|vincular| CT
    EM -->|dudosas| CQ["Cola_Revision_Carpetas<br/>módulo custom"]
    CQ -->|botón de revisión| CT
    CT -->|solo Drive_Folder_ID| DR
    DK["Zoho Desk<br/>ticket"] <-->|email del paciente| CT
    CT -.->|propuesta, sin montar| AN["Zoho Analytics<br/>paneles"]
```

Las piezas de Zoho viven en [`zoho/`](zoho/): módulos, funciones Deluge y su equivalente en Zoho Flow.

---

## Los flujos

### 1. Captación, scoring y seguimiento a 48 h

```mermaid
flowchart TD
    W["Webhook<br/>clinica/lead"] --> N["Normalizar<br/>teléfono +34 y motivo"]
    N --> V{"¿Nombre, contacto<br/>y consentimiento?"}
    V -->|no| X["Descartado<br/>con motivo"]
    V -->|sí| D{"¿Ya existe<br/>en el CRM?"}
    D -->|sí| Y["Duplicado<br/>sin alta"]
    D -->|no| A["Clasificar área<br/>y puntuar 0 a 100"]
    A --> L["Alta en Zoho CRM<br/>Leads"]
    A -->|caliente| H["Aviso a coordinación<br/>primera valoración en 24 h"]
    A -->|tibio| T["Nurturing<br/>3 correos en 7 días"]
    A -->|frío| F["Nurturing<br/>boletín mensual"]
    C["Cada hora"] --> S{"¿Sin contacto 48 h<br/>y sin aviso previo?"}
    S -->|sí| R["Recordatorio<br/>y marca Seguimiento_Enviado"]
```

### 2. Emparejar carpetas de Drive con pacientes

```mermaid
flowchart TD
    DR["Drive<br/>3.200 carpetas"] --> K{"¿Código PAC-00001<br/>en el nombre?"}
    CRM["CRM<br/>3.000 pacientes"] --> K
    K -->|sí| VI["Vincular"]
    K -->|no| B["Nombre normalizado<br/>y bloqueo por llaves"]
    B --> SC{"Similitud"}
    SC -->|"92 % o más"| VI
    SC -->|"80 a 92 %"| RV["Revisión humana"]
    SC -->|"menos de 80 %"| SP["Sin pareja"]
    B -->|"duplicado o empate"| RV
    B -->|"segundo apellido omitido"| RV
    VI --> UP["Drive_Folder_ID<br/>en el paciente"]
    RV --> CQ["Cola_Revision_Carpetas"]
```

### 3. Carpeta de paciente nuevo, idempotente

```mermaid
flowchart TD
    W["Webhook<br/>clinica/paciente-nuevo"] --> I{"¿El CRM ya tiene<br/>Drive_Folder_ID?"}
    I -->|sí| E["Ya existía<br/>no se crea nada"]
    I -->|no| Q{"¿Hay una carpeta en Drive<br/>con ese código?"}
    Q -->|sí| E2["Ya existía<br/>se vincula"]
    Q -->|no| CR["Crear carpeta<br/>llamada con el código"]
    CR --> G["Guardar solo el ID<br/>en el CRM"]
    E2 --> G
    E --> RS["Responder al webhook"]
    G --> RS
```

Llamarlo dos veces con el mismo paciente no duplica la carpeta.

### 4. Ticket de soporte vinculado al paciente

```mermaid
flowchart TD
    W["Webhook<br/>clinica/ticket"] --> B["Buscar paciente<br/>por email"]
    B --> M{"¿El email está<br/>en el CRM?"}
    M -->|sí| V["Ticket vinculado<br/>al paciente"]
    M -->|no| U["Ticket sin vincular<br/>recepción lo asocia a mano"]
    V --> C["Clasificar tipo,<br/>prioridad y departamento"]
    U --> C
    C --> DK["Crear ticket<br/>en Zoho Desk"]
```

---

## Resultados medibles

Datos 100 % sintéticos, medidos en un n8n 3.4.4 local y con la implementación Python (`python -m pytest -q`: **116 en verde**).

| Prueba | Resultado |
| --- | --- |
| Emparejado completo, 3.200 carpetas y 3.000 pacientes | **2.337 vincular · 554 revisión · 309 sin pareja** |
| Vínculos erróneos frente a la verdad de terreno | **0** |
| Tiempo del emparejado en Python | **~0,3 s** |
| Demo en n8n, 69 carpetas | 35 vincular · 24 revisión · 10 sin pareja |
| Captación, 80 consultas | 68 nuevas · 8 duplicadas · 4 inválidas |
| De las 68 nuevas | 14 calientes · 34 tibias · 20 frías |

Ejemplo de desglose, un lead de score 89: urgencia 30 · canal mutua 12 · mutua 10 · datos completos 20 · área 12 · detalle 5.

La verdad de terreno es un CSV que genera `scripts/generar_data_clinica.py` junto con los datos: dice a qué paciente pertenece cada carpeta, y los tests comprueban que ningún vínculo automático la contradiga.

---

## Decisiones de diseño

- **El CRM guarda solo el ID de la carpeta.** Son datos de salud (RGPD, art. 9): el contenido clínico se queda en Drive, con sus permisos.
- **Segundo apellido omitido: nunca se vincula solo.** "María García" puede ser varias personas; va a revisión.
- **Duplicados y empates van a revisión.** En salud es peor vincular mal que vincular tarde.
- **Bloqueo de candidatos por las 3 primeras y las 3 últimas letras de cada palabra.** Evita comparar 3.200 × 3.000 pares y tolera errores de tipeo en medio de la palabra.
- **Consentimiento de salud obligatorio.** Sin él, la consulta se descarta y el motivo no se analiza.
- **"Mañana" suelto no es urgencia.** "Por la mañana" es una franja horaria; solo cuentan frases como "para mañana" o "hoy".
- **Campo `Seguimiento_Enviado`.** El recordatorio de 48 h se manda una vez, no cada hora.
- **Paridad Python ↔ JavaScript por test.** La lógica vive en Python (para probarla) y en el nodo Code de n8n; un test ejecuta el JS y compara resultado a resultado.
- **Deluge para lo que decide sobre un registro, n8n o Flow para mover datos entre sistemas.** Detalle y límites en [`zoho/README.md`](zoho/README.md).

---

## Probarlo en 5 minutos

```bash
pip install -r requirements.txt
python scripts/generar_data_clinica.py      # 3.000 pacientes, 3.200 carpetas y verdad de terreno
python scripts/generar_data_captacion.py    # 80 consultas
python scripts/build_workflow_carpetas.py   # construye los workflows de carpetas
python scripts/build_workflow_captacion.py  # construye los de captación y ticket
python -m pytest -q                         # 116 tests
python -m src.emparejar_carpetas            # emparejado completo, ~0,3 s
```

Con n8n de verdad (Docker):

```bash
docker compose up -d
for w in workflow_captacion_demo workflow_carpetas_demo workflow_carpeta_paciente_nuevo_demo workflow_ticket_demo; do
  docker exec club_stem_n8n n8n import:workflow --input=/workflows/$w.json
done
```

Activa los cuatro workflows DEMO desde la interfaz (`http://localhost:5678`). No piden credenciales. Después abre `formulario_clinica/index.html` con doble clic, o prueba los webhooks con curl:

```bash
# captación: una consulta de paciente
curl -X POST http://localhost:5678/webhook/clinica/lead \
  -H "Content-Type: application/json" \
  -d '{"nombre":"Marta García","email":"marta@example.com","telefono":"600123123","mensaje":"Dolor de rodilla tras operación, necesito cita lo antes posible","canal":"mutua","mutua":"Mutua Ejemplo","consentimiento":"si"}'

# ticket de soporte (paciente1@example.com existe en el CRM demo: sale vinculado)
curl -X POST http://localhost:5678/webhook/clinica/ticket \
  -H "Content-Type: application/json" \
  -d '{"nombre":"Paciente Demo Uno","email":"paciente1@example.com","asunto":"Factura de enero","mensaje":"Necesito el justificante para mi mutua"}'

# carpeta de paciente nuevo (llámalo dos veces: la segunda responde "existente")
curl -X POST http://localhost:5678/webhook/clinica/paciente-nuevo \
  -H "Content-Type: application/json" \
  -d '{"codigo_paciente":"PAC-09001","nombre":"Marta","apellidos":"García López"}'
```

El emparejado completo se ejecuta importando `workflow_carpetas_demo.json` y pulsando "Execute workflow": lleva una muestra de 69 carpetas embebida.

---

## Zoho

Todo lo de Zoho está en [`zoho/`](zoho/):

| Documento | Contenido |
| --- | --- |
| [`zoho/README.md`](zoho/README.md) | Visión general, cuándo Deluge y cuándo n8n o Flow, límites y orden de montaje |
| [`zoho/modulos.md`](zoho/modulos.md) | Módulos, campos, relaciones y regla de privacidad |
| [`zoho/deluge/`](zoho/deluge/) | Seis funciones Deluge: scoring, convertir lead, carpeta de paciente, cola de revisión, vincular ticket, emparejado por lotes |
| [`zoho/flow.md`](zoho/flow.md) | Cada workflow de n8n explicado en Zoho Flow |
| [`docs/clinica-zoho.md`](docs/clinica-zoho.md) | Requisitos de un puesto Zoho frente a las piezas del repo, y cómo se traslada a un despacho jurídico |

**Estado:** montado en un sandbox de Zoho CRM con datos ficticios. Módulos, campos y la función `lead_scoring` con su regla de workflow funcionan y dan los mismos resultados que el Python (94 caliente, 42 tibio, 16 frio). Las funciones que necesitan conexiones OAuth (Drive, Desk, conversión por REST) están escritas pero sin ejecutar. Detalle y lo que enseñó la org en [`zoho/README.md`](zoho/README.md#probado-en-la-org). Zoho Analytics figura en la arquitectura como propuesta: no hay paneles montados.

| Regla de workflow | Lead caliente: tarea creada |
| --- | --- |
| ![Regla de workflow en Zoho CRM](docs/zoho/01-regla-workflow-lead-scoring.jpg) | ![Tarea creada para el lead caliente](docs/zoho/04-lead-caliente-tarea-creada.jpg) |
| **Campos escritos por Deluge (94, caliente)** | **Lanzado por la regla (42, tibio)** |
| ![Lead con puntuación 94](docs/zoho/05-lead-94-caliente-campos.jpg) | ![Lead con puntuación 42](docs/zoho/06-workflow-ok-lead-42-tibio.jpg) |

---

## Video de la clínica

Recorrido de casi 3 minutos, con capturas reales: formulario, n8n, tickets, carpetas de Drive y la org de Zoho CRM con la función Deluge disparada por la regla de workflow.

![Vista previa del video de la clínica](docs/video-clinica.gif)

Video completo: [docs/video-clinica.mp4](docs/video-clinica.mp4) (1280x720, sin audio).

---

## Estructura

```
├── src/
│   ├── captacion_clinica.py       # captación, scoring, seguimiento y ticket
│   ├── emparejar_carpetas.py      # emparejado de carpetas con pacientes
│   └── flujo_leads.py             # caso Club STEM
├── workflows/
│   ├── src/*.js                   # código de los nodos Code, revisable
│   └── workflow_*.json            # importables: DEMO sin credenciales y producción
├── zoho/                          # módulos, funciones Deluge y Zoho Flow
├── formulario_clinica/            # landing que dispara el webhook de captación
├── formulario_demo/               # formulario del caso Club STEM
├── scripts/                       # data sintética, build de workflows, simulador
├── tests/                         # 116 tests, con paridad JS ↔ Python
├── docs/                          # clinica-zoho.md, videos y capturas de Zoho (docs/zoho/)
└── docker-compose.yml             # n8n self-hosted
```

---

# Caso 2: flujo de leads del Club STEM

## Para qué existe

Cada consulta que llega por la web o por Podium se copiaba a mano a una hoja de cálculo y a la lista de correo. Se perdían leads, se duplicaban registros y nadie sabía a quién ya se había contactado.

**Este caso recibe cada consulta por webhook, la valida, detecta si ya existe, la clasifica por interés y la reparte a donde tiene que ir. Sin que nadie copie nada.**

```mermaid
flowchart TD
    F["Formulario web / Podium"] -->|webhook| N
    subgraph N ["n8n"]
        A["Normalizar<br/>teléfono y nombre"] --> B{"¿Datos<br/>utilizables?"}
        B -->|no| X["Descartado<br/>con motivo"]
        B -->|sí| C{"¿Ya existe<br/>en el CRM?"}
        C -->|sí| Y["Duplicado<br/>no se re-suscribe"]
        C -->|no| D["Segmentar por<br/>palabras clave"]
    end
    D --> E["CRM<br/>Google Sheets"]
    D --> G["Newsletter<br/>etiqueta = segmento"]
    D --> H["Aviso al equipo<br/>Telegram"]
    E -.->|48 h sin contacto| I["Recordatorio<br/>automático"]
```

## Demo en video

https://github.com/user-attachments/assets/0d606770-8a6e-4ed7-9171-29198633e026

<p align="center"><i>Un lead entra por el formulario, n8n lo valida, lo
clasifica por segmento y responde. La copia del archivo está en
<a href="docs/video.mp4">docs/video.mp4</a>.</i></p>

## Qué hace

1. **Limpia** el dato: el teléfono queda siempre en formato `+51#########` y el nombre bien capitalizado, venga como venga del formulario.
2. **Descarta duplicados** por correo o por teléfono, aunque estén escritos distinto (`987-654-321` y `+51987654321` son la misma persona).
3. **Segmenta** en talleres, voluntariado, donación o consulta general según lo que la persona escribió.
4. **Dispara tres acciones**: registrar en el CRM, suscribir al newsletter con su etiqueta y avisar al equipo por Telegram.
5. **Persigue el seguimiento**: si nadie contactó al lead en 48 horas, manda un recordatorio.

## Probarlo en 2 minutos

```bash
pip install pytest
python scripts/generar_data.py      # 44 leads ficticios
python scripts/simular_flujo.py     # el flujo completo, sin instalar n8n
python -m pytest tests/test_flujo_leads.py tests/test_paridad_js.py -v   # 42 tests de este caso
```

También puedes abrir `formulario_demo/index.html` con doble clic: funciona en
modo simulado sin levantar nada.

Con n8n de verdad (Docker):

```bash
docker compose up -d
docker exec club_stem_n8n n8n import:workflow --input=/workflows/workflow_leads_demo.json
docker exec club_stem_n8n n8n update:workflow --id=clubstemleadsdemo --active=true
docker restart club_stem_n8n
```

## El detalle que más cuesta ver

La lógica vive **dos veces**: en Python (para poder probarla) y en el nodo Code de n8n (para que corra en el flujo). Dos copias que se desincronizan en silencio son una bomba de tiempo, así que hay un test que **ejecuta el código del nodo fuera de n8n** y compara lead por lead contra la implementación Python.

Ese test ya evitó un bug real: `D'Angelo` salía como `D'angelo` solo en JavaScript.

---

## Flujo de trabajo con Git

El repositorio sigue **Git Flow**: `main` siempre desplegable, `develop` como
integración, y una rama por cambio. Los merges son `--no-ff` para que cada
funcionalidad quede como un bloque legible en el historial, y cada versión
lleva su tag.

```mermaid
gitGraph
   commit id: "chore: repo setup"
   branch develop
   checkout develop
   branch feature/core
   commit id: "feat: core logic"
   checkout develop
   merge feature/core
   branch feature/tests
   commit id: "test: suite"
   checkout develop
   merge feature/tests
   checkout main
   merge develop tag: "v1.0.0"
   checkout develop
   branch fix/review
   commit id: "fix: review findings"
   checkout develop
   merge fix/review
   checkout main
   merge develop tag: "v1.1.0"
```

| Rama | Para qué |
| --- | --- |
| `main` | Solo versiones liberadas. Cada merge lleva su tag. |
| `develop` | Integración de todo lo terminado. |
| `feature/*` | Una funcionalidad nueva. |
| `fix/*` | Una corrección concreta. |
| `release/*` | Preparación de la versión, luego se fusiona a `main` y `develop`. |

Los mensajes siguen [Conventional Commits](https://www.conventionalcommits.org/):
`feat:`, `fix:`, `test:`, `docs:`, `chore:` — con el porqué del cambio en el
cuerpo, no solo el qué.

---

## Documentación

| Documento | Contenido |
| --- | --- |
| [`GUIA.md`](GUIA.md) | Guía técnica completa: arquitectura, decisiones, configuración y puesta en marcha |
| [`DECISION_N8N_VS_MAKE.md`](DECISION_N8N_VS_MAKE.md) | Comparación por criterio, regla de decisión y plan de consolidación en tres fases |
| [`zoho/README.md`](zoho/README.md) | Capa Zoho: módulos, Deluge, Flow, límites y orden de montaje |
| [`docs/clinica-zoho.md`](docs/clinica-zoho.md) | Mapa requisito de puesto Zoho → pieza del repo, y traslado a un despacho jurídico |

---

## Licencia

[MIT](LICENSE) · Daniel Yataco Blas

> Proyecto de demostración construido con **datos ficticios**. No es un sistema
> en producción de ninguna organización.
