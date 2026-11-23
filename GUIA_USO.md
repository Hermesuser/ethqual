# Manual de Usuario en Campo — `ethqual v0.3.0`

Esta guía describe paso a paso cómo operar **ethqual** (GUI nativa y CLI) para cualificar enlaces Ethernet entre dos notebooks (macOS Apple Silicon/Intel, Windows 11 o Linux).

---

## 1. Preparación de los Equipos

1. **Conexión física:** Conecta ambas notebooks mediante el cable UTP bajo prueba o a través de un switch no gestionado.
2. **Configuración IP (si no hay servidor DHCP):**
   - **Servidor:** IP estática `192.168.50.20`, máscara `255.255.255.0`.
   - **Cliente:** IP estática `192.168.50.10`, máscara `255.255.255.0`.
3. **Firewall:** Permite **ICMP** y **TCP 5000** (además de UDP `5001` si usas autodescubrimiento LAN).

---

## 2. Operación en Interfaz Gráfica (`python3 gui.py`)

### Paso A — Equipo Servidor
1. Abre la pestaña **Modo Servidor** (las interfaces/IPs activas se actualizan automáticamente; usa **Actualizar IPs** si conectas un adaptador USB-Ethernet después).
2. Pulsa **Iniciar Servidor** (arranca el receptor TCP concurrente y el Beacon de autodescubrimiento LAN).
3. Usa **Copiar IP** si necesitas compartir la IP manualmente.

### Paso B — Equipo Cliente
1. Abre **Modo Cliente**.
2. Completa **Proyecto**, **ID Toma** (ej. `P1-R1-01`), **Técnico** y selecciona un **Perfil**:
   - `1000BASE-T Oficina`: Prueba Gigabit bidireccional (umbral 800 Mbps).
   - `2.5GBASE-T Enlace`: 4 flujos paralelos + Full-Duplex (umbral 2000 Mbps).
   - `VoIP / Streaming`: Jitter UDP + barrido de tramas.
   - `Estrés Full-Duplex`: Carga simultánea TX/RX + barrido UDP.
3. Pulsa **Buscar LAN** para detectar automáticamente servidores en la red y selecciónalo en el desplegable **Servidores LAN** (o escribe la IP manualmente).
4. **Herramientas rápidas en rack:**
   - **Blink Puerto:** Hace parpadear el LED del puerto del switch a 1 Hz durante 8 s para identificar bocas sin etiquetar.
   - **Wiggle Test:** Inicia una gráfica en tiempo real mientras mueves los conectores RJ45; emite una alerta sonora (`beep`) y marca en rojo si ocurre cualquier micro-corte.
   - **Soak / DHCP:** Configura `Soak > 1` para pruebas de estabilidad prolongada en varias rondas (en GUI el intervalo entre rondas es fijo de `10 s`; en CLI puedes ajustarlo con `--soak-interval`, por defecto `60 s`), y marca `DHCP` si deseas escanear servidores DHCP duplicados en la red.
5. Pulsa **Iniciar Diagnóstico** (o `Ctrl+Return` / `Cmd+Return` en macOS; puedes abortar en cualquier momento con **Cancelar** o `Esc`).
6. Al finalizar:
   - El **Stepper de 5 fases** y el **Banner de Veredicto** muestran `APROBADO`, `ADVERTENCIA` o `FALLO`.
   - El panel inferior detalla errores y **Remediales Sugeridos** (causa probable + solución).
   - El **ID Toma** se auto-incrementa (`P1-R1-01` → `P1-R1-02`) y el lote se autoguarda en `~/.ethqual/last_session.jsonl` (usa **Ver Lote** para inspeccionar/eliminar tomas o **Deshacer última** para quitar la más reciente).
7. Exporta el entregable con **Exportar Reporte HTML** (imprimible a PDF, responsive, incluye LLDP y código de barras), **Etiquetas Patch Panel** (hoja HTML o CSV), **Exportar reporte.json** o **Exportar resumen.md**. Las preferencias y el tamaño de ventana se guardan en `~/.ethqual/prefs.json`.

---

## 3. Operación por Línea de Comandos (CLI)

Si instalaste el paquete con `pip install -e ".[gui]"`, puedes usar `ethqual-server` y `ethqual-client` en lugar de `python3 server.py` y `python3 client.py`:

```bash
# 1. Equipo Servidor (escucha en TCP 5000 + Beacon UDP 5001)
python3 server.py --port 5000

# 2. Descubrir servidores activos en LAN
python3 client.py --discover

# 3. Cualificación estándar con perfil y entregables de obra
python3 client.py --server 192.168.50.20 --project "Obra Norte" --cable-id "P1-R1-01" \
  --profile "1000BASE-T Oficina" --report-html reporte_obra.html --labels-csv etiquetas.csv

# 4. Soak Test prolongado (5 rondas cada 60 s) o Port Blink (10 s)
python3 client.py --server 192.168.50.20 --soak-rounds 5 --soak-interval 60 --summary-md resumen.md
python3 client.py --server 192.168.50.20 --blink 10
```

---

## 4. Interpretación de Veredictos y Remediales

| Veredicto | Significado | Acción Recomendada |
| :--- | :--- | :--- |
| **APROBADO** | Todos los umbrales cumplidos y cero errores NIC. | Toma lista para entrega. |
| **ADVERTENCIA** | Enlace funcional con degradación o ICMP filtrado. | **1000 → 100 Mbps:** revisar ponchado de pares `4-5` (azul) y `7-8` (marrón).<br>**Half-Duplex:** activar Autonegociación.<br>**ICMP bloqueado:** revisar firewall Windows. |
| **FALLO** | Host inaccesible, throughput bajo, pérdida UDP o corrupción. | Revisar IP/subred/firewall, usar adaptador USB 3.0/PCIe, desactivar *Energy Efficient Ethernet (EEE)* ante pérdida UDP. |
