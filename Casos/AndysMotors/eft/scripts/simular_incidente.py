#!/usr/bin/env python3
"""Reproduce el incidente INC-2026-1114 ("Sabado de agendas fantasma") sobre el
entorno de demostracion de Andys Motors.

Sigue la linea de tiempo del POST-MORTEM.md con el reloj acelerado: enciende y
apaga los escenarios de falla en el mismo orden y con las mismas distancias
entre si, mientras genera trafico de horario comercial. Al terminar deja una
bitacora CSV con la hora REAL de cada evento, para correlacionarla con lo que
muestren los dashboards, los logs y las alarmas.

Con la velocidad por defecto (x6), 1 minuto real equivale a 6 minutos del
incidente: la jornada de 09:00 a 15:10 se recorre en unos 62 minutos.

Solo usa la libreria estandar de Python 3: no requiere pip install.

Ejemplos
--------
    # Todo en un servidor (Manual 1), desde la carpeta eft/ del repositorio
    export ANDYS_ADMIN_TOKEN=andys-lab
    python3 scripts/simular_incidente.py

    # Ver el plan sin tocar nada
    python3 scripts/simular_incidente.py --plan

    # Version corta para probar los dashboards (unos 31 minutos)
    python3 scripts/simular_incidente.py --velocidad 12

    # Despliegue en varios servidores (Manual 2): IP privadas como en escenario.sh
    export STOCK_ADDR=10.0.1.11 AGENDA_ADDR=10.0.1.12 CRM_ADDR=10.0.1.13
    export PAGOS_ADDR=10.0.1.14 GATEWAY_ADDR=10.0.1.14
    python3 scripts/simular_incidente.py --url http://10.0.1.5

Si se corta con Ctrl+C, el script apaga todos los escenarios antes de salir.
"""

import argparse
import csv
import json
import os
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

# ---------------------------------------------------------------------------
# Linea de tiempo del post-mortem (hora del incidente, en minutos desde 00:00)
# ---------------------------------------------------------------------------
#
# tipo "escenario": enciende o apaga una falla del entorno.
# tipo "trafico":   lanza un segundo generador (el correo masivo de la campana).
# tipo "hito":      solo queda registrado en la bitacora (deteccion, declaracion).

INICIO = 9 * 60  # 09:00, apertura de las sucursales


def hm(texto: str) -> int:
    h, m = texto.split(":")
    return int(h) * 60 + int(m)


LINEA_DE_TIEMPO = [
    (hm("09:00"), "hito", None, None, "Abren las sucursales. Comienza la Feria de Usados Certificados"),
    (hm("10:12"), "escenario", "agenda_silenciosa", True, "Despliegue de Agenda 2.3.0: responde 201 sin guardar"),
    (hm("10:30"), "trafico", None, None, "Correo masivo de la campana: el trafico sube"),
    (hm("11:05"), "escenario", "db_lenta", True, "Reporte de Marketing sin indice en la BD primaria"),
    (hm("11:40"), "escenario", "gateway_lento", True, "El proveedor externo de pagos se satura"),
    (hm("12:10"), "escenario", "crm_huerfano", True, "Se desactiva la vinculacion cliente-oportunidad"),
    (hm("12:30"), "escenario", "gateway_rechazos", True, "El antifraude del proveedor rechaza ~45%"),
    (hm("12:45"), "hito", None, None, "Las cajas reportan pagos lentos. Ticket P3 sin escalar"),
    (hm("13:20"), "hito", None, None, "DETECCION: la sucursal Maipu reporta clientes sin agenda"),
    (hm("13:35"), "hito", None, None, "Se declara Nivel 1 y se abre la sala de crisis"),
    (hm("13:50"), "escenario", "db_lenta", False, "Se cancela el reporte de Marketing"),
    (hm("14:05"), "escenario", "gateway_lento", False, "El proveedor redistribuye su carga"),
    (hm("14:20"), "escenario", "gateway_rechazos", False, "El proveedor ajusta su regla antifraude"),
    (hm("14:35"), "escenario", "crm_huerfano", False, "Se reactiva la vinculacion del CRM"),
    (hm("14:50"), "escenario", "agenda_silenciosa", False, "Rollback de Agenda a 2.2.4"),
    (hm("15:10"), "hito", None, None, "Cierre del incidente"),
]

FIN = LINEA_DE_TIEMPO[-1][0]

# Escenario -> plataformas donde se aplica. Mismo criterio que demo/scripts/escenario.sh.
PLATAFORMAS = {
    "stock": ("STOCK_ADDR", "STOCK_PORT", 8082),
    "agenda": ("AGENDA_ADDR", "AGENDA_PORT", 8083),
    "crm": ("CRM_ADDR", "CRM_PORT", 8084),
    "pagos": ("PAGOS_ADDR", "PAGOS_PORT", 8085),
    "gateway": ("GATEWAY_ADDR", "GATEWAY_PORT", 8086),
}

DESTINOS_ESCENARIO = {
    "agenda_silenciosa": ["agenda"],
    "crm_huerfano": ["crm"],
    "stock_desactualizado": ["stock"],
    "gateway_lento": ["gateway"],
    "gateway_rechazos": ["gateway"],
    # db_lenta afecta a todas las plataformas que consultan la base de datos.
    "db_lenta": ["stock", "agenda", "crm", "pagos"],
}

detener = threading.Event()


def direccion(plataforma: str) -> str:
    var_addr, var_port, puerto = PLATAFORMAS[plataforma]
    return f"{os.environ.get(var_addr, 'localhost')}:{os.environ.get(var_port, puerto)}"


def hora_texto(minutos: float) -> str:
    minutos = int(round(minutos))
    return f"{minutos // 60:02d}:{minutos % 60:02d}"


# ---------------------------------------------------------------------------
# Llamadas al panel de fallas de cada plataforma
# ---------------------------------------------------------------------------

def admin(destino: str, token: str, cuerpo=None):
    """GET o POST a /admin/fallas. Devuelve (codigo_http, json_o_texto)."""
    datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
    req = urllib.request.Request(
        f"http://{destino}/admin/fallas",
        data=datos,
        method="POST" if datos else "GET",
    )
    req.add_header("X-Admin-Token", token)
    if datos:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode(errors="replace")
    except Exception as exc:  # sin conexion, timeout, DNS
        return 0, str(exc)


def aplicar(escenario: str, activo: bool, token: str) -> str:
    resultados = []
    for plataforma in DESTINOS_ESCENARIO[escenario]:
        destino = direccion(plataforma)
        codigo, respuesta = admin(destino, token, {"escenario": escenario, "activo": activo})
        ok = codigo == 200 and isinstance(respuesta, dict) and respuesta.get("ok")
        resultados.append(f"{plataforma}={'ok' if ok else f'ERROR {codigo}'}")
    return " ".join(resultados)


def apagar_todo(token: str) -> None:
    for escenario in DESTINOS_ESCENARIO:
        aplicar(escenario, False, token)


def sitio_responde(url: str, espera_max: float = 90.0):
    """Espera a que el sitio publico responda a traves de HAProxy.

    Justo despues de 'docker compose up', las plataformas ya estan healthy pero
    HAProxy necesita un par de chequeos (unos 10 s) para marcarlas UP, y mientras
    tanto responde 503. Por eso se reintenta en vez de fallar al primer intento.
    """
    limite = time.monotonic() + espera_max
    aviso = False
    while True:
        try:
            with urllib.request.urlopen(f"{url}/health", timeout=5) as resp:
                return True, f"HTTP {resp.status}"
        except Exception as exc:
            ultimo = str(exc)
        if time.monotonic() >= limite or detener.is_set():
            return False, f"SIN RESPUESTA ({ultimo})"
        if not aviso:
            print(f"   sitio publico  {url:<28} aun no responde ({ultimo}). Reintentando hasta {espera_max:.0f} s...")
            aviso = True
        time.sleep(3)


def verificar(url: str, token: str) -> bool:
    """Antes de empezar: el sitio responde y el token sirve en cada plataforma."""
    print(" Verificando el entorno...")

    ok_sitio, detalle = sitio_responde(url)
    print(f"   sitio publico  {url:<28} {detalle}")
    todo_ok = ok_sitio

    for plataforma in PLATAFORMAS:
        destino = direccion(plataforma)
        codigo, _ = admin(destino, token)
        if codigo == 200:
            estado = "ok"
        elif codigo == 401:
            estado = "TOKEN INVALIDO: usa el mismo ANDYS_ADMIN_TOKEN del .env"
        else:
            estado = f"SIN RESPUESTA ({codigo})"
        print(f"   {plataforma:<14} {destino:<28} {estado}")
        todo_ok = todo_ok and codigo == 200
    return todo_ok


# ---------------------------------------------------------------------------
# Bitacora
# ---------------------------------------------------------------------------

class Bitacora:
    COLUMNAS = ["hora_real_local", "hora_real_utc", "segundos_desde_inicio",
                "hora_incidente", "tipo", "escenario", "accion", "descripcion", "resultado"]

    def __init__(self, ruta: Path):
        self.ruta = ruta
        self.archivo = open(ruta, "w", newline="", encoding="utf-8")
        self.escritor = csv.writer(self.archivo)
        self.escritor.writerow(self.COLUMNAS)
        self.inicio = time.monotonic()

    def marca(self):
        """Momento de un evento, tomado ANTES de aplicarlo."""
        return datetime.now().astimezone(), time.monotonic() - self.inicio

    def registrar(self, hora_incidente, tipo, escenario, accion, descripcion, resultado="",
                  momento=None):
        ahora, segundos = momento or self.marca()
        fila = [
            ahora.strftime("%Y-%m-%d %H:%M:%S"),
            ahora.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            f"{segundos:.0f}",
            hora_texto(hora_incidente),
            tipo, escenario or "", accion or "", descripcion, resultado,
        ]
        self.escritor.writerow(fila)
        self.archivo.flush()
        print(f"  {fila[0][11:]}  [{fila[3]}]  {tipo:<9} {(escenario or ''):<18} "
              f"{(accion or ''):<4} {descripcion}" + (f"  -> {resultado}" if resultado else ""))

    def cerrar(self):
        self.archivo.close()


# ---------------------------------------------------------------------------
# Generadores de trafico (demo/scripts/generar_trafico.py)
# ---------------------------------------------------------------------------

def lanzar_trafico(generador: Path, url: str, hora_inicio_min: float, velocidad: float,
                   duracion_s: float, rps_peak: float, log: Path):
    """Lanza un generador en segundo plano, con el reloj alineado al incidente."""
    comando = [
        sys.executable, str(generador),
        "--url", url,
        "--hora-inicio", f"{hora_inicio_min / 60:.3f}",
        "--factor", f"{velocidad:g}",
        "--duracion", f"{max(int(duracion_s), 1)}",
        "--rps-peak", f"{rps_peak:g}",
    ]
    salida = open(log, "w", encoding="utf-8")
    proceso = subprocess.Popen(comando, stdout=salida, stderr=subprocess.STDOUT)
    return proceso, salida


# ---------------------------------------------------------------------------
# Programa principal
# ---------------------------------------------------------------------------

def imprimir_plan(velocidad: float) -> None:
    print(f" Plan del incidente (velocidad x{velocidad:g}: 1 min real = {velocidad:g} min del incidente)")
    print()
    print(f"   {'real':>7}  {'incidente':>9}  {'tipo':<9} {'escenario':<18} accion")
    for minuto, tipo, escenario, activo, descripcion in LINEA_DE_TIEMPO:
        real = (minuto - INICIO) / velocidad
        accion = "" if activo is None else ("ON" if activo else "OFF")
        print(f"   {real:5.1f}min  {hora_texto(minuto):>9}  {tipo:<9} {(escenario or ''):<18} "
              f"{accion:<4} {descripcion}")
    print()
    print(f" Duracion total: {(FIN - INICIO) / velocidad:.1f} minutos reales")


def main() -> int:
    # Salida linea a linea aunque se redirija a un archivo (nohup, tee): sin
    # esto Python acumula el texto y no se ve el avance hasta el final.
    sys.stdout.reconfigure(line_buffering=True)
    raiz_caso = Path(__file__).resolve().parents[2]  # Casos/AndysMotors
    parser = argparse.ArgumentParser(
        description="Reproduce el incidente INC-2026-1114 de Andys Motors.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--url", default="http://localhost",
                        help="Entrada publica (HAProxy). Default: http://localhost")
    parser.add_argument("--velocidad", type=float, default=6.0,
                        help="Minutos del incidente por cada minuto real. Default: 6 (~62 min)")
    parser.add_argument("--rps-peak", type=float, default=6.0,
                        help="Peticiones/s del trafico base en horario comercial. Default: 6")
    parser.add_argument("--rps-campana", type=float, default=9.0,
                        help="Peticiones/s ADICIONALES desde el correo de las 10:30. Default: 9")
    parser.add_argument("--token", default=os.environ.get("ANDYS_ADMIN_TOKEN", "andys-lab"),
                        help="Token del panel de fallas. Default: $ANDYS_ADMIN_TOKEN o andys-lab")
    parser.add_argument("--generador", type=Path,
                        default=raiz_caso / "demo" / "scripts" / "generar_trafico.py",
                        help="Ruta a generar_trafico.py del entorno del caso")
    parser.add_argument("--sin-trafico", action="store_true",
                        help="Solo enciende y apaga fallas (si generas el trafico por tu cuenta)")
    parser.add_argument("--salida", type=Path, default=Path("."),
                        help="Carpeta para la bitacora y los logs del trafico. Default: actual")
    parser.add_argument("--plan", action="store_true",
                        help="Muestra la linea de tiempo y sale sin tocar el entorno")
    parser.add_argument("--omitir-verificacion", action="store_true",
                        help="No verifica el entorno antes de empezar")
    args = parser.parse_args()

    if args.velocidad <= 0:
        parser.error("--velocidad debe ser mayor que 0")

    print("=" * 72)
    print(" INC-2026-1114 - Sabado de agendas fantasma - Andys Motors")
    print("=" * 72)
    imprimir_plan(args.velocidad)
    if args.plan:
        return 0
    print("=" * 72)

    url = args.url.rstrip("/")
    if not args.sin_trafico and not args.generador.is_file():
        print(f" ERROR: no se encontro el generador de trafico en {args.generador}")
        print(" Usa --generador <ruta> o --sin-trafico.")
        return 1

    if not args.omitir_verificacion and not verificar(url, args.token):
        print("\n El entorno no esta listo. Revisa el Manual 1 o 2 del caso y vuelve a intentar.")
        return 1

    args.salida.mkdir(parents=True, exist_ok=True)
    marca = datetime.now().strftime("%Y%m%d-%H%M%S")
    bitacora = Bitacora(args.salida / f"bitacora_incidente_{marca}.csv")
    procesos = []

    def salir(*_):
        detener.set()

    signal.signal(signal.SIGINT, salir)
    signal.signal(signal.SIGTERM, salir)

    print(" Partiendo desde un entorno limpio (todos los escenarios apagados).")
    apagar_todo(args.token)
    print(f" Bitacora: {bitacora.ruta}")
    print(" Corta con Ctrl+C en cualquier momento: se apagan todas las fallas.\n")

    duracion_total = (FIN - INICIO) / args.velocidad * 60
    inicio = time.monotonic()

    if not args.sin_trafico:
        log = args.salida / f"trafico_base_{marca}.log"
        procesos.append(lanzar_trafico(args.generador, url, INICIO, args.velocidad,
                                       duracion_total, args.rps_peak, log))
        print(f" Trafico base lanzado ({args.rps_peak:g} req/s en peak). Log: {log}\n")

    try:
        for minuto, tipo, escenario, activo, descripcion in LINEA_DE_TIEMPO:
            objetivo = (minuto - INICIO) / args.velocidad * 60
            while not detener.is_set() and time.monotonic() - inicio < objetivo:
                time.sleep(0.5)
            if detener.is_set():
                break

            momento = bitacora.marca()
            if tipo == "escenario":
                resultado = aplicar(escenario, activo, args.token)
                bitacora.registrar(minuto, tipo, escenario, "ON" if activo else "OFF",
                                   descripcion, resultado, momento)
            elif tipo == "trafico":
                resultado = "sin trafico (--sin-trafico)"
                if not args.sin_trafico and args.rps_campana > 0:
                    log = args.salida / f"trafico_campana_{marca}.log"
                    restante = duracion_total - (time.monotonic() - inicio)
                    procesos.append(lanzar_trafico(args.generador, url, minuto, args.velocidad,
                                                   restante, args.rps_campana, log))
                    resultado = f"+{args.rps_campana:g} req/s. Log: {log.name}"
                bitacora.registrar(minuto, tipo, None, None, descripcion, resultado, momento)
            else:
                bitacora.registrar(minuto, tipo, None, None, descripcion, momento=momento)
    finally:
        interrumpido = detener.is_set()
        print("\n Apagando todos los escenarios...")
        apagar_todo(args.token)
        if interrumpido:
            transcurrido = INICIO + (time.monotonic() - inicio) / 60 * args.velocidad
            bitacora.registrar(transcurrido, "hito", None, None,
                               "Simulacion interrumpida con Ctrl+C. Fallas apagadas")
        for proceso, salida in procesos:
            if proceso.poll() is None:
                # SIGINT deja que el generador imprima su resumen. En Windows no
                # existe para subprocesos, asi que se termina directamente.
                try:
                    proceso.send_signal(signal.SIGINT)
                except (ValueError, OSError):
                    proceso.terminate()
                try:
                    proceso.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proceso.kill()
            salida.close()
        bitacora.cerrar()

    print("=" * 72)
    print(" Simulacion terminada." if not interrumpido else " Simulacion interrumpida.")
    print(f" Bitacora: {bitacora.ruta}")
    print(" Usa la hora_real_local de la bitacora para ubicar cada falla en tus")
    print(" dashboards, logs y alarmas.")
    print("=" * 72)
    return 0


if __name__ == "__main__":
    sys.exit(main())
