<!-- SPDX-FileCopyrightText: 2026 APS Conecta -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
# Novedades de APS Conecta Gestión

## 1.4.0 - 2026-12-21

- Los documentos se abren en la misma pestaña, con la barra superior de la suite sobre el editor. Antes cada uno abría una pestaña nueva.
- Las tareas de «IA» siempre esperan su turno. Antes, a veces dos llegaban juntas al modelo.

## 1.3.0 - 2026-12-19

- La carpeta nueva «Protocolos y normativa» es de todo el personal: cada persona puede leer, agregar y ordenar sus documentos.
- Los textos de la suite y de su instalación te tratan de «tú».
- Quien instala la suite define las unidades en «Equipos»: quita las que el establecimiento no tiene y agrega otras, como Vacunatorio o Laboratorio. Cada unidad tiene su carpeta y su cuenta de jefatura.
- La jefatura de Farmacia tiene su propio cargo, «Jefe/a de Farmacia (Director/a Técnico/a)». «Químico/a Farmacéutico/a» queda para todas las personas que ejercen ese cargo.
- En «Revisar», una sola opción, «IA», reemplaza a «IA local» y a la aplicación «IA».
- Quien instala la suite elige el modelo de «IA» entre los que caben en el servidor, y ve cuánto pesa la descarga de cada uno.
- «IA» usa solo la memoria y los procesadores que el servidor le puede dar, también en una máquina virtual o un contenedor con límites.
- Cuando varias personas usan «IA» al mismo tiempo, sus tareas se atienden de a una y la espera ya no las hace fallar.
- Si restauras una copia de seguridad en un servidor nuevo, «Dirección» recupera la dirección del establecimiento.
- En un servidor restaurado, los archivos del personal quedan donde los dejó la copia y «Almacenamiento» no ofrece otro disco para ellos.

## 1.2.0 - 2026-12-10

- Quien instala la suite puede agregar «Recursos Humanos». Su carpeta es solo para Recursos Humanos y el equipo directivo.
- «IA local» instala la aplicación «IA», que revisa documentos y prepara boletines. Necesita un servidor con 12 GiB de memoria y un procesador x86-64 con AVX2.
- Con 14 GiB de memoria o más, «IA local» instala también el modelo de voz, que transcribe el audio en el mismo servidor.
- «IA local» se puede activar. En la versión 1.1.0 ese paso de la instalación terminaba con un error.
- La pantalla nueva «Almacenamiento» muestra los discos del servidor. Ahí eliges en cuál quedan los archivos del personal.
- La copia de seguridad de cada noche puede ir a otro disco, también USB, o a otro computador por SSH. Una actualización mantiene el destino elegido.
- La copia de seguridad no incluye las grabaciones de «IA».
- La primera copia de seguridad nocturna espera a que termine la instalación.
- El servidor necesita 21 GB libres para la suite, en vez de 27. «Almacenamiento» dice cuánto más piden los archivos y las copias.
- Al actualizar la suite también se actualizan las aplicaciones de APS Conecta que tienes instaladas.
- Los colores tienen más contraste y se ve siempre qué botón o campo está seleccionado con el teclado. Si tu computador pide más contraste o menos movimiento, la suite lo respeta.
- Las páginas de mantenimiento, actualización y error llevan el nombre y los colores de la suite.
- En una instalación nueva, cada acceso de «Inicio» muestra su título, además de su descripción.

## 1.1.0 - 2026-11-11

- Antes de actualizar: la planilla del personal cambia. Las que preparaste con la columna «grupos» ya no sirven: descarga la nueva en «Equipos» y complétala.
- Antes de actualizar: anota los permisos que agregaste a las carpetas de equipo y quién administra cada grupo, porque esta actualización los repone. Las siguientes conservan lo que agregues.
- Todo el personal puede leer, editar y agregar archivos en las carpetas de todos los sectores, programas y unidades. Solo «Dirección» y «Subdirección» quedan reservadas para el equipo directivo.
- Si olvidas tu contraseña, pide a tu jefatura una contraseña temporal. El enlace del inicio de sesión te explica cómo recuperar el acceso.
- Las jefaturas pueden dar una contraseña temporal al personal, pero no al equipo directivo. Eso queda para la dirección, la subdirección y la administración de la suite.
- «Inicio» es la única página de bienvenida: el «Dashboard» de Nextcloud ya no aparece en el menú.
- La barra superior muestra el nombre del establecimiento junto al logo.
- El inicio de sesión y los correos de la suite llevan el lema «La salud que compartimos es la que mejora».
- La planilla del personal es un Excel con instrucciones, y el cargo de cada persona se elige de una lista. También se puede subir en CSV.
- La lista de cargos pasa de 23 a 41.
- Para actualizar la suite, ejecuta de nuevo el comando de instalación. Conserva los archivos y las cuentas del personal, y el asistente muestra el avance.
- Las aplicaciones de la tienda, como el calendario y los contactos, se actualizan solas cada noche.
- La instalación ofrece «IA local», una inteligencia artificial que funciona en el mismo servidor. Viene desactivada.
- La instalación ya no se detiene si el sitio del ISP no responde.

## 1.0.2 - 2026-11-05

- «Registro de la instalación» muestra en vivo cada paso: cuál empieza, cuál espera y cuál falla, con su motivo. También dice qué se está descargando.
- Si una descarga desde GitHub se corta, la instalación la intenta de nuevo por sí sola.
- «Estadística» parte con el código DEIS, el tipo y la comuna del establecimiento ya configurados.

## 1.0.1 - 2026-11-05

- El comando de instalación funciona en cualquier sistema basado en Ubuntu o Debian, como Linux Mint.
- Si el servidor ya tiene otra instalación, el comando dice cuál es y no cambia nada.
- Si se borran los archivos del instalador, ejecutar de nuevo el comando los repone.
- Si vuelves a incluir en la planilla a una persona que habías quitado de ella, su cuenta se activa otra vez.

## 1.0.0 - 2026-11-05

- Primera versión publicada.
- Un comando instala la suite en un servidor con Ubuntu o Debian, y un asistente en el navegador te guía: buscas el establecimiento en el registro DEIS, escribes sus sectores y programas, y subes la planilla del personal.
- La suite tiene una dirección propia, con certificado, que termina en `.gestion.apsconecta.cl`. No hay que abrir puertos en el router.
- El personal tiene archivos, calendario, contactos, mensajes y videollamadas en Talk, y edita documentos en el navegador con Euro-Office.
- La búsqueda encuentra los documentos por lo que dicen por dentro.
- Vienen instaladas «Inicio», «Epidemiología» y «Territorio». «Farmacia», «Estadística» y «Tótem» se eligen al instalar.
- Cada sector y cada programa tiene su carpeta compartida. La dirección, la subdirección, SOME, Farmacia y cada sector tienen su cuenta de cargo.
- Cuando alguien deja el establecimiento, «Retirar» desactiva su cuenta y conserva sus archivos.
- Cada noche se hace una copia de seguridad en el servidor.
- El antivirus revisa cada archivo que se sube y borra los infectados.
- La sesión se cierra después de 15 minutos sin uso, y un registro de auditoría guarda las acciones de administración.
