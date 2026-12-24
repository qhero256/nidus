# Nidus en el móvil

🇪🇸 **Español** · 🇬🇧 [English](PHONE.md)

El teléfono usa el Nidus de tu PC: chat, envíos, tu nube, el escritorio remoto y los ajustes. Todo va directo entre los dos, cifrado y
sin pasar por ningún servidor. El PC tiene que estar encendido, con Nidus abierto, y los dos en la misma wifi (o en tu VPN).

## Vincular un teléfono

1. En el PC, abre Nidus → **Tu móvil**, enciende el acceso y pulsa **Vincular un móvil**.
2. Apunta la cámara del teléfono al código QR y abre la dirección.
3. El navegador avisa de que la conexión no es privada. Es normal, porque el certificado lo hace tu PC: **Avanzado → Continuar** (en
   iPhone, **Mostrar detalles → visitar este sitio web**).
4. **Android:** descarga la app, ábrela y pulsa **Vincular**. La primera vez, Android pide permiso para instalar apps de esa fuente.
   **iPhone:** pulsa **Vincular** y, si quieres un icono, **Compartir → Añadir a pantalla de inicio**.

El código sirve para un solo teléfono y caduca a los 10 minutos. Hazlo en la wifi de tu casa, no en una pública: en ese primer paso el
navegador no puede comprobar que el PC es el tuyo. La app de Android sí lo comprueba, en la vinculación y en cada conexión.

Para quitar un teléfono: **Tu móvil → ✕** en el PC, o **Ajustes → Desvincular** en el teléfono. Si lo pierdes, quítalo desde el PC: deja de
entrar al momento. Un teléfono que no se usa en 90 días se quita solo.

## Qué hace la app de Android que no hace el navegador

- «Compartir» desde cualquier app (fotos, archivos, texto) hacia tu PC.
- Lo que bajas queda en `Descargas/Nidus`.
- Avisa de mensajes, envíos y fallos de la copia. Mira cada 15 minutos o más, según decida Android, y solo con wifi.
- Encuentra sola al PC si cambia su dirección.

Requisitos: Android 10 o posterior. Con una versión nueva, la app lo dice en **Ajustes**: descárgala, toca la notificación, entra en la
carpeta «Nidus» y abre «Nidus.apk». Se instala encima, sin perder nada.

## Si no conecta

- **Windows:** la primera vez, el cortafuegos pregunta por Python. Permite las **redes privadas**.
- Algunas wifis de invitados no dejan que los equipos se vean entre sí: usa la principal.
- En iPhone, si la dirección del PC cambia, entra por `https://<nombre-del-PC>.local:8767`.

## Lo que no hace

- No copia sola la cámara: las fotos se suben eligiéndolas o con «Compartir».
- No baja carpetas enteras de la nube, solo archivos.
- No funciona fuera de casa sin una VPN. El chat, en cambio, sí llega por internet entre dos PC con Nidus.
- La app no lee el QR por dentro: se usa la cámara del teléfono, o «Buscar» y escribir el código.
- En las tiendas todavía no está: las fichas de Google Play y App Store llegan **muy pronto**. Mientras tanto, la app de Android te la da tu
  propio PC al vincular, y en iPhone se usa la página, sin avisos ni «Compartir».

## Qué está probado (2026-12-22)

En un emulador con Android 16: vincular, las ocho secciones, bajar, subir, compartir, avisos, botón atrás, tema oscuro, PC apagado, cambio
de dirección y desvincular por los dos lados. En otro con Android 10 (con un navegador interno antiguo): el aviso de actualizarlo, vincular,
girar, compartir textos largos, bajar un archivo de 250 MB, PC apagado, cambio de dirección y un fallo del almacén de claves.
**Sin probar:** un teléfono real, Android 11 a 15 y el iPhone.
