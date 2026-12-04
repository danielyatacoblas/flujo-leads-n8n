# Capa Zoho

La misma lógica del flujo de leads, montada dentro de **Zoho CRM + Deluge + Drive + Desk + Flow**, para una clínica de rehabilitación ficticia (España, datos sintéticos).

> **Estado (diciembre de 2026): montado en parte en una org real.** Módulos, campos, variable de organización, la función `lead_scoring` y su regla de workflow funcionan en un sandbox de Zoho CRM (extensión de desarrollador). El resto de funciones Deluge está escrito pero sin ejecutar: lo validado y lo pendiente está en [Probado en la org](#probado-en-la-org).

## Probado en la org

Sandbox de Zoho CRM creado desde una cuenta de desarrollador (extensión en Sigma, centro de datos US). Datos ficticios.

| Pieza | Estado | Evidencia |
| --- | --- | --- |
| Campos de Leads, Contacts y Deals de [`modulos.md`](modulos.md) | Creados | — |
| Módulo custom `Cola_Revision_Carpetas` | Creado | — |
| Variable `ultimo_codigo_paciente` | Creada | — |
| Regla de workflow "Lead scoring clinica" (Leads, crear o editar) | Activa | [`01`](../docs/zoho/01-regla-workflow-lead-scoring.jpg) |
| `lead_scoring` lanzada desde la regla | Funciona: 94 caliente, 42 tibio, 16 frio, igual que `src/captacion_clinica.py` | [`03`](../docs/zoho/03-deluge-lead-scoring-94-caliente.jpg), [`05`](../docs/zoho/05-lead-94-caliente-campos.jpg), [`06`](../docs/zoho/06-workflow-ok-lead-42-tibio.jpg) |
| Tarea "Llamar a lead caliente" al pasar a caliente | Se crea ligada al lead | [`04`](../docs/zoho/04-lead-caliente-tarea-creada.jpg) |
| `convertir_lead_a_paciente`, `paciente_crear_carpeta_drive`, `resolver_cola_revision`, `vincular_ticket_desk`, `emparejar_lote_carpetas` | Sin ejecutar: necesitan conexiones OAuth (CRM, Drive, Desk) que autoriza el titular de la cuenta | — |

Lo que la org enseñó y no venía en la documentación:

1. **El parámetro Map de una función de workflow.** El editor lo nombra con la etiqueta singular del módulo traducida (`posible_cliente` con la org en español), pero la regla mapea el argumento como `lead`. Con ese desajuste el Map llega vacío y la función falla con "Value is empty and 'get' function cannot be applied" ([`02`](../docs/zoho/02-error-map-vacio-workflow.jpg)). Se arregla dejando el parámetro como `lead`.
2. **El ID del registro** viene en la clave `"Leads.ID"` del Map, no en `"id"`.
3. **Palabras reservadas en etiquetas de campo.** "Lead" y "Score" no se aceptan en la etiqueta: el campo se llama "Puntuacion" con nombre de API `Lead_Score`.
4. **Variables de organización en una extensión** llevan el prefijo del namespace (`clinicaejemplocrm__ultimo_codigo_paciente`). El nombre en `getOrgVariable` cambia según dónde se instale.
5. **Fases de Deals.** Renombrar una fase cambia solo el valor visible; el valor de API sigue siendo el del sistema.
6. **Centro de datos.** Las llamadas REST de las funciones usan `zohoapis.eu`; en una org de US el dominio es `zohoapis.com`.


## Qué hay aquí

| Pieza | Qué hace |
|---|---|
| [`modulos.md`](modulos.md) | Módulos, campos, relaciones y regla de privacidad |
| [`deluge/lead_scoring.dg`](deluge/lead_scoring.dg) | Al crear o editar un lead: score 0-100, área y temperatura. Si pasa a caliente, tarea para coordinación |
| [`deluge/paciente_crear_carpeta_drive.dg`](deluge/paciente_crear_carpeta_drive.dg) | Al crear un paciente: busca su carpeta en Drive por código; si existe la vincula, si no la crea. Idempotente |
| [`deluge/convertir_lead_a_paciente.dg`](deluge/convertir_lead_a_paciente.dg) | Botón: convierte lead en paciente y tratamiento, asigna `PAC-` correlativo y pide la carpeta |
| [`deluge/resolver_cola_revision.dg`](deluge/resolver_cola_revision.dg) | Botón en la cola de revisión: confirma el vínculo carpeta-paciente tras validar |
| [`deluge/vincular_ticket_desk.dg`](deluge/vincular_ticket_desk.dg) | Desde Desk: busca al paciente por email y devuelve su ID y su tratamiento activo |
| [`deluge/emparejar_lote_carpetas.dg`](deluge/emparejar_lote_carpetas.dg) | Programada: procesa carpetas de Drive por lotes con cursor |
| [`flow.md`](flow.md) | Cada workflow de n8n del repo, explicado en Zoho Flow |

```mermaid
flowchart LR
    F["Formulario<br/>web"] -->|alta de lead| L["Leads"]
    L -->|workflow| S["lead_scoring"]
    S -->|caliente| T["Tarea<br/>coordinación"]
    L -->|botón| C["convertir_lead_a_paciente"]
    C --> P["Pacientes<br/>PAC-00001"]
    C --> D["Tratamientos"]
    P -->|crear carpeta| G["Google Drive<br/>solo ID en CRM"]
    X["n8n / Python<br/>matching fuzzy"] -->|resultados| Q["Cola de revisión"]
    E["emparejar_lote_carpetas"] -->|altas nuevas| Q
    Q -->|botón| R["resolver_cola_revision"] --> P
    K["Zoho Desk<br/>ticket"] -->|email| V["vincular_ticket_desk"] --> P
```

## Cuándo Deluge y cuándo n8n o Zoho Flow

**Deluge, dentro de Zoho**, cuando la lógica pertenece a un registro o a una acción de persona:

- reglas sobre **un registro** al crearlo o editarlo (scoring de un lead);
- **botones** en la ficha (convertir, confirmar vínculo);
- funciones llamadas desde un workflow de CRM o de Desk;
- cálculos y validaciones que necesitan leer el registro y sus relacionados con poco código.

**n8n o Zoho Flow**, cuando hay que **orquestar entre sistemas** o mover volumen:

- encadenar varias apps (formulario, CRM, correo, mensajería, Drive);
- **lotes grandes**, como el matching fuzzy de las 3.200 carpetas;
- **reintentos**, esperas (el recordatorio a las 48 h) y manejo de errores por paso;
- lógica que conviene probar con tests fuera de Zoho (aquí, `src/` en Python).

Regla práctica de este repo: lo que decide algo sobre un registro vive en Deluge; lo que mueve datos entre sistemas o procesa miles de filas vive en n8n o Flow. El matching pesado se calcula fuera y Zoho solo **aplica resultados** y procesa altas nuevas.

## Límites a tener en cuenta

No se citan cifras aquí: cambian por edición y por fecha. **Consultar la documentación vigente de Zoho** para cada uno:

| Límite | Efecto en el diseño |
|---|---|
| Tiempo y número de ejecuciones de funciones Deluge | Una función hace poco y termina. Los trabajos largos se parten en lotes |
| Créditos diarios de API de CRM | Cada `getRecordById`, `searchRecords`, `updateRecord` o `invokeurl` a CRM consume. El emparejado hace varias llamadas por carpeta: medir en la cuenta antes de subir el tamaño de lote |
| Tamaño de página en búsquedas | `searchRecords` devuelve resultados por páginas. Las funciones piden páginas pequeñas y no asumen que todo cabe en una |
| Cuotas de la API de Drive y de la conexión | Lote pequeño por ejecución y reintento en la siguiente |
| Límites de Flow, Desk y de las funciones programadas según plan | Comprobar en el plan de la cuenta |

Cómo se diseña para ellos:

1. **Por lotes con cursor.** `emparejar_lote_carpetas` procesa un lote y guarda el `pageToken` de Drive en una variable de organización. La siguiente ejecución sigue ahí.
2. **Idempotencia.** Antes de escribir, cada función mira si ya está hecho. Reintentar un lote o relanzar una función no duplica carpetas ni registros.
3. **Escribir solo si algo cambió.** `lead_scoring` compara antes de actualizar para no provocar ediciones en cadena.
4. **Trabajo pesado fuera.** El fuzzy de 3.200 carpetas se corre en n8n o Python y se carga a la cola.

## Orden de montaje (cuenta de desarrollador gratuita)

Comprueba antes qué incluye la edición gratuita o de desarrollo vigente (CRM, funciones, Desk, Flow). Si falta alguna pieza, monta las demás y prueba esa con una prueba gratuita.

1. **Cuenta y centro de datos.** Crear la cuenta de desarrollador. Elegir el centro de datos de la UE y anotar el dominio (`zohoapis.eu`): las llamadas REST de las funciones lo usan. Zona horaria Madrid, moneda EUR.
2. **Módulos y campos.** Seguir [`modulos.md`](modulos.md): renombrar Contacts a Pacientes y Deals a Tratamientos, añadir campos, crear el módulo `Cola_Revision_Carpetas`, hacer opcional `Closing_Date` (y `Company` si se crean leads a mano).
3. **Variables de organización.** Crear las de `modulos.md`. Sembrar `clinica.ultimo_codigo_paciente` con el máximo de código existente.
4. **Carpeta padre en Drive.** Crear una carpeta de pruebas en una cuenta de Google de pruebas. Copiar su ID a `clinica.drive_parent_id`.
5. **Conexiones** (Setup > Developer Hub > Connections):
   - `gdrive_clinica`: Google Drive, con el alcance mínimo para leer y crear archivos.
   - `zoho_crm_conn`: Zoho CRM, con permiso sobre módulos (la usan la conversión por API y Desk).
   - Nombres exactos: son los que aparecen en el código.
6. **Funciones**, en este orden (las primeras no dependen de nadie):
   1. `paciente_crear_carpeta_drive` (la llama la conversión)
   2. `lead_scoring`
   3. `convertir_lead_a_paciente`
   4. `resolver_cola_revision`
   5. `vincular_ticket_desk`
   6. `emparejar_lote_carpetas`

   El editor de Zoho genera la firma de cada función. Pegar el cuerpo y ajustar la cabecera si difiere.
7. **Automatizaciones:**
   - Workflow en Leads, "Crear o editar", con campos disparadores `Motivo_Corto`, `Canal`, `Mutua`, `Email`, `Phone`, `Consentimiento_Salud` (no los que escribe la función). Acción: `lead_scoring`.
   - Workflow en Contacts, "Crear". Acción: `paciente_crear_carpeta_drive`.
   - Botón en Leads: `convertir_lead_a_paciente`.
   - Botón en Cola_Revision_Carpetas: `resolver_cola_revision`.
   - Programa: `emparejar_lote_carpetas`. Empezar con frecuencia baja.
8. **Datos sintéticos.** Importar pacientes y leads ficticios. Con más de 3.200 carpetas, cargarlas solo en Drive de pruebas y dejar el emparejado masivo para el paso 11.
9. **Pruebas manuales**, una por función:
   - crear un lead con "me operaron" y canal `derivacion_medico`: debe salir caliente y crear una tarea;
   - convertirlo: código `PAC-` correlativo y carpeta creada con solo el código;
   - repetir la conversión y relanzar la creación de carpeta: no debe duplicar;
   - carpeta ya existente con ese código: debe vincularla;
   - confirmar un vínculo en la cola con un paciente que ya tiene otra carpeta: debe rechazarlo.
10. **Desk.** Crear el campo de ticket `cf_crm_paciente_id` y el workflow "al crear ticket" que llama a `vincular_ticket_desk`. Probar con un ticket de un email conocido y con uno desconocido.
11. **Matching masivo fuera de Zoho.** Correr el matching fuzzy del repo sobre las carpetas y cargar los resultados en `Cola_Revision_Carpetas` por API (con `Candidato`, `Score` y `Franja`). Luego activar el programa de `emparejar_lote_carpetas`.
12. **Flow (opcional).** Montar los equivalentes de [`flow.md`](flow.md).

## Verificar primero en la cuenta real

Lo que más conviene comprobar, de más a menos probable que falle:

1. **Cabeceras y categorías de función** (`automation.`, `button.`, `schedule.`, `standalone.`): el editor genera la suya. Ya comprobado para `automation.` (ver punto 1 de "Probado en la org").
2. **`zoho.crm.getOrgVariable` / `setOrgVariable`** y el nombre exacto de API de cada variable (en una extensión lleva prefijo de namespace).
3. **Conversión de lead por API REST** (`/crm/v8/Leads/{id}/actions/convert`): cuerpo, campos obligatorios de Deals y forma del ID en la respuesta.
4. **Campo `$converted`** del lead en `getRecordById`.
5. **`invokeurl` con `detailed:true`** y el uso de `responseText.toMap()`.
6. ~~**Creación de Tareas** con `$se_module` y `What_Id`~~: comprobado, funciona.
7. **Criterios de `searchRecords`** con campos custom, casillas (`Resuelto:equals:false`) y lookups (`Contact_Name:equals:<id>`).
8. **`zoho.crm.searchRecords` desde Desk** con conexión como último parámetro.
9. **Si `updateRecord` desde una función dispara workflows** (afecta al paso 5 de `convertir_lead_a_paciente`).
10. **`toString` con zona horaria** y `list.sort(true)` en `emparejar_lote_carpetas`.
11. **`q` de Drive con `name contains`**: busca por prefijo de palabra; el código vuelve a filtrar el resultado.
12. **Caducidad del `pageToken` de Drive** entre ejecuciones y tamaño máximo de una variable de organización.
