# Política de seguridad

🇪🇸 **Español** · 🇬🇧 [English](SECURITY.md)

Nidus cuida tus archivos, guarda las claves de tus nubes y acepta conexiones de otros equipos. La seguridad es la primera regla del proyecto: ante la
duda, gana la opción más segura.

## Avisar de un problema

Por favor, **no abras un issue público** para una vulnerabilidad. Usa el botón *Report a vulnerability* de GitHub (Security → Advisories) en este
repositorio. Di qué hiciste, qué pasó y, si puedes, cómo repetirlo. Tendrás respuesta en menos de una semana; arreglar los problemas confirmados va
antes que cualquier novedad. Solo recibe arreglos la última versión.

## De quién se protege

| Quién | Qué quiere | Qué se lo impide |
|---|---|---|
| Una web que visitas | Manejar Nidus desde tu navegador | La ventana solo contesta en `127.0.0.1`, comprueba `Host` y pide una llave al azar en cada petición. La llave se entrega con un pase de un solo uso que caduca en 60 segundos |
| Otro usuario del mismo PC | Usar tu Nidus o leer tus claves | La misma llave; los ajustes y las claves se guardan con permiso solo para tu usuario |
| Alguien de tu red | Hacerse pasar por tu contacto | Antes de enviar nada, Nidus compara la huella del certificado del otro PC; cada envío va firmado. Quien lo recibe ve «Tu contacto» o «Sin comprobar» |
| Alguien en internet | Ponerse en medio de dos PC | Cifrado de extremo a extremo (QUIC con iroh; TLS 1.3 para el chat, el escritorio y el móvil), y los dos lados firman toda la conversación. Si la clave de un contacto cambia, no se envía nada |
| Quien se haga pasar por tu `@usuario` | Recibir tus mensajes y archivos | Lo que identifica es el código (`@ana#ybndrfg8`), que sale de tu clave pública: otra clave no puede tenerlo. El nombre solo lo puede usar cualquiera, y por eso Nidus pide confirmar el usuario completo. Alguien podría ocupar tu entrada del directorio, pero tus contactos te siguen encontrando |
| Quien te envía algo | Escribir fuera de tu carpeta, pisar archivos o llenar el disco | Los nombres se limpian, no se pisa nada y el tamaño tiene tope. Por internet, Nidus siempre pregunta |
| Un nombre o un mensaje malicioso | Ejecutar órdenes o meter código en la ventana | El texto ajeno nunca forma parte de una orden, y la ventana escapa todo lo que muestra (con una política de contenido estricta) |
| Quien prueba claves | Entrar por el escritorio remoto o el móvil | Los dos vienen apagados. Intentos limitados, claves que cambian, permiso en el PC, aviso siempre a la vista y botón para cortar. Las claves cortas se comprueban con SPAKE2+, así que nunca viajan |
| Una descarga manipulada | Cambiar rclone, dumbpipe, Python o una biblioteca | HTTPS, y versión y SHA-256 fijados en el código. Si no coinciden, no se guarda ni se ejecuta |

## Reglas de diseño

- **Nunca se borra nada de tu nube.** Lo borrado y las versiones anteriores van a otra carpeta.
- **Un disco que falla no cuenta como un borrado:** si un disco desaparece o no se puede leer, Nidus no toca su copia.
- **Las claves nunca se suben:** los datos de Nidus, `rclone.conf` y las claves de firma quedan fuera de todas las copias, aunque elijas su carpeta.
- **rclone** solo escucha en `127.0.0.1`, con usuario y contraseña al azar en cada arranque.
- **Sin administrador:** Nidus funciona con tu usuario. Solo pide tu contraseña cuando le pides algo que la necesita, en la ventana del propio sistema.
- **El móvil** solo puede pedir lo que está en una lista cerrada, y cada teléfono tiene su permiso, que puedes quitar desde el PC.

## Lo que conviene saber

- **Las copias no van cifradas** en tu nube, salvo que uses una *nube cifrada*.
- **El historial del chat y los ajustes no están cifrados en tu PC:** quien entre en tu cuenta de usuario puede leerlos. Un programa que se ejecute
  con tu usuario, también.
- **La primera vez que abres la página del móvil,** el navegador no puede comprobar que el PC es el tuyo: hazlo en la wifi de tu casa. La app de
  Android sí lo comprueba.
- **Un nombre de Nidus no demuestra quién es nadie:** cualquiera puede coger un nombre libre. Por eso, al añadir un contacto por su nombre, Nidus
  te pide confirmar el número. El enlace de contacto y el número sí identifican a la persona.
- **La app LocalSend sin cifrado** sigue funcionando, pero Nidus la marca «Sin cifrar».
- **`SHA256SUMS` detecta una descarga dañada.** No te protege si alguien se adueña de la cuenta de GitHub, porque también podría cambiarlo. Los
  paquetes no llevan firma de pago de Microsoft ni de Apple: por eso esos sistemas avisan.
- Ninguna empresa independiente ha auditado el código.
