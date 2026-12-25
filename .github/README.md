<!--
  - SPDX-FileCopyrightText: 2026 APS Conecta
  - SPDX-License-Identifier: AGPL-3.0-or-later
-->

# APS Conecta Gestión

La suite APS Conecta Gestión en un repositorio: el fork de Nextcloud All-in-One con la capa APS (el arranque, el Provisionador y el manifiesto de la suite), el tema, los datos nacionales y la publicación de versiones. Una instalación por establecimiento.

[![Estado de CI](https://github.com/APS-Conecta/gestion-aio/actions/workflows/aps-gates.yml/badge.svg?branch=main)](https://github.com/APS-Conecta/gestion-aio/actions/workflows/aps-gates.yml)
[![Última versión](https://img.shields.io/github/v/release/APS-Conecta/gestion-aio)](https://github.com/APS-Conecta/gestion-aio/releases/latest)
[![Licencia AGPL-3.0-or-later](https://img.shields.io/badge/licencia-AGPL--3.0--or--later-blue)](https://github.com/APS-Conecta/gestion-aio/blob/main/LICENSE)

![Paso «Centro» del Provisionador, el asistente web que instala la suite](https://aps-conecta.github.io/documentation/_images/gestion-aio.png)

## Qué hace

- Instala la suite en un servidor con un solo comando: el arranque (`aps/bootstrap/install.sh`) revisa el servidor sin modificarlo, verifica la suma sha256 del paquete, instala Docker Engine si falta, inicia el contenedor maestro de AIO y el Provisionador, e imprime el enlace de un solo uso.
- El Provisionador, el asistente web que abre ese enlace, ejecuta los pasos de instalación de `aps/provisionador/steps/` hasta «Listo»: entre ellos, la dirección del establecimiento (`<slug>.gestion.apsconecta.cl`), las cuentas del personal según la planilla y las aplicaciones del manifiesto de la suite (`aps/provisionador/apps.json`).
- Respecto del original, la página de AIO muestra sus textos en español con el nombre «APS Conecta Gestión», y la paleta, la fuente Nunito Sans y el logotipo de la marca. `aps/keep-list.txt` declara las rutas que difieren del original, con su razón, y la compuerta de conformidad falla ante una ruta no declarada.
- Respecto del original, fija por digest las 17 imágenes oficiales de `php/containers.json`, usa imágenes propias para Nextcloud, Borg y el proxy Caddy, y agrega los contenedores comunitarios «ollama», «speech» y «reader» de «IA».
- Publica las versiones de la suite desde `main` con `.github/workflows/aps-release.yml`: construye las imágenes propias y el paquete, publica la candidata como versión previa y la deja como «Latest» después de que pasa la prueba de aceptación en una máquina Debian 12 limpia; una candidata que no pasa se retira junto con su etiqueta.

## Estructura

```text
gestion-aio/
├── .ci/                       script de CI del original
├── .github/                   flujos de CI: los aps-* de APS y los del original, desactivados; esta página; y los formularios de issues
├── Containers/                imágenes de los contenedores de AIO
├── app/                       aplicación de Nextcloud del original con el enlace de acceso a AIO
├── aps/                       la capa APS: arranque, Provisionador, compuertas, servicio de nombres, marca, tema y publicación
├── community-containers/      contenedores comunitarios de AIO; APS agrega ollama, speech y reader
├── docs/                      ADR y guías para agentes, en inglés
├── manual-install/            instalación manual con Docker Compose, del original
├── nextcloud-aio-helm-chart/  chart de Helm, del original
├── php/                       la página de AIO, la interfaz del contenedor maestro
├── tests/                     pruebas manuales de QA, del original
├── AGENTS.md                  reglas de trabajo para agentes, en inglés
├── CONTEXT.md                 glosario del dominio, en inglés
├── LICENSE                    texto de la licencia
├── compose.yaml               archivo de Docker Compose del contenedor maestro, del original
└── readme.md                  README del original, sin cambios
```

## Requisitos

- Servidor de la suite: procesador x86_64, al menos 2 núcleos de CPU, 6 GiB de memoria y 27 GB libres con todo en el disco del sistema; si Docker no está instalado, Ubuntu, Debian o un sistema basado en ellos.
- Para desarrollar: Git, Python 3.9 o posterior, Node.js 22 (desde 22.14), 24, o 26 o posterior, con npm (lo exige @nextcloud/eslint-config 9.0.1), PHP 8.0 o posterior con Composer (lo exige nextcloud/coding-standard 1.5.0) y Docker, que ejecuta Ruff 0.17.6 y ShellCheck 0.12.0 desde sus imágenes fijadas. CI usa el ejecutor `ubuntu-latest`.

## Instalación

En un servidor que cumple los requisitos, ejecuta como administrador:

```bash
curl -fsSL https://github.com/APS-Conecta/gestion-aio/releases/latest/download/install.sh | sudo bash
```

El comando instala la versión «Latest» e imprime el enlace de un solo uso del Provisionador. Abre ese enlace en un computador o teléfono conectado a la red del establecimiento y sigue el asistente hasta «Listo». La guía completa está en [Instalar APS Conecta Gestión (un comando)](https://aps-conecta.github.io/documentation/administracion/instalar-gestion-aio.html).

## Inicio rápido de desarrollo

1. Clona el repositorio: `git clone https://github.com/APS-Conecta/gestion-aio.git && cd gestion-aio`.
2. Ejecuta las compuertas estáticas, las pruebas del Provisionador y las del servicio de nombres, como en CI: `aps/gates/run.sh`.
3. Aplica las correcciones de las herramientas de estilo a los archivos propios de `aps/`: `aps/gates/style.sh fix`.

La prueba de aceptación en una máquina limpia la ejecuta CI con `.github/workflows/aps-acceptance.yml`, dentro del flujo de publicación.

La revisión de voz de la organización la ejecuta CI con `.github/workflows/aps-voice-check.yml`, sobre las rutas que ese archivo nombra; qué revisa lo dice el encabezado de `scripts/voice-check.sh` de [APS-Conecta/.github](https://github.com/APS-Conecta/.github) en el commit que el archivo fija.

## Publicación de versiones

Una versión se publica desde `main` con `.github/workflows/aps-release.yml`, sin otro paso:

1. Fusiona en `main` los cambios de la versión.
2. Lanza el flujo con la versión nueva (aquí, v1.2.0):

   ```bash
   gh workflow run aps-release.yml --ref main -f version=v1.2.0
   ```

3. Sigue la ejecución en GitHub Actions: el flujo publica la candidata como versión previa, la deja como «Latest» después de que pasa sus comprobaciones y, si no pasa, la retira junto con su etiqueta para volver a publicar la misma versión.

Un pull request que cambia el arranque, el Provisionador, las imágenes o la página de AIO construye las imágenes y comprueba el modelo de voz. Solo si su rama empieza por `group/` publica además una versión de prueba, `v0.0.0-ci.<ejecución>`, y la prueba en máquinas limpias.

## Documentación

- [gestion-aio](https://aps-conecta.github.io/documentation/desarrollo/gestion-aio.html): la página del repositorio en el sitio.
- [AIO, para desarrollo](https://aps-conecta.github.io/documentation/desarrollo/aio.html): cómo se mantiene el fork.
- [Arquitectura](https://aps-conecta.github.io/documentation/administracion/arquitectura.html)
- [Usuarios y grupos](https://aps-conecta.github.io/documentation/administracion/usuarios-y-grupos/index.html)
- [Oficina](https://aps-conecta.github.io/documentation/administracion/oficina/index.html)
- [Seguridad](https://aps-conecta.github.io/documentation/administracion/seguridad.html)
- [AIO, para administración](https://aps-conecta.github.io/documentation/administracion/aio.html)
- [Instalación](https://aps-conecta.github.io/documentation/administracion/instalacion/index.html)
- [Aprovisionamiento](https://aps-conecta.github.io/documentation/administracion/aprovisionamiento.html)
- [Mapas base](https://aps-conecta.github.io/documentation/administracion/mapas-base.html)
- [Operaciones](https://aps-conecta.github.io/documentation/administracion/operaciones/index.html)
- [Novedades de gestion-aio](https://aps-conecta.github.io/documentation/proyecto/novedades/gestion-aio.html): los cambios visibles, agrupados por versión.

## Proyecto original

Este repositorio es un fork de [Nextcloud All-in-One](https://github.com/nextcloud/all-in-one), de Nextcloud, desde su versión v14.4.3. Su [README](https://github.com/nextcloud/all-in-one/blob/v14.4.3/readme.md) es el `readme.md` de la raíz de este repositorio, sin cambios. Lo que este fork cambia y por qué está en [`aps/keep-list.txt`](https://github.com/APS-Conecta/gestion-aio/blob/main/aps/keep-list.txt), en inglés.

## Licencia

`AGPL-3.0-or-later`, en [LICENSE](https://github.com/APS-Conecta/gestion-aio/blob/main/LICENSE). Consulta el [aviso legal](https://aps-conecta.github.io/documentation/aviso.html).
