# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""All that the suite makes on a server, each thing by its exact name: the uninstall removes what is written here and,
once it is empty, the backups folder on each of the suite's disks (machine.copies_folders). test_names.py keeps the
lists equal to what makes them, today's code and every release's: what a later release makes is added here, and what it
no longer makes stays."""

from pathlib import Path

import suite
from steps.backups import BACKUP_FOLDER

# The suite's containers, in the order they go: first the one that starts the others.
SUITE = (
    "nextcloud-aio-mastercontainer",
    "nextcloud-aio-apache",
    "nextcloud-aio-database",
    "nextcloud-aio-nextcloud",
    "nextcloud-aio-notify-push",
    "nextcloud-aio-redis",
    "nextcloud-aio-collabora",
    "nextcloud-aio-talk",
    "nextcloud-aio-talk-recording",
    "nextcloud-aio-borgbackup",
    "nextcloud-aio-watchtower",
    "nextcloud-aio-domaincheck",
    "nextcloud-aio-clamav",
    "nextcloud-aio-onlyoffice",
    "nextcloud-aio-eurooffice",
    "nextcloud-aio-imaginary",
    "nextcloud-aio-fulltextsearch",
    "nextcloud-aio-docker-socket-proxy",
    "nextcloud-aio-harp",
    "nextcloud-aio-whiteboard",
    "nextcloud-aio-caddy",
    "nextcloud-aio-address",
    "nextcloud-aio-entrance",
    "nextcloud-aio-places",
    "nextcloud-aio-ollama",
    "nextcloud-aio-speech",
    "nextcloud-aio-reader",
    "nextcloud-aio-reader-parser",
)
# What runs for a while: the repair command's, the night's and the wizard's own.
HELPERS = (
    "aps-conecta-command",
    "aps-conecta-disk",
    "aps-conecta-page",
    "aps-conecta-copy",
    "aps-conecta-returning",
    "aps-conecta-entrance-before",
    "aps-conecta-release-before",
    "aps-conecta-copies",
    "aps-conecta-last-backup",
)
# What the suite never switches on, and AIO can (community-containers).
COMMUNITY = (
    "nextcloud-aio-azuracast",
    "nextcloud-aio-borgbackup-viewer",
    "nextcloud-aio-calcardbackup",
    "nextcloud-aio-clamav-extended",
    "nextcloud-aio-container-management",
    "nextcloud-aio-dlna",
    "nextcloud-aio-dnsmasq",
    "nextcloud-aio-facerecognition",
    "nextcloud-aio-fail2ban",
    "nextcloud-aio-gitea",
    "nextcloud-aio-gitea-database",
    "nextcloud-aio-glances",
    "nextcloud-aio-helloworld",
    "nextcloud-aio-home-assistant",
    "nextcloud-aio-jellyfin",
    "nextcloud-aio-jellyseerr",
    "nextcloud-aio-joplin-server",
    "nextcloud-aio-joplin-database",
    "nextcloud-aio-languagetool",
    "nextcloud-aio-libretranslate",
    "nextcloud-aio-lldap",
    "nextcloud-aio-local-ai",
    "nextcloud-aio-makekv",
    "nextcloud-aio-memories",
    "nextcloud-aio-minio",
    "nextcloud-aio-nextcloud-exporter",
    "nextcloud-aio-nocodb",
    "nextcloud-aio-notifications",
    "nextcloud-aio-npmplus",
    "nextcloud-aio-pihole",
    "nextcloud-aio-plex",
    "nextcloud-aio-scrutiny",
    "nextcloud-aio-smbserver",
    "nextcloud-aio-stalwart",
    "nextcloud-aio-vaultwarden",
    "nextcloud-aio-wireguard",
)
CONTAINERS = SUITE + HELPERS + COMMUNITY

SUITE_VOLUMES = (
    "nextcloud_aio_apache",
    "nextcloud_aio_backup_cache",
    "nextcloud_aio_caddy",
    "nextcloud_aio_clamav",
    "nextcloud_aio_database",
    "nextcloud_aio_database_dump",
    "nextcloud_aio_elasticsearch",
    "nextcloud_aio_entrance",
    "nextcloud_aio_eurooffice",
    "nextcloud_aio_eurooffice_data",
    "nextcloud_aio_harp",
    "nextcloud_aio_mastercontainer",
    "nextcloud_aio_nextcloud",
    "nextcloud_aio_ollama",
    "nextcloud_aio_onlyoffice",
    "nextcloud_aio_places",
    "nextcloud_aio_reader",
    "nextcloud_aio_redis",
    "nextcloud_aio_talk_recording",
)
COMMUNITY_VOLUMES = (
    "nextcloud_aio_azuracast_backups",
    "nextcloud_aio_azuracast_db",
    "nextcloud_aio_azuracast_stations",
    "nextcloud_aio_azuracast_storage",
    "nextcloud_aio_calcardbackup",
    "nextcloud_aio_clamav_extended",
    "nextcloud_aio_gitea",
    "nextcloud_aio_gitea_config",
    "nextcloud_aio_gitea_database",
    "nextcloud_aio_glances",
    "nextcloud_aio_home_assistant",
    "nextcloud_aio_jellyfin",
    "nextcloud_aio_jellyseerr",
    "nextcloud_aio_joplin_data",
    "nextcloud_aio_libretranslate_db",
    "nextcloud_aio_libretranslate_models",
    "nextcloud_aio_lldap",
    "nextcloud_aio_localai_backends",
    "nextcloud_aio_localai_configuration",
    "nextcloud_aio_localai_models",
    "nextcloud_aio_makemkv",
    "nextcloud_aio_minio",
    "nextcloud_aio_nocodb",
    "nextcloud_aio_npmplus",
    "nextcloud_aio_pihole",
    "nextcloud_aio_pihole_dnsmasq",
    "nextcloud_aio_plex",
    "nextcloud_aio_scrutiny",
    "nextcloud_aio_scrutiny_db",
    "nextcloud_aio_smbserver",
    "nextcloud_aio_stalwart",
    "nextcloud_aio_vaultwarden",
    "nextcloud_aio_vaultwarden_logs",
    "nextcloud_aio_wireguard",
)
# What may hold what is kept, or an application's data that nobody was asked about: one goes only once it is empty.
DATA_VOLUMES = (
    "nextcloud_aio_nextcloud_data",
    "nextcloud_aio_backupdir",
    *COMMUNITY_VOLUMES,
)
VOLUMES = SUITE_VOLUMES + DATA_VOLUMES

NETWORKS = ("nextcloud-aio",)

# The images that only the suite has, in any version.
IMAGES = (
    "ghcr.io/aps-conecta/gestion-address",
    "ghcr.io/aps-conecta/gestion-borgbackup",
    "ghcr.io/aps-conecta/gestion-caddy",
    "ghcr.io/aps-conecta/gestion-entrance",
    "ghcr.io/aps-conecta/gestion-mastercontainer",
    "ghcr.io/aps-conecta/gestion-nextcloud",
    "ghcr.io/aps-conecta/gestion-places",
    "ghcr.io/aps-conecta/gestion-reader",
    "ghcr.io/aps-conecta/gestion-speech",
    "ghcr.io/nextcloud-releases/aio-apache",
    "ghcr.io/nextcloud-releases/aio-borgbackup",
    "ghcr.io/nextcloud-releases/aio-clamav",
    "ghcr.io/nextcloud-releases/aio-collabora",
    "ghcr.io/nextcloud-releases/aio-docker-socket-proxy",
    "ghcr.io/nextcloud-releases/aio-domaincheck",
    "ghcr.io/nextcloud-releases/aio-eurooffice",
    "ghcr.io/nextcloud-releases/aio-fulltextsearch",
    "ghcr.io/nextcloud-releases/aio-harp",
    "ghcr.io/nextcloud-releases/aio-imaginary",
    "ghcr.io/nextcloud-releases/aio-notify-push",
    "ghcr.io/nextcloud-releases/aio-onlyoffice",
    "ghcr.io/nextcloud-releases/aio-postgresql",
    "ghcr.io/nextcloud-releases/aio-redis",
    "ghcr.io/nextcloud-releases/aio-talk",
    "ghcr.io/nextcloud-releases/aio-talk-recording",
    "ghcr.io/nextcloud-releases/aio-watchtower",
    "ghcr.io/nextcloud-releases/aio-whiteboard",
)
# One that another program may have too: only the versions that a release of the suite pins.
PINNED_IMAGES = {
    "ollama/ollama": (
        "sha256:910d0d8107b538fb0894e63163eb195de0cc7aefcbc666dc62d3b18f71124592",
    ),
}

# What of all this is the Entrance's and goes last (stages/remove_entrance.py): the one that runs and then the version
# before, which may still be ending; the volume and the image.
ENTRANCE = (
    "nextcloud-aio-entrance",
    "aps-conecta-entrance-before",
    "nextcloud_aio_entrance",
    "ghcr.io/aps-conecta/gestion-entrance",
)

UNITS_FOLDER = Path("/etc/systemd/system")
UNITS = (
    "aps-address.timer",
    "aps-address.service",
    "aps-apps.timer",
    "aps-apps.service",
    "aps-model.service",
    "aps-provisionador.service",
)

STATE = Path("/var/lib/aps-conecta")
# What goes before the rest: the staff's first passwords and the stored credential of the address.
SECRETS = (
    STATE / "provisionador/contrasenas.txt",
    STATE / "provisionador/first-passwords.json",
    STATE / "name-service.json",
)
FILES = (Path("/etc/fstab.aps-conecta"),)
# What an uninstall that was cut goes on with, which goes last of all (packages.sh): its memory with a copy of its code
# (memory.py), and the command that finds it.
HALF_WAY = Path("/var/lib/aps-uninstall")
LAUNCHER = Path("/usr/local/sbin/aps-conecta")
FOLDERS = (Path("/opt/aps-conecta"), STATE)
# What came with Docker, for a server where the one command installed it (added.py): its packages, the folders that they
# and the program make, their source and its key.
CONTAINERD = "containerd.io"
DOCKER_PACKAGES = ("docker-ce", "docker-ce-cli", CONTAINERD)
DOCKER_FOLDERS = (Path("/var/lib/docker"), Path("/etc/docker"))
CONTAINERD_FOLDERS = (Path("/var/lib/containerd"), Path("/opt/containerd"))
APT = Path("/etc/apt")
DOCKER_SOURCE = APT / "sources.list.d/docker.sources"
DOCKER_KEY = APT / "keyrings/docker.asc"
DOCKER_GROUP = "docker"
DOCKER_SETTINGS = DOCKER_FOLDERS[1] / "daemon.json"

# What the wizard added for an NVIDIA card and is no package (provisionador/nvidia.py), by its line in the Installed record:
# the files, a list before the key that it names, and the runtime in Docker's settings, which stays while a toolkit that
# the record names does.
CARD_FILES = {
    "nvidia-components": (APT / "sources.list.d/aps-nvidia-driver.sources",),
    "nvidia-source": (
        APT / "sources.list.d/aps-nvidia-toolkit.sources",
        APT / "preferences.d/aps-nvidia-toolkit",
        APT / "keyrings/aps-nvidia-toolkit.asc",
    ),
}
CARD_RUNTIME = "nvidia-runtime"
CARD_TOOLKIT = "nvidia-container-toolkit"
# The folders of what is kept, which go only once they are empty.
EMPTIED = (Path(BACKUP_FOLDER), Path(suite.MOUNTS))
