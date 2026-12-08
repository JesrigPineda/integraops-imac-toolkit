# IntegraOps Setup

[![Versión estable](https://img.shields.io/github/v/release/JesrigPineda/integraops-imac-toolkit?label=versi%C3%B3n)](https://github.com/JesrigPineda/integraops-imac-toolkit/releases/latest)

Asistente gráfico en español para diagnosticar y preparar iMac Intel con Ubuntu LTS 22.04, 24.04 o 26.04 y Linux Mint 21.x o 22.x basado en Ubuntu.

## Instalación

1. [Descarga el instalador de la última versión (.deb)](https://github.com/JesrigPineda/integraops-imac-toolkit/releases/latest/download/integraops-setup_all.deb).
2. Abre el archivo con doble clic y elige **Instalar paquete**.
3. Abre **IntegraOps Setup** desde el menú de aplicaciones.

También está disponible el [instalador en ZIP](https://github.com/JesrigPineda/integraops-imac-toolkit/releases/latest/download/integraops-setup_instalador.zip). Las operaciones administrativas requieren una sesión gráfica local con Polkit.

## Uso

1. Elige **Solo diagnóstico**, **Hogar** u **Oficina** y selecciona los módulos.
2. Revisa **Plan** antes de iniciar el diagnóstico o autorizar la instalación de paquetes.
3. Consulta **Resultados** y usa **Guardar…** para exportar el informe o el registro técnico como TXT.

El diagnóstico consulta SMART, el hardware, los controladores y la conectividad. Una alerta SMART bloquea los cambios de paquetes.

### Escritorio XFCE

En una sesión XFCE con X11, abre **Escritorio XFCE**. Revisa el perfil detectado y elige el panel y el tema antes de aplicar. Puedes ordenar los applets existentes y mover los botones de ventana a la izquierda. Si el orden tarda en reflejarse, vuelve a iniciar sesión. **Restaurar ajustes** recupera la configuración respaldada.

Para instalar WhiteSur, elige la variante clara u oscura en **Tema** y pulsa **Instalar y aplicar**. **Tamaño de iconos** ajusta el panel y la bandeja. **Iconos WhiteSur** aplica el juego de iconos para sistema, aplicaciones y carpetas, con iconos de estado adaptados al tema claro. IntegraOps también mejora el contraste de los botones GTK 3. La primera descarga requiere internet.

### Ventilador HDD

El perfil manual requiere un único SSD SATA interno en la bahía original, un ventilador HDD identificable y lecturas térmicas válidas. En **Ventilador HDD**, ajusta el porcentaje y pulsa **Guardar y aplicar**. Usa **Volver a automático** para detener el perfil y desactivar su arranque.

## Compilación

Requiere Python 3.10 o posterior y Bash para la verificación. Ejecuta estos comandos desde la raíz del repositorio.

```bash
python3 build.py
python3 verify.py
```

El paquete y el código fuente quedan en `dist/`. GitHub Actions publica los instaladores al subir una etiqueta `vX.Y.Z` que coincida con la versión del paquete.

## Licencia

[MIT](LICENSE)
