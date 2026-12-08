# IntegraOps Setup 1.7.2

Asistente gráfico en español para diagnosticar y preparar iMac Intel con Ubuntu LTS 22.04, 24.04 o 26.04 y Linux Mint 21.x o 22.x basado en Ubuntu.

## Compilación

Requiere Python 3.10 o posterior y Bash para la verificación. Desde la raíz del repositorio:

```bash
python3 build.py
python3 verify.py
```

El paquete `.deb` y el ZIP de código fuente se generan en `dist/`.

## Instalación

Desde la carpeta que contiene el paquete:

```bash
sudo apt install ./integraops-setup_1.7.2_all.deb
```

Abre **IntegraOps Setup** desde el menú de aplicaciones. Las operaciones administrativas requieren una sesión gráfica local con Polkit.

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

## Licencia

[MIT](LICENSE)
