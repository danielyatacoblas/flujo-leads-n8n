# Clínica Ejemplo y el stack Zoho

Mapa entre lo que suele pedir un puesto de Zoho y la pieza del repo que lo demuestra. Todo es una réplica con **datos sintéticos** de flujos de un CRM de clínicas (código privado).

> **Estado honesto:** las funciones Deluge están escritas y los flujos de n8n y su lógica Python tienen tests (116 en verde). La validación en una org de desarrollador de Zoho está **pendiente**. Zoho Analytics y Marketing Automation aparecen como diseño o placeholder, no como piezas montadas.

## Requisito del puesto → pieza del repo

| Requisito | Qué hay en el repo | Dónde |
| --- | --- | --- |
| **Zoho CRM y Deluge** | Módulos y campos a medida (Leads, Pacientes, Tratamientos, `Cola_Revision_Carpetas`). Seis funciones: scoring de leads, convertir lead a paciente con código `PAC-` correlativo, carpeta de paciente, resolver cola de revisión, vincular ticket y emparejado por lotes con cursor | [`zoho/modulos.md`](../zoho/modulos.md), [`zoho/deluge/`](../zoho/deluge/) |
| **Drive con miles de carpetas** | 3.200 carpetas de historia clínica emparejadas con 3.000 pacientes sin renombrar ninguna: 2.337 vincular, 554 revisión, 309 sin pareja, 0 vínculos erróneos frente a la verdad de terreno. El CRM guarda solo el `Drive_Folder_ID` | [`src/emparejar_carpetas.py`](../src/emparejar_carpetas.py), [`workflows/src/emparejar_carpetas.js`](../workflows/src/emparejar_carpetas.js) |
| **Zoho Desk** | Webhook que busca al paciente por email, clasifica tipo, prioridad y departamento y crea el ticket vinculado o "sin vincular". Desde Desk, la función `vincular_ticket_desk` devuelve el ID del paciente | [`zoho/deluge/vincular_ticket_desk.dg`](../zoho/deluge/vincular_ticket_desk.dg), [`zoho/flow.md`](../zoho/flow.md) |
| **Captación, scoring y seguimiento** (Marketing Automation, Campaigns) | Landing, webhook, validación con consentimiento, deduplicado, score 0-100 con desglose, aviso a coordinación, nurturing por temperatura y recordatorio a las 48 h. La inscripción a Campaigns o Marketing Automation es un nodo placeholder | [`src/captacion_clinica.py`](../src/captacion_clinica.py), [`formulario_clinica/`](../formulario_clinica/) |
| **Zoho Flow, APIs y Analytics** | Cada workflow de n8n tiene su equivalente en Flow. Llamadas a las APIs de CRM, Drive y Desk desde n8n y `invokeurl` en Deluge, con lotes y cursor por los límites. Analytics: propuesta de paneles (leads por temperatura, cola de revisión, tickets por departamento), sin montar | [`zoho/flow.md`](../zoho/flow.md), [`zoho/README.md`](../zoho/README.md) |

## Cómo se traslada a un despacho jurídico

El patrón es el mismo; cambian los nombres y un matiz de privacidad.

- **Pacientes pasan a ser clientes** y **tratamientos pasan a ser expedientes**. El código `PAC-00001` pasa a ser, por ejemplo, `EXP-00001` por expediente, y la carpeta de Drive cuelga del cliente o del expediente.
- **El emparejado de carpetas** sirve igual para un archivo histórico escrito a mano: clave fuerte (número de expediente), nombre normalizado, y revisión humana para duplicados, empates y apellidos incompletos.
- **El área de terapia** se convierte en área jurídica (civil, laboral, familia, mercantil) y la mutua en origen del cliente (derivación de otro despacho, aseguradora, particular).
- **El scoring** cambia sus reglas: urgencia por plazos procesales, tipo de asunto y datos completos. El desglose explicable se mantiene.
- **Los tickets de Desk** se vinculan al cliente y al expediente activo; el departamento pasa a ser facturación, documentación o el abogado responsable.
- **Privacidad:** en vez del art. 9 del RGPD por datos de salud, pesan el secreto profesional y el deber de confidencialidad. La regla de diseño es la misma: el CRM guarda solo el ID de la carpeta y el contenido del expediente se queda en Drive, con sus permisos.
