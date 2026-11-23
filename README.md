# ethqual v0.3.0 — Cualificación y Diagnóstico de Enlaces Ethernet

Herramienta CLI y GUI nativa multiplataforma (macOS Apple Silicon/Intel, Windows 11 y Linux) en Python 3.10+ para cualificar enlaces Ethernet punto a punto entre dos notebooks estándar sin hardware certificador dedicado.

> **Alcance técnico:** `ethqual` cualifica el enlace Ethernet activo (capas 1/2/4: negociación PHY, throughput TCP multi-flujo/Full-Duplex, pérdida/jitter UDP, integridad de datos y telemetría NIC). **No sustituye** a un certificador físico RF (ej. Fluke DSX-5000/8000) para medición de NEXT, FEXT, atenuación en dB o resistencia DC bajo ANSI/TIA-568.2-D.

---

## Características Principales

- **Arquitectura Cliente / Servidor concurrente:** Canal de control TCP con framing binario (`!I` + JSON), soporte multi-sesión (`Semaphore(4)`) y sockets efímeros puros para tráfico de datos.
- **Autodescubrimiento Zero-Config en LAN:** Detección automática de servidores activos (`--discover` / botón `Buscar LAN` asíncrono) mediante sondas UDP en puerto `5001`.
- **Port Blink (`--blink` / botón `Blink Puerto`):** Envía ráfagas 1 Hz para hacer parpadear el LED del puerto físico en el switch y localizar tomas sin etiquetar.
- **Wiggle Test en vivo (GUI):** Gráfica temporal en tiempo real con alerta sonora (`beep`) ante micro-cortes mientras se mueven los conectores RJ45.
- **Pruebas de Carga Avanzadas:**
  - Flujos TCP paralelos (`--streams N`), prueba reversa (`--reverse`) y **Full-Duplex simultáneo** (`--full-duplex`).
  - Integridad / BER en capa de aplicación (`CRC32` + patrón determinista).
  - **UDP Jitter (RFC 3550)** y **Barrido UDP por tamaño de trama y PPS (estilo RFC 2544)** (`--udp-sweep`).
- **Telemetría NIC y AutoTest:** Lectura diferencial de contadores (`errin`, `errout`, `dropin`, `dropout`, `rx_crc_errors` en Linux), Gateway (con selección por menor métrica en Windows), DNS, detección de conflicto IP/doble DHCP (`--check-dhcp`), `ethtool --cable-test` y descubrimiento pasivo **LLDP** (`lldpctl`/`networkctl`) en Linux.
- **Modo Soak Test:** Pruebas periódicas de estabilidad prolongada (`--soak-rounds`, `--soak-interval`) con resumen de tendencia y cancelación completa en todas las fases.
- **GUI Responsive, Lotes y Etiquetas:** Interfaz PySide6 adaptable (`FlowLayout`, atajos `Ctrl+Enter`/`Esc`, persistencia en `~/.ethqual/prefs.json`), perfiles preconfigurados (`1000BASE-T Oficina`, `2.5GBASE-T Enlace`, `VoIP / Streaming`, `Estrés Full-Duplex`), autoguardado de lote (`~/.ethqual/last_session.jsonl`) con diálogo **Ver Lote** y **Deshacer última**, remediales accionables, reporte HTML imprimible responsive con códigos de barras Code-39 SVG y exportación de etiquetas para patch panel (`--labels-csv` / HTML).

---

## Estructura del Proyecto

```text
ethqual/
├── .github/workflows/
│   ├── ci.yml                # Tests unitarios en push y pull_request (Linux/macOS/Windows)
│   └── build-native.yml      # Compilación de instaladores nativos y GitHub Releases
├── packaging/
│   ├── macos/build_dmg.sh    # Empaquetador DMG para macOS
│   ├── linux/build_deb.sh    # Empaquetador DEB para Linux
│   └── windows/ethqual.iss   # Instalador Inno Setup para Windows
├── ethqual/
│   ├── assets/               # Iconos oficiales (.svg, .png, .icns, .ico)
│   ├── cli/
│   │   ├── client.py         # CLI Cliente (`ethqual-client`)
│   │   └── server.py         # CLI Servidor (`ethqual-server`)
│   ├── core/
│   │   ├── protocol.py       # Framing binario/JSON, cabeceras BER y UDP
│   │   ├── metrics.py        # Telemetría NIC, ICMP, ARP y análisis PHY
│   │   ├── autotest.py       # Gateway, DNS, ARP/DHCP y ethtool --cable-test (Linux)
│   │   ├── lldp.py           # Descubrimiento pasivo LLDP (Linux)
│   │   ├── discovery.py      # Beacon LAN UDP y Port Blink
│   │   ├── wiggle.py         # Protocolo cliente Wiggle Test (sin dependencias Qt)
│   │   ├── remediation.py    # Motor de causas probables y acciones correctivas
│   │   ├── reports.py        # Generador de reportes HTML/Markdown y etiquetas CSV/HTML
│   │   ├── engine.py         # Orquestador cliente y perfiles
│   │   └── server_engine.py  # Servidor concurrente multi-flujo / Full-Duplex / Wiggle
│   └── gui/
│       ├── app.py            # Ventana principal PySide6 (`ethqual-gui`)
│       ├── styles.py         # Hoja de estilos QSS, paleta de veredictos y guía embebida
│       ├── storage.py        # Persistencia local (`prefs.json`, `last_session.jsonl`)
│       ├── widgets.py        # `FlowLayout`, `WiggleSparkline` y diálogos auxiliares
│       └── workers.py        # Hilos `QThread` (Diagnóstico, Servidor, Blink, Wiggle, LAN)
├── tests/
│   └── test_ethqual.py       # Suite de pruebas unitarias
├── client.py                 # Punto de entrada CLI Cliente
├── server.py                 # Punto de entrada CLI Servidor
├── gui.py                    # Punto de entrada GUI
├── GUIA_USO.md               # Manual de usuario en campo
├── CHANGELOG.md              # Historial de versiones
├── AGENTS.md                 # Reglas de ingeniería multiplataforma
├── pyproject.toml            # Empaquetado e instalación
└── requirements.txt          # Dependencias base
```

---

## Instalación

```bash
python3 -m venv .venv
source .venv/bin/activate  # En Windows: .venv\Scripts\activate
pip install -r requirements.txt
# Para interfaz gráfica nativa:
pip install PySide6

# Alternativamente, instalar como paquete editable con comandos CLI/GUI:
pip install -e ".[gui]"
# Expone: ethqual-server, ethqual-client y ethqual-gui
```

---

## Uso Rápido

### Interfaz Gráfica (Recomendado en campo)
```bash
python3 gui.py
# o, si se instaló el paquete: ethqual-gui
```

### Línea de Comandos (CLI)
1. **Servidor (equipo pasivo):**
   ```bash
   python3 server.py --port 5000
   ```
2. **Descubrir servidores en LAN:**
   ```bash
   python3 client.py --discover
   ```
3. **Ejecutar cualificación con perfil y reporte HTML:**
   ```bash
   python3 client.py --server 192.168.50.20 --project "Edificio Central" --cable-id "P2-R1-04" --profile "1000BASE-T Oficina" --report-html reporte_obra.html
   ```
4. **Cualificación máxima (Full-Duplex + Barrido UDP):**
   ```bash
   python3 client.py --server 192.168.50.20 --streams 4 --full-duplex --udp-sweep --summary-md resumen.md
   ```

---

## Pruebas y Empaquetado

```bash
# Pruebas unitarias
python3 -m unittest discover -s tests -v

# Empaquetado Wheel (universal para macOS, Windows 11 y Linux)
pip wheel --no-deps --no-build-isolation -w dist .

# Compilación de ejecutable nativo local (PyInstaller):
# macOS:
pyinstaller --windowed --name ethqual --icon ethqual/assets/icon.icns --add-data "ethqual/assets/icon.png:ethqual/assets" gui.py
# Windows (PowerShell/CMD — separador ';' e icono .ico):
pyinstaller --windowed --onefile --name ethqual --icon ethqual/assets/icon.ico --add-data "ethqual/assets/icon.png;ethqual/assets" gui.py
# Linux:
pyinstaller --onefile --name ethqual --icon ethqual/assets/icon.png --add-data "ethqual/assets/icon.png:ethqual/assets" gui.py
```

### Compilación multiplataforma (macOS Intel, macOS ARM64, Windows 11 y Linux)
PyInstaller no realiza *cross-compilation* entre sistemas operativos. El workflow [`.github/workflows/build-native.yml`](.github/workflows/build-native.yml) compila automáticamente los 4 instaladores nativos (`.dmg`, `.exe`, `.deb`) leyendo la versión desde `ethqual/__init__.py` al publicar un tag `v*` (por ejemplo `git push origin v0.3.0`) o mediante ejecución manual (`workflow_dispatch`) en GitHub Actions.

Consulta el manual completo de operación en [GUIA_USO.md](GUIA_USO.md) y el historial de versiones en [CHANGELOG.md](CHANGELOG.md).
