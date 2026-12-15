# IntegraOps Setup

[Versión estable: v1.7.19](https://github.com/JesrigPineda/integraops-imac-toolkit/releases/latest)

Asistente gráfico en español para diagnosticar y preparar iMac Intel con Ubuntu LTS 22.04, 24.04 o 26.04 y Linux Mint 21.x o 22.x basado en Ubuntu, incluido Linux Mint 22.3 Cinnamon de 64 bits.

## Instalación

1. [Descarga el instalador de la última versión (.deb)](https://github.com/JesrigPineda/integraops-imac-toolkit/releases/latest/download/integraops-setup_all.deb).
2. Abre el archivo con doble clic y elige **Instalar paquete**.
3. Abre **IntegraOps Setup** desde el menú de aplicaciones.

También está disponible el [instalador en ZIP](https://github.com/JesrigPineda/integraops-imac-toolkit/releases/latest/download/integraops-setup_instalador.zip). Las operaciones administrativas requieren una sesión gráfica local con Polkit.

## Uso

1. En **¿Qué quieres hacer?**, elige diagnosticar, configurar dispositivos, instalar reproductores o juegos, o preparar el equipo para casa u oficina. Usa **Elegir opciones manualmente** para combinar tareas.
2. En **Qué incluye**, revisa qué se comprueba, qué se prepara si autorizas los cambios y qué accesos se crean.
3. Consulta **Resultados** y usa **Exportar informe** para guardar los resultados o el registro técnico como TXT.

El menú **Herramientas** agrupa la apariencia del escritorio, Ventilador HDD, Soporte remoto y la guía rápida.

En **Música y vídeos**, elige Celluloid o VLC para vídeo y Rhythmbox o Audacious para música. El perfil **Hogar** propone Celluloid y Rhythmbox e incluye LibreOffice.

En **Juegos**, descarga **DuckStation** para PlayStation 1 desde su publicación oficial o instala **MAME** para arcade desde los repositorios. Desde **Abrir catálogo de MAME** puedes consultar juegos autorizados para descargar. Para PlayStation 1, importa tus propias imágenes de disco y tu BIOS en DuckStation.

**Crear accesos en el escritorio** prepara **Internet**, **Multimedia** (Música y Vídeos) y **Oficina** (Documentos, Hojas de cálculo y Presentaciones) según las aplicaciones instaladas. **Internet** abre el navegador predeterminado. Puedes volver a crear los accesos desde **Herramientas → Accesos del escritorio**.

Con **Actualizaciones y Wi-Fi**, Setup diagnostica el equipo y, si autorizas los cambios, actualiza los índices de APT y aplica las actualizaciones que pueden instalarse sin eliminar paquetes. Después prepara el Wi-Fi Broadcom y comprueba la conectividad. Si el sistema pide reiniciar, abre Setup de nuevo y pulsa **Retomar Wi-Fi**.

Para los Broadcom BCM4321 (14e4:4328) y BCM4322 (14e4:432b), Setup puede preparar el firmware b43. Usa Ethernet o conexión USB compartida para descargarlo. Si detecta paquetes Broadcom STA en conflicto, el plan muestra cuáles requiere retirar y pide autorización explícita. En Cinnamon, el informe muestra por separado el estado del Wi-Fi y si el applet de red está configurado.

El diagnóstico consulta SMART, el hardware, los controladores y la conectividad. Cuando SMART informa la resistencia del SSD, muestra el desgaste consumido y la vida útil estimada restante. Una alerta SMART bloquea los cambios de paquetes. La conversión HEIF se instala por separado para que un conflicto no detenga la instalación de los demás paquetes multimedia.

### Escritorio Cinnamon

En Cinnamon, abre **Herramientas → Escritorio Cinnamon** para aplicar o restaurar el tema, los iconos y los botones de ventana. WhiteSur incluye la apariencia de Cinnamon. Puedes ajustar el panel desde la configuración de Cinnamon.

### Escritorio XFCE

En una sesión XFCE con X11, abre **Escritorio XFCE**. Revisa el perfil detectado y elige el panel y el tema antes de aplicar. Puedes ordenar los applets existentes y mover los botones de ventana a la izquierda. Si el orden tarda en reflejarse, vuelve a iniciar sesión. **Restaurar ajustes** recupera la configuración respaldada.

Para instalar WhiteSur, elige la variante clara u oscura en **Tema** y pulsa **Instalar y aplicar**. **Tamaño de iconos** ajusta el panel y la bandeja. **Iconos WhiteSur** aplica el juego de iconos para sistema, aplicaciones y carpetas, con iconos de estado adaptados al tema claro. IntegraOps también mejora el contraste de los botones GTK 3. La primera descarga requiere internet.

### Ventilador HDD

El perfil manual requiere un único SSD SATA interno en la bahía original, un ventilador HDD identificable y lecturas térmicas válidas. En **Ventilador HDD**, ajusta el porcentaje y pulsa **Guardar y aplicar**. Usa **Volver a automático** para detener el perfil y desactivar su arranque. En la iMac12,2, si la bahía no da una lectura válida, el perfil supervisa la CPU, la placa y la temperatura SMART del SSD.

## Compilación

Requiere Python 3.10 o posterior y Bash para la verificación. Ejecuta estos comandos desde la raíz del repositorio.

```bash
python3 build.py
python3 verify.py
```

El paquete y el código fuente quedan en `dist/`. Para publicar una versión, incrementa `Version` en `payload/DEBIAN/control` y sube el cambio a `main`. GitHub Actions verifica el paquete, crea la etiqueta y publica los instaladores.

## Licencia

[MIT](LICENSE)
