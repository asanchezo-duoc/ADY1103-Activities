# Evaluación Final Transversal: Andys Motors frente a un incidente de Nivel 1

> Material de apoyo para la **Evaluación Final Transversal (EFT)** de ADY1103 - Monitoreo y
> Observabilidad. Continúa el caso **Andys Motors** de las evaluaciones parciales.
>
> Las **instrucciones oficiales y la pauta de evaluación** están en AVA. Este repositorio
> entrega los insumos que esas instrucciones mencionan: el **documento post-mortem**, el
> **script de simulación de errores** y la forma de usarlos.

## Índice

1. [El encargo en una página](#1-el-encargo-en-una-página)
2. [Insumos entregados](#2-insumos-entregados)
3. [Arquitectura objetivo](#3-arquitectura-objetivo)
4. [Paso a paso](#4-paso-a-paso)
5. [Simular el incidente](#5-simular-el-incidente)
6. [Telemetría disponible](#6-telemetría-disponible)
7. [Los tres dashboards](#7-los-tres-dashboards)
8. [Evidencias dinámicas (GIF o video)](#8-evidencias-dinámicas-gif-o-video)
9. [Checklist antes de entregar](#9-checklist-antes-de-entregar)
10. [Limpieza](#10-limpieza)

---

## 1. El encargo en una página

El sábado 14 de noviembre de 2026, durante su campaña más importante del semestre, Andys Motors
sufrió el incidente **INC-2026-1114**: durante casi cinco horas, cuatro fallas encadenadas
hicieron perder agendamientos, oportunidades comerciales y pagos. **Ninguna alerta se
disparó**: lo detectó una sucursal cuando los clientes llegaron con reservas que no existían.
El impacto directo superó los **CLP 154 millones**.

Lee completo el **[POST-MORTEM.md](./POST-MORTEM.md)** antes de empezar.

Asumes el rol de **Ingeniero de Observabilidad e Infraestructura**. Tu trabajo es diseñar,
implementar y defender el plan de mejora de la sección 9 del post-mortem, de modo que **si el
incidente se repite, se detecte en minutos y se pueda medir cuánto dinero se está perdiendo**.

Para demostrarlo, reproduces el incidente en el entorno del caso con el script entregado y
evidencias cómo tu solución lo detecta:

| Pieza | Qué demuestra |
|---|---|
| Prometheus + *exporters* + Grafana | Métricas de infraestructura, técnicas y de negocio con consultas PromQL |
| **Dashboard de Infraestructura** | El estado técnico de la plataforma, en lenguaje técnico |
| **Dashboard de Negocio** | Lo que el post-mortem no pudo ver: agendamientos, oportunidades y pagos, en lenguaje ejecutivo |
| **Dashboard de Costos y Pérdidas** | Cuánto se pierde en pesos mientras dura una falla, y cuánto cuesta observar |
| CloudWatch Logs + dashboard unificado | Los logs de las seis plataformas centralizados y consultables |
| Alarma de CloudWatch + Amazon SNS | Una métrica personalizada de negocio que avisa a soporte automáticamente |
| Etiquetado y proyección financiera | Quién paga cada recurso y por qué la inversión se justifica frente a las pérdidas |

---

## 2. Insumos entregados

| Insumo | Ubicación | Para qué |
|---|---|---|
| Documento post-mortem | [`POST-MORTEM.md`](./POST-MORTEM.md) | Línea de tiempo, impacto, SLO incumplidos, causa raíz, **parámetros económicos** y acciones correctivas |
| Script de simulación de errores | [`scripts/simular_incidente.py`](./scripts/simular_incidente.py) | Reproduce el incidente en el entorno del caso y genera una bitácora |
| Entorno de la plataforma | [`../demo`](../demo) | Las seis plataformas de Andys Motors, instrumentadas, con su base de datos y su balanceador |
| Manuales de despliegue | [`../manuales`](../manuales) | Cómo levantar el entorno en una o varias instancias EC2 |
| Generador de tráfico | [`../demo/scripts/generar_trafico.py`](../demo/scripts/generar_trafico.py) | Lo usa el script de simulación. No necesitas lanzarlo aparte |

---

## 3. Arquitectura objetivo

La forma más simple de cumplir el encargo es **una sola instancia EC2** con todo el entorno y tu
stack de monitoreo, más los servicios administrados de AWS:

```
                          EC2  (t3.medium · LabInstanceProfile)
                 +---------------------------------------------------------+
 Internet :80 -> |  HAProxy :80 :8404                                      |
                 |    web :8081  stock :8082  agenda :8083                 |
                 |    crm :8084  pagos :8085  gateway :8086   postgres     |
                 |         |  /metrics          |  /var/log/andysmotors/    |
                 |         v                    v                          |
                 |  Prometheus :9090 <-- node_exporter :9100               |
                 |         |                CloudWatch Agent ---------------+--> CloudWatch Logs
                 |         v                                               |      Filtros métricos
                 |  Grafana :3000  (Infraestructura · Negocio · Costos)    |      Métrica personalizada
                 +---------------------------------------------------------+      Alarma --> SNS --> correo
```

> **Tamaño de la instancia:** el entorno del caso son ocho contenedores. Con Prometheus,
> Grafana y node_exporter son once: usa `t3.medium` (4 GB de RAM). Con `t3.small` la
> instancia se queda sin memoria durante la simulación.

Puedes elegir otra arquitectura, por ejemplo con el monitoreo en una instancia aparte o con el
[Manual 2](../manuales/02-varios-servidores.md). Lo que sí debes hacer es **justificar tu elección**
en el README de tu repositorio y en la presentación.

---

## 4. Paso a paso

### 4.1 Levantar el entorno del caso

Sigue el [Manual 1: un solo servidor](../manuales/01-un-servidor.md) hasta el paso 8 (Verificar),
con estas diferencias:

- Tipo de instancia: `t3.medium`.
- En el grupo de seguridad, abre también los puertos de tu stack (por ejemplo, `3000` para
  Grafana y `9090` para Prometheus) **solo para tu IP**.

Si ya tienes el repositorio clonado de evaluaciones anteriores, actualízalo:

```bash
cd ~/ADY1103-Activities
git pull
cd Casos/AndysMotors/demo
docker build -t andys-motors:local ./app
docker compose --profile todo up -d
```

### 4.2 Stack Open Source: Prometheus, *exporters* y Grafana

Despliega Prometheus, Grafana y node_exporter en contenedores, como en la EP2 y las
actividades de la Unidad 2. Cada plataforma del caso expone sus métricas en `/metrics`:

| Objetivo (*target*) | Dirección desde la instancia | Qué aporta |
|---|---|---|
| Sitio web | `localhost:8081/metrics` | Métricas RED y de negocio del sitio público |
| Stock | `localhost:8082/metrics` | Consultas de stock y vehículos disponibles |
| Agenda | `localhost:8083/metrics` | **Agendamientos solicitados vs. confirmados** |
| CRM | `localhost:8084/metrics` | Clientes, oportunidades creadas vs. vinculadas |
| Pagos | `localhost:8085/metrics` | Pagos por resultado, monto transado, latencia del proveedor |
| Proveedor externo | `localhost:8086/metrics` | Autorizaciones por resultado |
| HAProxy | `localhost:8404/metrics` | La vista del balanceador |
| node_exporter | `localhost:9100/metrics` | CPU, memoria, disco y red de la instancia EC2 |

> Si Prometheus corre en un contenedor, `localhost` es **el propio contenedor**. Usa
> `network_mode: host`, la IP privada de la instancia o conecta Prometheus a la red de Docker
> del caso. Elegir y explicar esta decisión es parte del encargo.

Escribe tu `prometheus.yml` **comentado**, con un `job` por plataforma o uno con varias
`targets` y etiquetas que las distingan. Verifica en `Status > Targets` que todos estén `UP`
antes de simular el incidente.

### 4.3 Logs centralizados en CloudWatch

Instala el CloudWatch Agent en la instancia y envía los seis archivos de
`/var/log/andysmotors/` a un Log Group (por ejemplo, `/andysmotors/plataformas`), un Log Stream
por plataforma, como en la EP3. Define una **retención** para el Log Group: un grupo que nunca
expira es un hallazgo de costo.

### 4.4 Métrica personalizada de negocio y alarma

La alarma del post-mortem (acción AC-5) debe estar ligada a una **métrica personalizada** que
represente el negocio. Tienes dos caminos válidos:

| Camino | Cómo |
|---|---|
| Filtro métrico sobre los logs | Un filtro en el Log Group que convierta un evento (por ejemplo, `"agendamiento descartado sin persistir"`) en una métrica del namespace `AndysMotors` |
| Script de inyección | Un script propio que lea las métricas de negocio y las publique con `PutMetricData`, como en la EP4 (sin credenciales en el código) |

Luego crea la alarma, conéctala a un tópico de **Amazon SNS** con suscripción por correo y
**confirma la suscripción** antes de simular.

> Los filtros métricos solo cuentan los eventos que llegan **después** de crearlos. Créalos
> antes de lanzar la simulación.
>
> No uses el evento `"escenario de falla modificado"` como base de tus alarmas: es una señal de
> administración del laboratorio, no algo que exista en un incidente real.

### 4.5 Etiquetado

Etiqueta todos los recursos del caso (instancia, Log Group, tópico SNS, alarmas y dashboards)
con la taxonomía que diseñaste en la EP4, o una mejorada.

---

## 5. Simular el incidente

El script reproduce la línea de tiempo del post-mortem sobre el entorno del caso. Enciende y
apaga las fallas en el mismo orden, genera tráfico de horario comercial (con el aumento del
correo de las 10:30) y deja una **bitácora CSV** con la hora real de cada evento.

```bash
cd ~/ADY1103-Activities/Casos/AndysMotors/eft
export ANDYS_ADMIN_TOKEN=andys-lab        # el mismo valor del .env del entorno

# 1. Ver el plan, sin tocar nada
python3 scripts/simular_incidente.py --plan

# 2. Ejecutar el incidente completo (unos 62 minutos)
python3 scripts/simular_incidente.py
```

Déjalo corriendo en su propia terminal. Mientras avanza, observa tus dashboards.

| Opción | Uso |
|---|---|
| `--velocidad 12` | Versión corta de unos 31 minutos, para probar dashboards y alarmas. Con velocidades altas cada falla dura poco y algunas alarmas pueden no alcanzar a dispararse |
| `--url http://<IP>` | Si el balanceador no está en la misma máquina |
| `--sin-trafico` | Solo enciende y apaga fallas, si generas el tráfico por tu cuenta |
| `--salida evidencias/` | Carpeta donde dejar la bitácora y los logs del tráfico |

Para el despliegue en varios servidores, exporta las IP privadas de las plataformas antes de
ejecutarlo, igual que con `escenario.sh`:

```bash
export STOCK_ADDR=10.0.1.11 AGENDA_ADDR=10.0.1.12 CRM_ADDR=10.0.1.13
export PAGOS_ADDR=10.0.1.14 GATEWAY_ADDR=10.0.1.14
python3 scripts/simular_incidente.py --url http://<IP_PRIVADA_DEL_BORDE>
```

Si cortas con `Ctrl+C`, el script **apaga todas las fallas** antes de salir. Si algo quedó
encendido, usa `../demo/scripts/escenario.sh apagar-todo`.

### Línea de tiempo con la velocidad por defecto (x6)

| Minuto real | Hora del incidente | Evento |
|---|---|---|
| 0 | 09:00 | Inicio. Tráfico de horario comercial |
| 12 | 10:12 | `agenda_silenciosa` ON |
| 15 | 10:30 | Correo de la campaña: más tráfico |
| 21 | 11:05 | `db_lenta` ON |
| 27 | 11:40 | `gateway_lento` ON |
| 32 | 12:10 | `crm_huerfano` ON |
| 35 | 12:30 | `gateway_rechazos` ON |
| 43 | 13:20 | Hito: detección en el post-mortem (tu solución debería haber avisado mucho antes) |
| 48 | 13:50 | `db_lenta` OFF |
| 51 | 14:05 | `gateway_lento` OFF |
| 53 | 14:20 | `gateway_rechazos` OFF |
| 56 | 14:35 | `crm_huerfano` OFF |
| 58 | 14:50 | `agenda_silenciosa` OFF |
| 62 | 15:10 | Fin |

### La bitácora

Al terminar tendrás un archivo `bitacora_incidente_<fecha>.csv`:

```
hora_real_local,hora_real_utc,segundos_desde_inicio,hora_incidente,tipo,escenario,accion,descripcion,resultado
2026-12-09 19:12:00,2026-12-09T22:12:00Z,720,10:12,escenario,agenda_silenciosa,ON,Despliegue de Agenda 2.3.0: responde 201 sin guardar,agenda=ok
...
```

Úsala para responder, con datos, **cuánto tardó tu solución en detectar cada falla**
(hora de la alarma o del cambio en el dashboard menos la `hora_real_local` del evento) y
compararlo con las 3 h 08 min del post-mortem. Es tu mejor argumento en la defensa.

---

## 6. Telemetría disponible

Todas las métricas de las plataformas llevan la etiqueta `servicio` (`web`, `stock`, `agenda`,
`crm`, `pagos` o `gateway`).

### 6.1 Métricas técnicas (RED)

| Métrica | Tipo | Etiquetas | Uso típico |
|---|---|---|---|
| `http_requests_total` | Counter | `method`, `route`, `status_code` | Tasa de peticiones y de errores |
| `http_request_duration_seconds` | Histogram | `method`, `route`, `status_code` | Latencia p95 con `histogram_quantile` |
| `dependencia_request_duration_seconds` | Histogram | `destino`, `operacion`, `resultado` | Latencia de lo que **otra** plataforma o el proveedor tarda en responder |
| `process_*`, `nodejs_*` | Varios | — | CPU, memoria y *event loop* de cada proceso |

### 6.2 Métricas de negocio

| Plataforma | Métrica | Etiquetas | Qué cuenta |
|---|---|---|---|
| Sitio web | `visitas_agendadas_sitio_total` | `resultado` | Visitas que el sitio **cree** que se agendaron |
| Sitio web | `solicitudes_contacto_total` | `resultado` | Solicitudes de contacto |
| Stock | `consultas_stock_total` | `resultado`, `sucursal` | Consultas de stock |
| Stock | `vehiculos_disponibles` | `sucursal`, `condicion` | Inventario disponible (Gauge) |
| Agenda | `agendamientos_solicitados_total` | `sucursal` | Agendamientos que pidieron los clientes |
| Agenda | `agendamientos_confirmados_total` | `sucursal` | Agendamientos **realmente guardados** en la base de datos |
| CRM | `clientes_registrados_total` | `origen` | Clientes dados de alta |
| CRM | `oportunidades_creadas_total` | — | Oportunidades creadas |
| CRM | `oportunidades_vinculadas_total` | — | Oportunidades **asociadas a un cliente** |
| CRM | `ventas_cerradas_total`, `monto_vendido_clp_total` | `sucursal` | Ventas cerradas (el generador de tráfico no cierra ventas: pueden quedar en cero) |
| Pagos | `pagos_total` | `resultado` (`aprobado`, `rechazado`, `error`) | Pagos procesados |
| Pagos | `monto_transado_clp_total` | — | Monto aprobado en CLP |
| Proveedor | `autorizaciones_total` | `resultado` (`aprobado`, `rechazado`, `error_proveedor`) | Lo que respondió el proveedor externo |

### 6.3 Eventos de log

Cada línea es un JSON con `ts`, `nivel`, `servicio`, `mensaje` y, según el evento, `request_id`,
`ruta`, `status`, `duracion_ms`, `sucursal`, `cliente_nombre`, `oportunidad_id` o `destino`.

| `mensaje` | Nivel | Plataforma | Cuándo aparece |
|---|---|---|---|
| `peticion atendida` | info | todas | En cada petición, con `ruta`, `status` y `duracion_ms` |
| `agendamiento descartado sin persistir` | warn | agenda | Un agendamiento respondido con `201` que no se guardó |
| `oportunidad creada sin cliente asociado` | warn | crm | Una oportunidad sin dueño |
| `timeout llamando a una dependencia` | error | web, pagos | Una dependencia no respondió a tiempo |
| `error de red llamando a una dependencia` | error | web, pagos | Una dependencia no estaba disponible |
| `el proveedor externo devolvio un error` | error | gateway | Error interno del proveedor |
| `el pago no se pudo registrar en la base de datos` | error | pagos | El pago se procesó pero no quedó registrado |

---

## 7. Los tres dashboards

Las instrucciones oficiales piden, para **cada** dashboard: al menos 3 paneles con distintos tipos
de visualización, lenguaje adaptado a su audiencia, títulos claros con unidades y **umbrales con
colores** según los SLO.

| Dashboard | Audiencia | Pregunta que responde |
|---|---|---|
| **Infraestructura** | Equipo técnico | ¿Está sana la plataforma? ¿Qué componente o dependencia se degradó? |
| **Negocio** | Gerencia comercial | ¿Se están concretando los agendamientos, las oportunidades y los pagos? |
| **Costos y Pérdidas** | Gerencia general y finanzas | ¿Cuánto dinero estamos perdiendo ahora? ¿Cuánto cuesta evitarlo? |

### Señales que deberían reflejar los escenarios

Usa esta tabla para **validar** tus dashboards: si una falla está encendida y ningún panel cambia,
te falta un panel.

| Escenario | Señal técnica | Señal de negocio |
|---|---|---|
| `agenda_silenciosa` | Ninguna: `201`, rápido y sin errores | `agendamientos_confirmados_total` se queda plano mientras `agendamientos_solicitados_total` sigue subiendo |
| `db_lenta` | Sube la latencia de stock, agenda, CRM y pagos | Menos peticiones completadas por minuto |
| `gateway_lento` | Sube `dependencia_request_duration_seconds{destino="gateway-externo"}` y la latencia de pagos. La CPU no cambia | Menos pagos por minuto |
| `gateway_rechazos` | Más respuestas `402` en pagos | `pagos_total{resultado="rechazado"}` y `autorizaciones_total{resultado="rechazado"}` se disparan |
| `crm_huerfano` | Ninguna | `oportunidades_vinculadas_total` deja de seguir a `oportunidades_creadas_total` |

### Valorizar las pérdidas

El dashboard de Costos y Pérdidas debe traducir las métricas de negocio a pesos con los
**parámetros económicos de la sección 4.2 del post-mortem**. La idea, en palabras:

- Pérdida por agenda = agendamientos solicitados que no se confirmaron × CLP 279.720.
- Pérdida por CRM = oportunidades creadas que no quedaron vinculadas × CLP 186.480.
- Pérdida por pagos = pagos fallidos **por sobre la tasa normal de 4%** × la probabilidad de
  abandono × CLP 1.132.200.

Escribir esas expresiones en PromQL, y decidir con qué ventana de tiempo medirlas, es parte del
encargo. Junto a la pérdida, muestra el **costo de la observabilidad** (con el método de la EP4:
`AWS/Usage` y Metric Math, o tu proyección de AWS Pricing Calculator), para que la gerencia
compare ambos en la misma pantalla.

---

## 8. Evidencias dinámicas (GIF o video)

La presentación se hace **sin consola en vivo**: el Learner Lab se cierra solo y una sesión puede
caerse en medio de la defensa. Graba tus evidencias **mientras corre la simulación**.

- En Grafana, usa un rango de tiempo que cubra toda la simulación y refresco cada 5 o 10 s.
- Graba cada dashboard **antes, durante y después** de al menos una falla.
- Herramientas gratuitas: [ScreenToGif](https://www.screentogif.com/) (Windows),
  [Peek](https://github.com/phw/peek) (Linux), [Kap](https://getkap.co/) (macOS) u
  [OBS Studio](https://obsproject.com/) para video.
- Sube los GIF o videos a tu repositorio (por ejemplo, en `evidencias/`) y enlázalos desde el
  README. Si un video pesa más de lo que GitHub acepta, súbelo como enlace y deja el GIF en el
  repositorio.
- Guarda también la **bitácora CSV** y la captura del **correo de SNS** recibido.

---

## 9. Checklist antes de entregar

Revisa la lista completa de las instrucciones oficiales en AVA. Como mínimo:

- [ ] Repositorio **público** en GitHub, con el enlace probado desde una ventana privada.
- [ ] `README.md` con Introducción, Planteamiento del problema (incluyendo los SLA/SLO afectados
      según el post-mortem), Objetivos, Desarrollo de la solución, Conclusiones y la
      **Declaración de uso de IA** al inicio.
- [ ] `prometheus.yml` y demás archivos de configuración **comentados**, sin credenciales.
- [ ] Al menos 3 consultas PromQL orientadas a fallas de infraestructura, con evidencia.
- [ ] Dashboard unificado en CloudWatch a partir de los logs del incidente.
- [ ] Alarma sobre métrica personalizada, con captura en estado `ALARM` y del correo de SNS.
- [ ] Recursos etiquetados según tu taxonomía.
- [ ] Proyección financiera: costo de la observabilidad vs. pérdidas del post-mortem.
- [ ] GIF o video de los tres dashboards reaccionando al incidente.
- [ ] Bitácora de la simulación y tiempos de detección de tu solución.
- [ ] Presentación ejecutiva para una audiencia mixta (técnica y gerencial), de 10 a 15 minutos.

---

## 10. Limpieza

Cuando tengas todas las evidencias:

```bash
# Detener la simulación si sigue corriendo: Ctrl+C
cd ~/ADY1103-Activities/Casos/AndysMotors/demo
./scripts/escenario.sh apagar-todo
docker compose --profile todo down
```

Después elimina las alarmas y los dashboards de prueba, y **termina** la instancia EC2: el Learner
Lab cuenta también las instancias detenidas dentro de su tope.
