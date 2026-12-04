# Los mismos flujos en Zoho Flow

Cada workflow de n8n de este repo se puede montar en **Zoho Flow**. Aquí está el equivalente de cada uno: disparador, acciones y qué parte se resuelve con una función Deluge de [`deluge/`](deluge/). La idea es enseñar que la lógica es la misma en cualquiera de las dos herramientas.

> **Estado: diseño sin probar en una org real.** Zoho Flow cambia su catálogo de apps y de acciones con el tiempo. Antes de montar cada flujo, comprobar en la cuenta que la app existe y qué disparadores ofrece. Límites de ejecuciones y de pasos: consultar la documentación vigente del plan.

## Equivalencias de nodos

| n8n | Zoho Flow |
|---|---|
| Webhook | Disparador **Webhook** de Flow (URL propia) |
| Schedule Trigger ("cada hora") | Disparador **Programar** (Schedule) |
| Code (normalizar, puntuar) | Acción **Función personalizada** (Deluge). Aquí: `lead_scoring` o su lógica en una función de Flow |
| IF | **Decision** (condición) |
| Google Sheets / Zoho CRM (buscar, crear, actualizar) | Acciones de **Zoho CRM**: buscar, crear, actualizar registro |
| Wait (esperar) | **Delay** (retraso) |
| Telegram / Mailchimp | App equivalente del catálogo (Zoho Cliq, Zoho Campaigns, Zoho Mail o la propia app, si Flow la ofrece) |
| NoOp / log | Rama sin acción, o acción de registro |
| Error Trigger | Gestión de errores del flujo y notificación |

## 1. Captación de leads (`workflow_captacion*`)

Entrada de la web o de Podium. En n8n: webhook, normalizar, validar con consentimiento RGPD, deduplicar, clasificar área, puntuar, alta en CRM y reparto por temperatura.

| Paso | Zoho Flow |
|---|---|
| Disparador | **Webhook** de Flow recibe el JSON del formulario |
| Normalizar y validar | **Función personalizada** (Deluge): teléfono a `+34`, email válido, consentimiento. Si no valida, termina con motivo |
| Deduplicar | **Zoho CRM > Buscar registro** en Leads y Contacts por email y teléfono. Si existe, rama "duplicado" (sin alta) |
| Clasificar y puntuar | Se hace en CRM con el workflow de `lead_scoring`, o en una función de Flow con la misma lógica |
| Alta del lead | **Zoho CRM > Crear registro** en Leads con `Canal`, `Motivo_Corto`, `Mutua`, `Consentimiento_Salud` |
| Si es caliente | **Decision** sobre `Temperatura`: aviso a coordinación del área (Cliq o correo) y tarea de primera valoración |
| Si es tibio o frío | Alta en una secuencia de nurturing (Zoho Campaigns o la app de correo) |
| Respuesta al formulario | **Responder al webhook** con el texto según temperatura |

Variante sin Flow: solo con CRM, la regla de workflow de Leads llama a `lead_scoring` y crea la tarea; Flow solo recibe el webhook y da de alta.

## 2. Seguimiento a las 48 horas

En n8n: cada hora, lee los leads, filtra los que siguen en `nuevo` sin contacto desde hace 48 h o más y que no tienen aviso previo, y recuerda al equipo.

| Paso | Zoho Flow |
|---|---|
| Disparador | **Programar**: cada hora |
| Buscar leads | **Zoho CRM > Buscar registro** en Leads con estado "No contactado" y fecha de creación o de último contacto anterior a hace 48 h |
| Marcar el aviso | Campo `Seguimiento_Enviado` (casilla) para no repetir el recordatorio cada hora. Se rellena al avisar |
| Recordatorio | Aviso al equipo por Cliq o correo, o tarea en CRM |
| Ruta alternativa | Un **workflow de CRM con acción programada** ("48 horas después de crear, si sigue No contactado") evita el flujo programado y deja el recordatorio dentro de CRM |

Nota: la búsqueda por fechas devuelve resultados por páginas. En Flow, procesar cada página con un bucle y no asumir que todo cabe en una.

## 3. Tickets de soporte (`workflow_ticket*`)

En n8n: webhook, buscar paciente por email, clasificar tipo, prioridad y departamento, crear ticket en Desk (vinculado o "sin vincular").

| Paso | Zoho Flow |
|---|---|
| Disparador | **Zoho Desk > Ticket creado**, o webhook si el ticket entra por formulario propio |
| Vincular con el paciente | Función `vincular_ticket_desk` (por email). Devuelve `paciente_id` y tratamiento activo |
| Si hay ambigüedad | La función devuelve `ambiguo = true`: no se vincula, el ticket queda "sin vincular" para recepción |
| Clasificar | **Función personalizada**: tipo (queja, informe a mutua, factura, reprogramar) y prioridad por palabras clave |
| Departamento y prioridad | **Zoho Desk > Actualizar ticket**: departamento, prioridad y campo `cf_crm_paciente_id` |
| Aviso | Cliq o correo al departamento si la prioridad es alta |

El contenido del ticket se queda en Desk. Al CRM solo vuelve el ID del paciente, nunca el texto.

## 4. Emparejado de carpetas de Drive con pacientes

En n8n: ejecuta el matching fuzzy del repo (Python) sobre las carpetas y escribe los resultados en `Cola_Revision_Carpetas`.

| Paso | Zoho Flow |
|---|---|
| Disparador | **Programar** (diario o semanal) |
| Carpetas nuevas | **Google Drive > Buscar carpetas** creadas desde la última ejecución. Un lote por ejecución |
| Matching | Para las altas nuevas: la clave `PAC-00000` exacta se resuelve en una **función Deluge**. Para fuzzy completo: **Webhook saliente** a un servicio que corra el Python del repo y devuelva franja y score |
| Escritura | **Zoho CRM > Crear registro** en `Cola_Revision_Carpetas` |
| Revisión humana | El botón `resolver_cola_revision` de CRM; Flow no decide nada en revisión |

Aquí Flow tiene un límite natural: el fuzzy sobre miles de carpetas no se hace paso a paso dentro de Flow. Se corre fuera y Flow (o `emparejar_lote_carpetas`) solo aplica resultados. Ver [README](README.md).

## 5. Conversión de lead a paciente

No tiene equivalente en n8n: es una acción de persona. En Zoho es un **botón** que ejecuta `convertir_lead_a_paciente`. Flow puede añadir pasos posteriores:

| Paso | Zoho Flow |
|---|---|
| Disparador | **Zoho CRM > Registro actualizado** en Contacts cuando `Codigo_Paciente` pasa de vacío a informado |
| Acciones | Crear la carpeta con `paciente_crear_carpeta_drive` (o dejar que la llame el botón), enviar el correo de bienvenida al paciente |

Si se usa este disparador, no llamar a la función de carpeta desde el botón: el resultado sería el mismo, pero se ejecutaría dos veces.

## Cuándo elegir Flow y cuándo n8n

- **Flow**: todo el stack es Zoho, no quieres servidor propio y los pasos son estándar.
- **n8n**: mezcla de apps fuera de Zoho, lógica en código con tests (`src/` y `tests/` de este repo), control del alojamiento de los datos y lotes grandes.
- **Los dos a la vez** es válido: n8n para lo pesado y Flow para lo que ya vive en Zoho.
