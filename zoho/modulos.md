# Módulos de Zoho CRM

Definición de módulos y campos para la **Clínica Ejemplo de Rehabilitación** (ficticia, España). Todos los datos son sintéticos. Los nombres de API (columna "API") son los que usan las funciones de `deluge/`: si los cambias en Zoho, cámbialos también en el código.

## Regla de privacidad

> El CRM guarda **solo el ID de la carpeta de Drive**. El contenido clínico (informes, pruebas, evolución) se queda en Drive.

Son datos de salud: categoría especial del RGPD (art. 9). Consecuencias de diseño:

- `Drive_Folder_ID` es un identificador opaco. No lleva nombre del paciente.
- Las carpetas nuevas se llaman solo con el código (`PAC-00001`).
- `Motivo_Corto` es un resumen de pocas palabras que escribe quien capta el lead. No es historia clínica. Limitar la longitud del campo.
- Sin `Consentimiento_Salud` marcado: `lead_scoring` no analiza el texto del motivo y `convertir_lead_a_paciente` no convierte.
- Las tareas y notas que generan las funciones no copian el motivo: solo score y canal.
- `Cola_Revision_Carpetas` guarda nombres de carpeta (pueden llevar nombre de paciente). Dar acceso solo al perfil de coordinación y vaciar los registros resueltos cada cierto tiempo.
- Revisar permisos por perfil y registrar quién accede (auditoría de Zoho) antes de usar datos reales. Con datos reales hace falta además contrato de encargado de tratamiento con Zoho y con Google, y evaluar dónde residen los datos.

## Mapa de relaciones

```mermaid
erDiagram
    LEADS ||--o| CONTACTS : "se convierte en"
    LEADS ||--o| DEALS : "se convierte en"
    CONTACTS ||--o{ DEALS : "tiene tratamientos"
    CONTACTS ||--o{ COLA_REVISION_CARPETAS : "es candidato de"
    CONTACTS }o--|| DRIVE_CARPETA : "Drive_Folder_ID"
    COLA_REVISION_CARPETAS }o--|| DRIVE_CARPETA : "Folder_ID"
    DESK_TICKET }o--o| CONTACTS : "vincular_ticket_desk"
```

| Módulo | Nombre en pantalla | Papel |
|---|---|---|
| Leads | Leads | Consulta entrante, con score y temperatura |
| Contacts | Pacientes | Persona atendida, con código y carpeta |
| Deals | Tratamientos | Un episodio de tratamiento por paciente |
| Cola_Revision_Carpetas (custom) | Cola de revisión de carpetas | Carpetas de Drive sin pareja clara |

## Leads

| Campo | API | Tipo | Notas |
|---|---|---|---|
| Puntuacion | `Lead_Score` | Número (0-100) | Lo escribe `lead_scoring`. La etiqueta no puede contener "Lead" ni "Score" (palabras reservadas); el nombre de API sí |
| Área de terapia | `Area_Terapia` | Lista | `pediatrica`, `neurologica`, `suelo_pelvico`, `respiratoria`, `traumatologia_deportiva`, `general` |
| Temperatura | `Temperatura` | Lista | `caliente` (>= 70), `tibio` (40-69), `frio` (< 40) |
| Canal | `Canal` | Lista | `derivacion_medico`, `mutua`, `google_ads`, `instagram`, `web`, `otro` |
| Motivo corto | `Motivo_Corto` | Texto de una línea, longitud máxima limitada | Resumen breve, no historia clínica |
| Mutua | `Mutua` | Texto | Mutua o aseguradora informada; vacío si no hay. Si está vacía, el scoring mira `Company` (el workflow n8n guarda ahí la mutua, o "Particular") |
| Área solicitada | `Area_Solicitada` | Lista (mismos valores que `Area_Terapia`) | Opcional: la que eligió la persona en el formulario. Solo se usa si el motivo no da pistas |
| Consentimiento de salud | `Consentimiento_Salud` | Casilla | Obligatoria para tratar el motivo |
| Seguimiento enviado | `Seguimiento_Enviado` | Casilla | Evita repetir el recordatorio de 48 h (ver `flow.md`) |

Ajustes de diseño de página: `Company` es obligatorio en Leads por defecto. El workflow n8n lo rellena con la mutua o con "Particular", así que puede quedarse; si se crean leads a mano, hacerlo opcional. El motivo puede llegar en `Description` (como hoy en n8n) o en `Motivo_Corto`: el scoring lee primero `Motivo_Corto`.

## Contacts = Pacientes

Renombrar el módulo a "Pacientes" (Setup > Personalización > Módulos).

| Campo | API | Tipo | Notas |
|---|---|---|---|
| Código de paciente | `Codigo_Paciente` | Texto, único | Formato `PAC-00001`. Marcar "sin duplicados". Alternativa: campo **Autonúmero** con prefijo `PAC-` y 5 dígitos; si se usa, `convertir_lead_a_paciente` ya no necesita el paso del código correlativo |
| ID de carpeta de Drive | `Drive_Folder_ID` | Texto | Solo el ID. Vacío = sin carpeta. Sin duplicados |
| Estado del paciente | `Estado_Paciente` | Lista | `activo`, `alta` |
| Consentimiento de salud | `Consentimiento_Salud` | Casilla | Se copia desde el lead |

`Email` (estándar) se usa para vincular tickets de Desk.

## Deals = Tratamientos

Renombrar el módulo a "Tratamientos". El nombre de API sigue siendo `Deals`.

| Campo | API | Tipo | Notas |
|---|---|---|---|
| Nombre | `Deal_Name` | Texto | Ej. "Tratamiento neurologica" |
| Paciente | `Contact_Name` | Lookup a Contacts | Estándar; hacerlo obligatorio |
| Etapa | `Stage` | Lista | `Activo`, `En_Pausa`, `Alta`, `Cerrado`. Con "Alta" o "Cerrado" deja de contar como tratamiento activo |
| Área de terapia | `Area_Terapia` | Lista | Mismos valores que en Leads |
| Sesiones autorizadas | `Sesiones_Autorizadas` | Número | Las que cubre la mutua o el plan |
| Sesiones realizadas | `Sesiones_Realizadas` | Número | |
| Mutua | `Mutua` | Texto | |
| Fecha de cierre | `Closing_Date` | Fecha | Estándar y obligatoria por defecto; hacerla opcional o rellenarla (la conversión la rellena) |

Mapeo de conversión (Setup > Lead Conversion Mapping): `Area_Terapia` y `Mutua` de Leads a Deals, `Consentimiento_Salud` de Leads a Contacts. La función los escribe también de forma explícita, así que el mapeo es una segunda red, no la única.

## Cola_Revision_Carpetas (módulo custom)

Carpetas de Drive que no se pudieron vincular solas. Una persona decide con el botón `resolver_cola_revision`.

Crear en Setup > Personalización > Módulos > Nuevo módulo custom. El campo principal (`Name`) hace de nombre de carpeta.

| Campo | API | Tipo | Notas |
|---|---|---|---|
| Nombre de carpeta | `Name` | Texto (campo principal) | Nombre tal como está en Drive |
| ID de carpeta | `Folder_ID` | Texto, único | ID de Drive |
| Candidato | `Candidato` | Lookup a Contacts | Paciente propuesto; la persona revisora puede cambiarlo |
| Score | `Score` | Decimal (0 a 1) | Similitud del matching externo |
| Franja | `Franja` | Lista | `pendiente`, `vincular` (>= 0.92), `revision` (0.80 a 0.92), `sin_pareja` (< 0.80) |
| Motivo | `Motivo` | Texto | Por qué está aquí (duplicado, empate, sin clave...) |
| Nombre normalizado | `Nombre_Normalizado` | Texto | Minúsculas, sin tildes, tokens ordenados |
| Resuelto | `Resuelto` | Casilla | Se marca al confirmar o aplicar |
| Resuelto por | `Resuelto_Por` | Texto | Usuario, o `automatico` |
| Fecha de resolución | `Fecha_Resolucion` | Fecha | |

Reglas de matching que reflejan estas franjas:

- Clave `PAC-00001` exacta en el nombre de carpeta: se vincula directamente, sin pasar por la cola (salvo conflicto).
- Similitud >= 0.92: franja `vincular`; `emparejar_lote_carpetas` la aplica.
- 0.80 a 0.92: franja `revision`; la decide una persona.
- Menos de 0.80: franja `sin_pareja`.
- Duplicados o empates: siempre `revision`.

## Otros elementos de la configuración

**Variables de organización** (Setup > Variables; los nombres exactos de API los muestra la propia pantalla, ajustar en el código):

| Variable | Uso |
|---|---|
| `clinica.drive_parent_id` | ID de la carpeta padre de pacientes en Drive |
| `clinica.ultimo_codigo_paciente` | Último número de código usado (sembrar con el máximo existente) |
| `clinica.coordinacion_user_id` | Usuario que recibe las tareas de leads calientes |
| `clinica.cursor_drive`, `clinica.inicio_ciclo`, `clinica.ultima_marca` | Cursor del emparejado por lotes |

**Conexiones** (Setup > Developer Hub > Connections): `gdrive_clinica` (Google Drive) y `zoho_crm_conn` (Zoho CRM por API). Ver [README](README.md).

**Campos en Desk:** un campo personalizado de ticket (`cf_crm_paciente_id`) para guardar el ID que devuelve `vincular_ticket_desk`.
