# Post-Mortem INC-2026-1114: "Sábado de agendas fantasma"

> Documento ficticio creado con fines académicos para la **Evaluación Final Transversal** de
> ADY1103 - Monitoreo y Observabilidad. Continúa el caso **Andys Motors** trabajado en las
> evaluaciones parciales 1 a 4.

| Campo | Valor |
|---|---|
| Identificador | INC-2026-1114 |
| Severidad | **Nivel 1 (crítico)**: impacto directo en ventas, en varias sucursales, durante el horario comercial |
| Fecha | Sábado 14 de noviembre de 2026 |
| Ventana de impacto | 10:12 a 14:50 (hora de Chile continental) |
| Detección | 13:20, por un **reclamo de una sucursal**, no por una alerta |
| Declaración de Nivel 1 | 13:35 |
| Cierre | 15:10 |
| Plataformas afectadas | Agenda, CRM, Pagos, base de datos central (RDS) y el proveedor externo de pagos |
| Formato | *Blameless*: se analizan sistemas y decisiones, no personas |
| Estado | Cerrado. **Acciones correctivas pendientes** (sección 9) |

---

## 1. Resumen ejecutivo

El sábado 14 de noviembre Andys Motors realizó la **Feria de Usados Certificados**, su campaña
comercial más importante del semestre. Durante casi cinco horas de la jornada de mayor tráfico
del año, cuatro fallas se encadenaron sin que ninguna alerta se disparara:

1. Un despliegue de la plataforma de **Agenda** dejó de guardar los agendamientos, pero siguió
   respondiendo `201 Created` a cada cliente. Los clientes recibieron su confirmación y llegaron
   a sucursales que no los esperaban.
2. Una consulta de exportación de Marketing, sin índice, **degradó la base de datos central**
   y agregó latencia a todas las plataformas.
3. El **proveedor externo de pagos** se volvió lento y luego empezó a rechazar casi la mitad de
   las autorizaciones.
4. Para aliviar la base de datos se desactivó un proceso del **CRM** y las oportunidades
   comerciales quedaron sin cliente asociado: los vendedores "no veían" a sus clientes.

Durante todo el incidente los paneles de Amazon CloudWatch se mantuvieron en verde: la CPU de
las instancias EC2 no superó el 46%, los *health checks* respondieron `200` y el balanceador
no registró caídas. **El incidente lo detectó la sucursal Maipú**, cuando nueve clientes
llegaron con su confirmación en el teléfono y no figuraban en el sistema.

**Impacto económico directo estimado: CLP 154.843.440** (≈ USD 163.000), sin contar el daño
reputacional.

---

## 2. Contexto

### 2.1 La empresa y su plataforma

Andys Motors comercializa vehículos nuevos y usados en cinco sucursales (Santiago Centro,
Providencia, Maipú, Concepción y Viña del Mar). Su sitio web no vende: permite consultar el
catálogo, solicitar contacto y **agendar visitas**. La venta la cierra un ejecutivo en el
**CRM**, y la reserva o el pie se cobra en la **plataforma de Pagos**, que autoriza cada
transacción con un **proveedor externo**.

```
Cliente --> HAProxy --> Sitio web --> Stock
                                  --> Agenda  --\
                                  --> CRM     ---+--> Base de datos central (RDS)
Caja    --> HAProxy --> Pagos ------------------/
                          \--> Proveedor externo de pagos
```

### 2.2 Estado de la observabilidad al momento del incidente

| Capacidad | Estado el 14 de noviembre |
|---|---|
| Métricas de infraestructura (CPU, red, disco de EC2 y RDS) | Sí, en CloudWatch, con las métricas por defecto |
| Alarmas | Solo `CPUUtilization > 80%` en EC2 y RDS |
| Métricas de negocio (agendamientos, oportunidades, pagos) | **Expuestas por las aplicaciones en `/metrics`, pero nadie las recolectaba** |
| Logs de aplicación | Archivos JSON en cada servidor (`/var/log/andysmotors/`). **Sin centralizar** |
| Dashboards | Ninguno orientado al negocio |
| Visibilidad de costos de la observabilidad | Ninguna |

Los trabajos de consultoría de las evaluaciones parciales (niveles de servicio, stack Open
Source, logs en CloudWatch y auditoría FinOps) **se aprobaron, pero su implementación en
producción seguía pendiente** al momento del incidente.

### 2.3 Niveles de servicio de referencia

Estos son los niveles de servicio corporativos que Andys Motors adoptó a partir de la
Evaluación Parcial 1. Cada estudiante debe contrastarlos con los que definió en su propia EP1.

| SLI | Definición | SLO (horario comercial 09:00-19:00) | SLA comprometido |
|---|---|---|---|
| Disponibilidad técnica | Respuestas no-5xx / respuestas totales | ≥ 99,5% | ≥ 99,0% |
| Latencia | p95 del tiempo de respuesta por plataforma | ≤ 2 s | ≤ 3 s |
| Éxito de negocio | Agendamientos confirmados en BD / agendamientos solicitados | ≥ 99% | ≥ 98% |

---

## 3. Línea de tiempo

Todas las horas son de Chile continental. Las marcas **[E]** corresponden a un escenario de
falla que el script `simular_incidente.py` reproduce en el entorno del caso.

| Hora | Evento |
|---|---|
| 09:00 | Abren las sucursales. Comienza la Feria de Usados Certificados |
| 10:12 | **[E] `agenda_silenciosa` ON.** Se despliega la versión 2.3.0 de Agenda, que introduce persistencia asíncrona. Un *feature flag* queda encendido sin el proceso que escribe en la base de datos. La API sigue respondiendo `201` en ~30 ms |
| 10:30 | Marketing envía el correo masivo de la campaña. El tráfico del sitio sube ~2,5 veces |
| 11:05 | **[E] `db_lenta` ON.** Marketing lanza en la base de datos **primaria** un reporte de *leads* de la campaña, sin índice. Cada consulta de las plataformas suma entre 300 y 900 ms |
| 11:40 | **[E] `gateway_lento` ON.** El proveedor externo de pagos, saturado por la temporada, pasa de ~250 ms a entre 3 y 8 s por autorización |
| 12:10 | **[E] `crm_huerfano` ON.** Para "aliviar" la base de datos, se desactiva el proceso que vincula cada oportunidad con su cliente. Las oportunidades se siguen creando, pero sin dueño |
| 12:30 | **[E] `gateway_rechazos` ON.** El antifraude del proveedor reacciona al volumen y empieza a rechazar cerca del 45% de las autorizaciones (lo normal es 4%) |
| 12:45 | Las cajas reportan "pagos lentos". Se abre un ticket P3 atribuido al proveedor. No se escala |
| 13:20 | **Detección.** La sucursal Maipú reporta 9 clientes con confirmación de visita que no aparecen en la agenda. Providencia y Viña del Mar reportan lo mismo minutos después |
| 13:35 | **Se declara Nivel 1** y se abre la sala de crisis (11 personas) |
| 13:50 | **[E] `db_lenta` OFF.** Se cancela el reporte de Marketing. La latencia de la base de datos se normaliza |
| 14:05 | **[E] `gateway_lento` OFF.** El proveedor confirma la saturación y redistribuye su carga |
| 14:20 | **[E] `gateway_rechazos` OFF.** El proveedor ajusta su regla antifraude |
| 14:35 | **[E] `crm_huerfano` OFF.** Se reactiva la vinculación cliente-oportunidad |
| 14:50 | **[E] `agenda_silenciosa` OFF.** *Rollback* de Agenda a la versión 2.2.4. Los agendamientos vuelven a persistirse |
| 15:10 | Se cierra el incidente y comienza el recontacto de clientes |

### Indicadores de respuesta

| Indicador | Valor |
|---|---|
| **MTTD** (tiempo hasta detectar), desde la primera falla (10:12) | **3 h 08 min** |
| **MTTA** (tiempo hasta reconocer y declarar Nivel 1) | 15 min |
| **MTTR** (tiempo hasta restablecer el servicio), desde 10:12 | **4 h 38 min** |
| Alertas automáticas disparadas | **0** |

---

## 4. Impacto

### 4.1 Impacto operativo

| Plataforma | Síntoma | Ventana | Volumen afectado |
|---|---|---|---|
| Agenda | Agendamientos confirmados al cliente pero no guardados | 10:12 - 14:50 | **486 agendamientos** |
| CRM | Oportunidades creadas sin cliente asociado | 12:10 - 14:35 | **163 oportunidades** |
| Pagos | Autorizaciones lentas, rechazadas o con error | 11:40 - 14:20 | **229 de 412 pagos fallidos** (55,6%) |
| Todas (vía RDS) | Latencia agregada de 300 a 900 ms por consulta | 11:05 - 13:50 | Transversal |

Agendamientos perdidos por sucursal:

| Sucursal | Agendamientos perdidos |
|---|---|
| Santiago Centro | 131 |
| Providencia | 112 |
| Maipú | 97 |
| Viña del Mar | 81 |
| Concepción | 65 |
| **Total** | **486** |

### 4.2 Parámetros económicos del negocio

Estos parámetros los entregó la Gerencia Comercial y son la base para valorizar las pérdidas.
**Deben usarse en el dashboard de Costos y Pérdidas.**

| Parámetro | Valor |
|---|---|
| Ticket promedio de una venta | CLP 14.800.000 |
| Margen bruto por venta | 9% → **CLP 1.332.000** |
| Conversión agendamiento → venta | 21% |
| Conversión oportunidad en CRM → venta | 14% |
| Conversión reserva pagada → venta | 85% |
| Tasa normal de rechazo de pagos | 4% |
| Tipo de cambio de referencia | 1 USD = CLP 950 |

**Valor esperado de cada evento perdido** (margen × conversión):

| Evento | Cálculo | Valor esperado |
|---|---|---|
| 1 agendamiento no guardado | 1.332.000 × 0,21 | **CLP 279.720** |
| 1 oportunidad sin cliente | 1.332.000 × 0,14 | **CLP 186.480** |
| 1 reserva que no se pudo pagar | 1.332.000 × 0,85 | **CLP 1.132.200** |

### 4.3 Impacto económico

| Concepto | Cálculo | CLP |
|---|---|---|
| Agendamientos perdidos definitivamente | 486 perdidos − 214 recuperados por recontacto = 272 × 279.720 | 76.083.840 |
| Oportunidades nunca recontactadas | 163 huérfanas, 40% sin recontacto = 65 × 186.480 | 12.121.200 |
| Reservas perdidas por pagos fallidos | 229 fallidos − 16 esperables (4%) = 213 en exceso; 22% abandonó = 47 × 1.132.200 | 53.213.400 |
| **Subtotal de ventas perdidas** | | **141.418.440** |
| Horas extra de la sala de crisis | 11 personas × 3 h × CLP 25.000 | 825.000 |
| Campaña de recontacto (call center externo) | | 1.900.000 |
| Compensación a clientes recontactados | 214 × bono de CLP 50.000 | 10.700.000 |
| **Subtotal de costos operativos** | | **13.425.000** |
| **Impacto directo total** | | **CLP 154.843.440** (≈ USD 162.993) |

> Estas cifras no incluyen el **daño
> reputacional**: en las 48 horas siguientes, el perfil de Google de Andys Motors recibió 38
> reseñas de una estrella que mencionan "llegué a mi hora y no tenían mi reserva".

### 4.4 Cumplimiento de los niveles de servicio (ventana 10:00 - 15:00)

| SLI | SLO | Observado | Resultado |
|---|---|---|---|
| Disponibilidad técnica (todas las plataformas) | ≥ 99,5% | 98,6% (Pagos: 85,9%) | Incumplido |
| Latencia p95 - Sitio web | ≤ 2 s | 1,9 s | Al límite |
| Latencia p95 - Pagos | ≤ 2 s | 7,4 s | Incumplido |
| Éxito de negocio - Agenda | ≥ 99% | **0%** entre 10:12 y 14:50 | Incumplido |

El presupuesto de error mensual de los tres SLO se **consumió completo en un solo día**. Por
política interna se congelaron los despliegues hasta fin de mes.

---

## 5. Por qué no lo vimos

Este es el hallazgo central del post-mortem. Todos los componentes estaban "sanos" desde el
punto de vista de la infraestructura:

| Lo que mirábamos | Lo que mostraba | Lo que realmente pasaba |
|---|---|---|
| CPU de EC2 | Máximo 46% | La carga no era el problema |
| CPU de RDS | Máximo 71%, sin alarma | La base de datos estaba lenta por una consulta, no por CPU |
| *Health checks* `/health` | `200 OK` en las seis plataformas | `/health` dice que el **proceso** vive, no que el **negocio** funcione |
| Balanceador HAProxy | Todos los *backends* en verde | Agenda respondía `201` sin guardar nada |
| Contador de visitas agendadas del sitio web | Normal, incluso al alza | El sitio cuenta como éxito cualquier `201` de Agenda |
| Logs JSON de Agenda | Cientos de `"agendamiento descartado sin persistir"` | Nadie los leía: estaban en un archivo local |

Las señales existían. La métrica `agendamientos_confirmados_total` se quedó **plana** desde
las 10:12 mientras `agendamientos_solicitados_total` seguía subiendo. Los logs registraban cada
agendamiento descartado con su sucursal. El proveedor de pagos tenía su propia métrica de
latencia (`dependencia_request_duration_seconds`). **Nada de eso se recolectaba, graficaba ni
alertaba.**

---

## 6. Análisis de causa raíz (5 porqués)

**Problema:** 486 clientes recibieron una confirmación de visita que no existía.

1. ¿Por qué? Porque Agenda respondió `201` sin escribir en la base de datos.
2. ¿Por qué? Porque la versión 2.3.0 activó la persistencia asíncrona sin el proceso que
   consume la cola.
3. ¿Por qué pasó a producción? Porque las pruebas validaban el código de respuesta HTTP y no
   que el registro existiera en la base de datos.
4. ¿Por qué no se detectó en minutos? Porque no había ninguna métrica ni alarma de negocio
   que comparara "solicitados" con "confirmados".
5. ¿Por qué no existía? Porque la observabilidad de Andys Motors se diseñó desde la
   infraestructura (CPU, memoria, disponibilidad del proceso) y no desde los resultados del
   negocio.

**Causa raíz:** ausencia de observabilidad orientada al negocio. Las fallas técnicas (despliegue
defectuoso, consulta sin índice, proveedor degradado) eran inevitables. **Que duraran casi cinco
horas, no.**

### Factores contribuyentes

- Despliegue en horario comercial, en el día de mayor tráfico del semestre.
- Reportes analíticos ejecutados contra la base de datos **primaria** y no contra una réplica.
- Una medida de mitigación (desactivar la vinculación del CRM) aplicada sin evaluar su impacto
  en el negocio.
- Dependencia de un proveedor externo sin medición propia de su latencia ni de su tasa de
  rechazo.
- Logs útiles, pero dispersos en archivos locales de cada servidor.
- Ningún dashboard que tradujera la falla a pesos perdidos, lo que retrasó la escalada:
  durante una hora, el ticket de pagos se trató como un problema menor (P3).

---

## 7. Lo que funcionó

- Las aplicaciones ya emitían métricas de negocio y logs estructurados con `request_id`, lo que
  permitió reconstruir esta línea de tiempo después del incidente.
- Una vez declarado el Nivel 1, las cinco mitigaciones se aplicaron en 75 minutos.
- El recontacto recuperó el 44% de los agendamientos perdidos (214 de 486).

## 8. Lo que no funcionó

- Cero alertas automáticas en 4 h 38 min de degradación.
- La primera señal la dio un cliente en el mesón de una sucursal.
- Nadie podía responder, en tiempo real, "¿cuánto dinero estamos perdiendo por minuto?".

---

## 9. Acciones correctivas

La Gerencia de Tecnología encarga al **Ingeniero de Observabilidad e Infraestructura** un plan de
mejora integral que implemente las acciones técnicas de esta tabla. **Este plan es el encargo de
la Evaluación Final Transversal.**

| ID | Acción | Prioridad | Responsable |
|---|---|---|---|
| AC-1 | **Dashboard de Infraestructura**: Prometheus con *exporters* sobre la instancia EC2 (CPU, memoria, disco, red) y métricas RED por plataforma (tasa, errores, latencia p95), con umbrales por color según los SLO | Alta | Ingeniero de Observabilidad |
| AC-2 | **Dashboard de Negocio**: agendamientos solicitados vs. confirmados, oportunidades vinculadas vs. creadas, pagos por resultado y monto transado, en lenguaje ejecutivo | Crítica | Ingeniero de Observabilidad |
| AC-3 | **Dashboard de Costos y Pérdidas**: pérdida estimada en CLP en tiempo real, usando los parámetros de la sección 4.2, junto al costo de la plataforma de observabilidad | Alta | Ingeniero de Observabilidad |
| AC-4 | **Centralizar los logs** de las seis plataformas en CloudWatch Logs y construir un dashboard unificado del incidente | Alta | Ingeniero de Observabilidad |
| AC-5 | **Alarma de negocio**: alarma en CloudWatch sobre una métrica personalizada (por ejemplo, agendamientos descartados) con notificación automática a soporte vía Amazon SNS | Crítica | Ingeniero de Observabilidad |
| AC-6 | **Etiquetado FinOps** de todos los recursos de observabilidad para atribuir su costo | Media | Ingeniero de Observabilidad |
| AC-7 | **Proyección financiera**: costo anual de la observabilidad propuesta vs. pérdidas evitables, para justificar la inversión ante la gerencia | Alta | Ingeniero de Observabilidad |
| AC-8 | Prohibir despliegues en días de campaña | Media | Gerencia de Tecnología |
| AC-9 | Mover los reportes analíticos a una réplica de lectura de RDS | Media | Equipo de Datos |
| AC-10 | Pruebas de despliegue que verifiquen la persistencia en la base de datos, no solo el código HTTP | Alta | Equipo de Desarrollo |

> Las acciones AC-8 a AC-10 son de proceso y de desarrollo. Se mencionan para completar el
> análisis, pero **no** forman parte del encargo técnico de la evaluación.

---

## 10. Reproducción del incidente

El incidente se puede reproducir completo en el entorno de demostración del caso con el script
[`scripts/simular_incidente.py`](./scripts/simular_incidente.py). El script sigue esta misma
línea de tiempo con el reloj acelerado (por defecto 1 minuto real equivale a 6 minutos del
incidente, así que la jornada de 09:00 a 15:10 dura unos 62 minutos) y deja una **bitácora** con la hora real de cada evento, para correlacionarla con lo
que muestren los dashboards y las alarmas. Las instrucciones están en el [README](./README.md).

> Los volúmenes que genere la simulación serán menores que los de este documento, porque el
> generador de tráfico produce unas pocas peticiones por segundo. **El patrón es el mismo**:
> las cifras del post-mortem sirven para la proyección financiera, y las de la simulación para
> demostrar que los dashboards y las alarmas detectan cada falla.
