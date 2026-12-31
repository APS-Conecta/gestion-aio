# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The suite port: the only code that talks to AIO, the APS name service and Nextcloud's command line (occ).

The Provisionador is built with one: `Suite` in production, `FakeSuite` in the wizard-API tests. A screen or an
install step that needs the suite adds its methods to both, and the fake records what it was asked so the tests can
assert the suite state.

«Dirección» claims the centre's name from the name service, which answers a credential that changes only that
name's address records and, through acme-dns, its certificate's challenge record. The credential is stored
root-only the moment it arrives and reused, so a name is claimed once. AIO is then set to the name, with our Caddy
image as its reverse proxy, and the server's inside address is published; the address container, which comes with
Caddy and gets the same credential, publishes it again every 10 minutes.

«Instalar» drives AIO's own page as its interface does from a same-origin browser, signed in with the passphrase AIO
keeps on this server: its optional-containers form, its backup settings and its start button. AIO closes that login once
Apache runs. The first time its page opens, AIO makes the backup's encryption password, which the Provisionador only
reads. The passphrase leaves this process only in the passwords file, and the backup's encryption password only in that
file and in the Recovery sheet. The containers' progress is AIO's own reading of their state, as its page lists them. The server's cores and memory, which decide Talk recording, are read
here too, as are the GPU «IA» can use and the disks «Almacenamiento» lists. Before AIO's start, the
«Almacenamiento» step has the port mount the files disk for good (an /etc/fstab entry, an immutable empty mount point,
the mount) and start the mastercontainer again through the bundle's start, which hands AIO the staff's files folder.
Every later install step runs occ in the Nextcloud container; «IA» switches its community containers on or
off through AIO's own code in its mastercontainer, as AIO's start would — Ollama's, the reader's and, on a server with
memory enough for it, the Speech model's — and asks Ollama, through Nextcloud's container, which models it holds and to
pull one. Once the suite app's steps installed the apps, aps/images/nextcloud/browser-texts.php builds the browser's
texts.
"""

import contextlib
import html
import http.client
import json
import math
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import ClassVar

import copies
import others
import ports

CREDENTIAL = Path("/var/lib/aps-conecta/name-service.json")
# The staff's files folder the mastercontainer passes to AIO as NEXTCLOUD_DATADIR: written here, read by the bundle's
# mastercontainer start (aps/bootstrap/mastercontainer.sh) at every start of the mastercontainer.
FILES_FOLDER = Path("/var/lib/aps-conecta/files-folder")
START = (
    Path(__file__).resolve().parent.parent / "bootstrap" / "mastercontainer.sh"
)  # in the unpacked bundle
AIO_BACK = (
    5 * 60
)  # seconds AIO's page may take to answer again once the mastercontainer started again
WWW_DATA = 33  # the user Nextcloud's container runs as, who owns its data folder (Containers/nextcloud/entrypoint.sh)
UNREACHABLE = (
    "No se pudo conectar con el servicio de nombres de APS Conecta. Revisa la conexión a internet del "
    "servidor y presiona «Reintentar»."
)
LIMITED = (
    "El servicio de nombres de APS Conecta limita las direcciones que se obtienen desde una misma red cada día y "
    "cada semana. Presiona «Reintentar» más tarde."
)
REFUSED = "El servicio de nombres de APS Conecta rechazó la solicitud (HTTP {code}). Contacta a APS Conecta."
SUITE_DOWN = "El contenedor maestro de la suite no responde. Revisa que Docker esté en marcha y presiona «Reintentar»."
AIO_FAILED = "El contenedor maestro de la suite no se pudo volver a crear."
MOUNT_FAILED = (
    "No se pudo montar el disco {} en {}. Revisa que siga conectado y presiona «Reintentar»; si vuelve a "
    "ocurrir, contacta a APS Conecta."
)
UNMOUNT_FAILED = "El disco {} sigue montado en {}. Pide ayuda a APS Conecta."
REMOTE = {  # why another computer can't take AIO's backup or give its copies, as Borg and SSH answer it
    "unreachable": (
        "El otro computador no responde por SSH en {host}, puerto {port}. Revisa su nombre o dirección, su "
        "puerto y que esté encendido y conectado, y vuelve a probar."
    ),
    "key": (
        "El otro computador no acepta la clave de este servidor para el usuario {user}. Agrega la línea que "
        "aparece junto a los datos de ese computador a ~/.ssh/authorized_keys de ese usuario y vuelve a "
        "probar."
    ),
    "changed": (
        "El computador que responde en {host} no se identifica como antes, y la conexión se detuvo: podría ser otro en "
        "su lugar. Pregunta a quien lo administra si lo cambió o lo reinstaló, y contacta a APS Conecta."
    ),
    "borg": (
        "El otro computador responde, pero no tiene Borg instalado para el usuario {user}. Instala Borg en él y "
        "vuelve a probar."
    ),
    "folder": (
        "La carpeta {folder} del otro computador no se puede usar: no se puede escribir en ella o ya guarda "
        "otros archivos. Elige otra carpeta y vuelve a probar."
    ),
    "empty": (
        "El otro computador responde, pero en su carpeta {folder} no hay copias que el usuario {user} pueda abrir: no "
        "existe, está vacía, guarda otra cosa o no le da acceso. Revisa el usuario y la carpeta en la hoja de "
        "recuperación."
    ),
}


def remote_failure(said):
    """Why the other computer did not do what Borg asked over SSH, a key of REMOTE, by what both printed: "empty" when
    there is no repository to open, "folder" for any other reason of Borg's."""
    said = said.lower()  # SSH's own failures first: Borg asks «Is borg working on the server?» after any of them
    return next(
        (
            why
            for why, signs in REMOTE_SIGNS
            if any(re.search(sign, said) for sign in signs)
        ),
        "folder",
    )


def remote_refusal(why, repo):
    """The Spanish reason, as RemoteRefusal, why the other computer can't take AIO's backup or give its copies: why, a
    key of REMOTE."""
    user, host, port, folder = re.fullmatch(
        r"ssh://([^@]+)@([^:]+):(\d+)(/.*)", repo
    ).groups()
    return RemoteRefusal(
        REMOTE[why].format(user=user, host=host, port=port, folder=folder)
    )


# What SSH and Borg say of each failure, as patterns searched in their words in lower case.
REMOTE_SIGNS = (
    ("key", (r"permission denied \(publickey",)),
    ("changed", ("host key verification failed",)),
    (
        "unreachable",
        (
            "connection refused",
            "could not resolve",
            "no route to host",
            "timed out",
            "network is unreachable",
            r"connection (closed|reset) by \S+ port",  # before login; Borg's own hint names no port
        ),
    ),
    ("borg", ("command not found", "borg: not found", "is borg working")),
    (
        "empty",
        (
            "does not exist",
            "is not a valid repository",
            "path not allowed",
            "permission denied: '",
        ),
    ),
)
UNWRITABLE = (
    "No se pudo escribir en {}, el destino de la copia de seguridad. Revisa que el disco esté conectado y "
    "presiona «Reintentar», o elige otro destino en «Almacenamiento»."
)
FILES_FAILED = (
    "No se pudo preparar la carpeta {} para los archivos del personal. Presiona «Reintentar»; si vuelve a "
    "ocurrir, contacta a APS Conecta."
)
FILES_STAY = (
    "AIO ya guarda los archivos del personal en {}, y la suite no los mueve a {}. Revisa que el disco de los "
    "archivos siga montado donde estaba y presiona «Reintentar»; si vuelve a ocurrir, contacta a APS "
    "Conecta."
)
FREED = "freed {} with the credential AIO's restore brought back"  # the journal's line, which the restore run reads
OWN_VOLUME = (
    "su propio volumen"  # where AIO keeps the staff's files without NEXTCLOUD_DATADIR
)
# That volume's folder, as Docker lists it, and a Nextcloud data folder's marks, as AIO's backup checks them.
OWN_FOLDER = '{{if eq .Name "nextcloud_aio_nextcloud_data"}}{{.Mountpoint}}{{end}}'
DATA_MARKS = (".ncdata", ".ocdata")
# AIO's volume with the dump of Nextcloud's database, and the start of the connector's Model in it, a row of oc_appconfig.
DUMP_VOLUME = "nextcloud_aio_database_dump"
MODEL_ROW = b"integration_openai\tdefault_completion_model_id\t"
SUITE_REFUSED = (
    "El contenedor maestro de la suite rechazó la instalación (HTTP {code}). Presiona «Reintentar»; si "
    "vuelve a ocurrir, contacta a APS Conecta."
)
NOT_STARTED = (
    "El contenedor maestro no logró iniciar todos los contenedores de la suite. Presiona «Reintentar»; si "
    "vuelve a ocurrir, contacta a APS Conecta."
)
NEXTCLOUD_DOWN = (
    "El contenedor de Nextcloud no responde. Presiona «Reintentar»; si vuelve a ocurrir, contacta a APS "
    "Conecta."
)
OCC_FAILED = "Nextcloud no pudo completar «occ {}». Presiona «Reintentar»; si vuelve a ocurrir, contacta a APS Conecta."
DOWNLOAD_RETRIES = (
    5,
    15,
    30,
)  # seconds before each new try of a GitHub download GitHub itself failed
GITHUB_FAILED = (
    "No se pudo descargar {} desde GitHub. Revisa la conexión a internet del servidor y presiona "
    "«Reintentar»; si vuelve a ocurrir, contacta a APS Conecta."
)
GITHUB_LIMITED = (
    "GitHub limitó las consultas de este servidor al pedir {}. Presiona «Reintentar» en una hora; si "
    "vuelve a ocurrir, contacta a APS Conecta."
)
GROUP_ADMIN_FAILED = (
    "Nextcloud no pudo revisar ni asignar los administradores de grupo de las cuentas de cargo. "
    "Presiona «Reintentar»; si vuelve a ocurrir, contacta a APS Conecta."
)
UNPACK_FAILED = (
    "Nextcloud no pudo recibir los archivos de la aplicación. Presiona «Reintentar»; si vuelve a ocurrir, "
    "contacta a APS Conecta."
)
TEXTS_FAILED = (
    "No se pudieron preparar los textos de APS Conecta Gestión en el servidor de aplicaciones. Presiona "
    "«Reintentar»; si vuelve a ocurrir, contacta a APS Conecta."
)
CALENDAR_FAILED = "Nextcloud no pudo preparar el calendario «{}». Presiona «Reintentar»; si vuelve a ocurrir, contacta a APS Conecta."
NO_BACKUP_PASSWORD = (
    "El contenedor maestro de la suite aún no tiene la contraseña de cifrado de las copias de "
    "seguridad, que el archivo de contraseñas debe incluir. Presiona «Reintentar»; si vuelve a "
    "ocurrir, contacta a APS Conecta."
)
MASTERCONTAINER = "nextcloud-aio-mastercontainer"
ENTRANCE = "nextcloud-aio-entrance"
BORGBACKUP = "nextcloud-aio-borgbackup"  # AIO's backup container
NEXTCLOUD = "nextcloud-aio-nextcloud"
DOWN = {MASTERCONTAINER: SUITE_DOWN, NEXTCLOUD: NEXTCLOUD_DOWN}
AIO_DATA = "/mnt/docker-aio-config/data"  # in the mastercontainer: AIO's settings and its other files
AIO_CONFIG = (
    f"{AIO_DATA}/configuration.json"  # AIO's settings, its passphrase among them
)
AIO_BACKUP_TIME = (
    f"{AIO_DATA}/daily_backup_time"  # the nightly backup's time, then its switches
)
# AIO's key for remote backups, as its borg container sees the mastercontainer's volume (Containers/borgbackup/start.sh)
AIO_VOLUME = "/nextcloud_aio_volumes/nextcloud_aio_mastercontainer"
AIO_IN_BORG = f"nextcloud_aio_mastercontainer:{AIO_VOLUME}"  # that volume there, as `docker run` mounts it
BORG_KEY = f"{AIO_VOLUME}/data/id_borg"
# How each computer AIO's key was tried on identified itself; named as the key is, a restore leaves it alone too.
BORG_HOSTS = f"{BORG_KEY}.hosts"
# SSH as Borg runs it in the thin Borg image: a computer is taken as it identifies itself the first time and refused once
# that changes. SSH says its failures on the container's own stderr, for Borg may end before it passes them on.
BORG_RSH = (
    f"ssh -E /proc/1/fd/2 -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile={BORG_HOSTS} -o BatchMode=yes "
    f"-o ConnectTimeout=20 -i {BORG_KEY}"
)
BORG_HOME = "nextcloud_aio_backup_cache:/root"  # the home of AIO's borg container, and with it what its SSH knows
BORG_HOME_HOSTS = "/root/.ssh/known_hosts"  # there
# The same for a computer known already, to ours or to AIO's: any other is refused. SSH takes each option's first value.
BORG_RSH_KNOWN = (
    f'ssh -o StrictHostKeyChecking=yes -o "UserKnownHostsFile={BORG_HOSTS} {BORG_HOME_HOSTS}"'
    + BORG_RSH.removeprefix("ssh")
)
IMAGES = (
    Path(__file__).resolve().parent.parent / "images.lock"
)  # the bundle's pins, the thin Borg image among them
AIO_AUTHORITY = "/mnt/docker-aio-config/caddy-internal/pki/authorities/local/root.crt"  # signs AIO's page certificate
OFFICE_SUITES = {
    "collabora",
    "onlyoffice",
    "eurooffice",
}  # AIO's office suites, one choice among them
OLLAMA = (
    "nextcloud-aio-ollama"  # «IA»'s container, as community-containers/ollama names it
)
OLLAMA_URL = (
    f"http://{OLLAMA}:11434/"  # Ollama, as Nextcloud reaches it inside the suite
)
OLLAMA_API = OLLAMA_URL + "api/"  # Ollama's own API
SPEECH = "nextcloud-aio-speech"  # the Speech model's container, as community-containers/speech names it
IA_READER = "nextcloud-aio-reader"  # the reader's containers, as community-containers/reader names them: the one
IA_READER_PARSER = "nextcloud-aio-reader-parser"  # that answers, and the one that opens the files, without a network
OLLAMA_FAILED = "«IA» no pudo {}. Presiona «Reintentar»; si vuelve a ocurrir, contacta a APS Conecta."
ANSWER_WAIT = 10 * 60  # seconds a model may take to load and give its first word


def threaded(model):
    """The model the connector answers with: the release's pin under our suffix, which the suite builds on the
    server from the pin — its weights, a manifest of this server alone — carrying the CPUs the suite may run on as
    its thread count. The engine's runner uses as many threads as the CPUs it can see unless the model says how
    many, and no limit on its container changes what it counts, so the thread count travels with the model."""
    return f"{model}-aps"


def delegated(suite, administration, group):
    """Whether the group holds an app's administration, by its settings class, as occ shows it."""
    for section in json.loads(suite.occ("admin-delegation:show", "--output=json")):
        for setting in section["settings"]:
            if setting["className"] == administration:
                groups = setting["delegatedGroups"]
                # occ sorts the groups and keeps their keys: PHP writes an object once their order changed.
                return group in (
                    groups.values() if isinstance(groups, dict) else groups
                )
    return False


# The cgroup's own memory limit, as the wizard's process reads it: v2's memory.max, v1's memory.limit_in_bytes.
CGROUPS = ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes")


def cgroup_limit():
    """The memory limit the wizard's cgroup mount reads, in bytes, or None when it names none (v2's "max"): a
    limited container under a cgroup namespace, an LXD box among them, reads its own limit through it."""
    for path in CGROUPS:
        try:
            held = Path(path).read_text(encoding="ascii").strip()
        except OSError:
            continue
        if held.isdigit():
            return int(held)
    return None


def kernel_text(path):
    """What the kernel says in a file of its own, or "" when it has none."""
    try:
        return path.read_text(encoding="ascii").strip()
    except (OSError, ValueError):
        return ""


def nvidia_ready():
    """Whether Docker reaches the server's NVIDIA GPU: its driver is loaded and the NVIDIA Container Toolkit's runtime is
    there."""
    if not NVIDIA_DEVICE.exists():
        return False
    try:
        info = subprocess.run(
            ["docker", "info", "--format", "{{json .Runtimes}}"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        return "nvidia" in json.loads(info.stdout or "{}")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return False


def nvidia_memory_gib():
    """The memory of the server's first NVIDIA GPU, the one AIO gives, as its driver reports it, or 0 when it reports
    none."""
    with contextlib.suppress(
        OSError, ValueError, IndexError, subprocess.SubprocessError
    ):
        query = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        )
        return math.ceil(int(query.stdout.split()[0]) / 1024)
    return 0


def dedicated_gpus():
    """The server's dedicated AMD and Intel GPUs, as gpu() answers one. An integrated AMD GPU is the one whose sensors
    read the voltage it shares with the processor (in1), and an integrated Intel one sits at an address of its own.
    AMD's memory is the kernel's figure, 0 when it gives none; the kernel gives none of Intel's."""
    for card in DRM.glob("renderD*/device"):
        maker = kernel_text(card / "vendor")
        if maker == AMD_PCI and not any(card.glob("hwmon/hwmon*/in1_label")):
            held = kernel_text(card / "mem_info_vram_total")
            memory = math.ceil(int(held) / 2**30) if held.isdigit() else 0
            yield {"vendor": "amd", "memory_gib": memory}
        elif maker == INTEL_PCI and card.resolve().name != INTEL_INTEGRATED:
            yield {"vendor": "intel", "memory_gib": 0}


def total_memory():
    """The memory /proc/meminfo reports, in bytes, or None when it names no total."""
    for line in Path("/proc/meminfo").read_text(encoding="ascii").splitlines():
        if line.startswith("MemTotal:"):
            return int(line.split()[1]) * 1024
    return None


NVIDIA_DEVICE = Path("/dev/nvidia0")  # an NVIDIA GPU, once its driver is loaded
RENDER_DEVICES = "/dev/dri"  # the kernel's folder of render devices
DRM = Path("/sys/class/drm")  # the kernel's folder of GPUs
PCI = Path("/sys/bus/pci/devices")  # the kernel's folder of the server's cards
NVIDIA_PCI, AMD_PCI, INTEL_PCI = "0x10de", "0x1002", "0x8086"  # the PCI vendors
DISPLAY_CLASS = "0x03"  # a graphics card's PCI class starts so
INTEL_INTEGRATED = "0000:00:02.0"  # the PCI address of every Intel integrated GPU
# The folder whose filesystem is the system disk: Docker's storage, or /var/lib before Docker exists, as the bootstrap's
# disk check reads it.
DOCKER_STORAGE = ("/var/lib/docker", "/var/lib")
# A disk below this size is a boot, BIOS or extended partition rather than one to keep data on.
SMALLEST_DISK = 10**9
BOOT = {"/boot", "/boot/efi", "/efi"}
# What lsblk lists that holds no filesystem of its own: swap, and the members its LVM volumes, software RAID, encrypted
# volumes and ZFS pools are made of, which lsblk lists in turn.
NOT_FILESYSTEMS = {
    "swap",
    "LVM2_member",
    "linux_raid_member",
    "crypto_LUKS",
    "zfs_member",
}
# The read-only mount, replaying no journal, that reads the free space of a Linux filesystem nobody has mounted: nothing
# is written to the disk.
READ_ONLY = {"ext4": "ro,noload", "xfs": "ro,norecovery", "btrfs": "ro,nologreplay"}
# Where the wizard looks at copies: their folder as it is (`from`), seen read-only through an overlay (`copies`) that
# keeps in `upper` what Borg writes to open a repository, its lock above all. It exists while the wizard looks.
VIEW = Path("/var/lib/aps-conecta/copies-view")
# In VIEW, what AIO's test and its restore need undone: `touched`, with NEW in it when AIO had no settings before; and
# `testing`, while AIO starts either, which it finishes even when nobody waits for it any more.
TOUCHED, TESTING, NEW = "touched", "testing", "new"
READER = "aps-conecta-copies"  # the container that reads them
SRV = Path("/srv")  # where an uninstall keeps what was on the system's own disk
MOUNTS = "/mnt/aps-conecta"  # where a disk the port mounts for good is mounted, under its filesystem's UUID
FSTAB = Path("/etc/fstab")  # what the server mounts at boot
# How AIO's start answer ends once every container started (DockerController::getStreamingResponseHtmlEnd); when one
# fails, it stops short or Slim's error page follows.
STARTED = "</body>\n</html>"
# How that answer says AIO begins to download a container's image, after AIO's name for it, HTML-escaped
# (DockerActionManager::PullImage, written by DockerController::getAddToStreamingResponseBody; the gates hold AIO to
# this text). A progress mark, <span class='progress-indicator'></span>, follows every few seconds while the download
# moves, then «Iniciando el contenedor» once AIO created the container.
DOWNLOADING = "Descargando la imagen"
DOWNLOAD_LINE = re.compile(rf"<div>([^<]*): {DOWNLOADING}</div>")


class Taken(Exception):
    """Another installation holds the name."""


class Unreachable(Exception):
    """The name service, the internet or a container of the suite did not do what was asked; the Spanish message says
    why."""

    def __init__(self, message=UNREACHABLE):
        super().__init__(message)


class Unanswered(Unreachable):
    """The name service was asked, and nothing tells whether it did it."""


class RemoteRefusal(Unreachable):
    """The other computer does not take AIO's backup or give its copies; the Spanish message says why."""


class Restored(Exception):
    """AIO holds another centre's name, which its first-run restore brought back from a backup (#246)."""

    def __init__(self, name):
        super().__init__(name)
        self.name = name


class Stale(Unreachable):
    """The name service does not know the credential sent: its name was freed, or it never held one."""

    def __init__(self):
        super().__init__(REFUSED.format(code=401))


# AIO's first-run setup (so its passphrase exists), then the name as its domain (the claim vouches for it), our
# Caddy image as the reverse proxy and, among AIO's secrets, the values community-containers/caddy/caddy.json passes
# it. The values arrive on stdin only.
CONFIGURE = r"""
ini_set('display_errors', 'stderr');
require '/var/www/docker-aio/php/vendor/autoload.php';
$container = \AIO\DependencyInjection::GetContainer();
$container->get(\AIO\Data\Setup::class)->Setup();
$config = $container->get(\AIO\Data\ConfigurationManager::class);
$in = json_decode(stream_get_contents(STDIN), true, 4, JSON_THROW_ON_ERROR);
$config->aioCommunityContainers = ['caddy'];
$config->setDomain($in['domain'], true);
(function (array $values): void {
    $this->set('secrets', array_merge($this->get('secrets', []), $values));
})->call($config, $in['secrets']);
"""

# AIO's backup destination, a folder or an ssh:// repository, set as its page sets it (ConfigurationController), from
# stdin's JSON. A new destination once one was set goes through AIO's own reset first,
# which also removes borg.config, so its first backup starts a repository there, as AIO's page does after «Reset backup
# location».
BACK_UP = r"""
ini_set('display_errors', 'stderr');
require '/var/www/docker-aio/php/vendor/autoload.php';
$config = \AIO\DependencyInjection::GetContainer()->get(\AIO\Data\ConfigurationManager::class);
$in = json_decode(stream_get_contents(STDIN), true, 4, JSON_THROW_ON_ERROR);
$held = $config->borgBackupHostLocation !== '' ? $config->borgBackupHostLocation : $config->borgRemoteRepo;
if ($held !== '' && $held !== $in['destination']) {
    $config->deleteBorgBackupLocationItems();
}
$remote = str_starts_with($in['destination'], 'ssh://');
$config->setBorgLocationVars($remote ? '' : $in['destination'], $remote ? $in['destination'] : '');
if ($in['kept']) {  // a repository already in place: marked as backupscript.sh marks one it made
    touch(\AIO\Data\DataConst::GetBackupKeyFile());
}
"""


# AIO's first-run setup, which gives its page the passphrase that signs in, before «Dirección» sets the name, and the
# suite's network, which AIO's borg container needs. Opening the page after login would make it too, but also start AIO's
# domain check.
SET_UP = r"""
ini_set('display_errors', 'stderr');
require '/var/www/docker-aio/php/vendor/autoload.php';
$container = \AIO\DependencyInjection::GetContainer();
$container->get(\AIO\Data\Setup::class)->Setup();
$container->get(\AIO\Docker\DockerActionManager::class)->ConnectMasterContainerToNetwork();
"""


# AIO's own reset, which deletes the borg container, whose settings hold the key, its cache and the location, then the
# key and the mode of the test. After a restore AIO also holds what the copy brought of the server it is of: the time of
# its nightly backup, which would run before «Instalar», and, when a cut left it, its files folder.
FORGET_COPIES = r"""
ini_set('display_errors', 'stderr');
require '/var/www/docker-aio/php/vendor/autoload.php';
$container = \AIO\DependencyInjection::GetContainer();
$container->get(\AIO\Docker\DockerActionManager::class)->deleteBorgBackupConfig();
$config = $container->get(\AIO\Data\ConfigurationManager::class);
$config->startTransaction();
$config->borgRestorePassword = '';
$config->instanceRestoreAttempt = false;
$config->backupMode = '';
(function (): void {
    $this->set('nextcloud_datadir', (string)getenv('NEXTCLOUD_DATADIR'));
})->call($config);
$config->commitTransaction();
$config->deleteDailyBackupTime();
"""


# AIO's nightly backup's time, from stdin's JSON, set as its page sets it, with the success notification and the
# automatic updates on, unless an administrator paused them or, when AIO held no time, the JSON says they were.
NIGHTLY_BACKUP = r"""
ini_set('display_errors', 'stderr');
require '/var/www/docker-aio/php/vendor/autoload.php';
$in = json_decode(stream_get_contents(STDIN), true, 4, JSON_THROW_ON_ERROR);
$settings = \AIO\DependencyInjection::GetContainer()->get(\AIO\Data\ConfigurationManager::class);
// AIO holds the switch with the backup's time: without one nobody has paused the updates here yet.
$settings->setDailyBackupTime($in['time'], $settings->getDailyBackupTime() === '' ? $in['updates'] : $settings->areAutomaticUpdatesEnabled(), true);
"""


# AIO's backup encryption password, made as AIO makes it for its borg container when it has none yet: before
# «Instalar» AIO has created no container, so the other computer's test makes it, and AIO's first backup uses it.
BACKUP_ENCRYPTION = r"""
ini_set('display_errors', 'stderr');
require '/var/www/docker-aio/php/vendor/autoload.php';
echo \AIO\DependencyInjection::GetContainer()->get(\AIO\Data\ConfigurationManager::class)
    ->getAndGenerateSecret('BORGBACKUP_PASSWORD');
"""


# «IA»'s switch of its community containers (community-containers/ollama, speech and reader),
# from the JSON object on stdin: on, the named container joins AIO's community containers — with AIO's NVIDIA switch
# as the GPU found asks and the settings its definition takes, such as its memory cap, among AIO's secrets — and AIO's
# own code recreates and starts it, as AIO's start does; off, it stops, AIO removes it, keeping its volume, and it
# leaves the list. AIO's start, every night too, then starts it with the suite only while it is listed.
SWITCH_CONTAINER = r"""
ini_set('display_errors', 'stderr');
require '/var/www/docker-aio/php/vendor/autoload.php';
$di = \AIO\DependencyInjection::GetContainer();
$config = $di->get(\AIO\Data\ConfigurationManager::class);
$docker = $di->get(\AIO\Docker\DockerActionManager::class);
$fetcher = $di->get(\AIO\ContainerDefinitionFetcher::class);
$in = json_decode(stream_get_contents(STDIN), true, 4, JSON_THROW_ON_ERROR);
$name = $in['container'];
// what the mastercontainer's start tells AIO, which `docker exec` does not hear and AIO keeps in its settings
putenv('NEXTCLOUD_ENABLE_DRI_DEVICE=' . (is_dir('/dev/dri') ? 'true' : 'false'));
$id = 'nextcloud-aio-' . $name;
$others = array_values(array_filter($config->aioCommunityContainers, fn($c) => $c !== '' && $c !== $name));
if (in_array($name, $config->aioCommunityContainers, true)) {
    $container = $fetcher->GetContainerById($id);
    foreach ([$id, ...$container->dependsOn] as $part) {  // the reader's parser stops after its supervisor
        $container = $fetcher->GetContainerById($part);
        $docker->StopContainer($container);
        $docker->DeleteContainer($container);
    }
}
if ($name === 'ollama') {  // the Speech model, switched after it, gets the GPU by the same switch; the reader never
    // AIO's own code reads this switch while it creates the container, and the value it stores must read back a
    // string ('true' or none), for a boolean breaks the getter's type and AIO's start with it.
    (function (bool $gpu): void {
        $this->set('enable_nvidia_gpu', $gpu ? 'true' : '');
    })->call($config, $in['on'] && $in['nvidia']);
}
if (!$in['on']) {
    $config->aioCommunityContainers = $others;
    exit(0);
}
if (isset($in['secrets'])) {
    (function (array $secrets): void {
        $this->set('secrets', array_merge($this->get('secrets', []), $secrets));
    })->call($config, $in['secrets']);
}
$config->aioCommunityContainers = [...$others, $name];
foreach ([...$fetcher->GetContainerById($id)->dependsOn, $id] as $part) {
    $container = $fetcher->GetContainerById($part);
    $docker->CreateVolumes($container);
    $docker->PullImage($container, true);
    $docker->CreateContainer($container);
    $docker->StartContainer($container);
    $docker->ConnectContainerToNetwork($container);
}
"""


# AIO's own stop, for whoever has the suite (Containers/mastercontainer/suite-back.sh), or a line that says who has it.
STOP = """source /suite-back.sh && { take_suite now 'el instalador' || exit 0; } \\
  && php /var/www/docker-aio/php/src/Cron/StopContainers.php > /dev/null"""


# Waits for nobody: a line that says who has the suite, or «held», and then the suite is this server's start's until its
# stdin closes. The night's lock file is there before the night has the suite, and after a cut.
TURN = """source /suite-back.sh && { [ ! -f "$NIGHT_LOCK" ] || { busy_with "$NIGHTLY"; exit; }; } \\
  && take_suite now 'el inicio del servidor' && echo held && exec cat"""


# The containers AIO's page lists (all but its own helpers), with AIO's reading of their state: stopped, starting
# (its port does not answer yet, or the Entrance's health check does not pass) or running.
CONTAINERS = r"""
ini_set('display_errors', 'stderr');
require '/var/www/docker-aio/php/vendor/autoload.php';
$definition = \AIO\DependencyInjection::GetContainer()->get(\AIO\ContainerDefinitionFetcher::class);
$listed = [];
foreach ($definition->FetchDefinition() as $c) {
    if (!$c->hideFromList) {
        $listed[] = ['id' => $c->identifier, 'name' => $c->displayName, 'state' => $c->GetStartingState()->value];
    }
}
echo json_encode($listed, JSON_THROW_ON_ERROR);
"""


# In the Nextcloud container, the account $1 named $2, unless it exists, with the first password on stdin, which occ
# reads from its environment.
ADD_USER = r"""
set -eu
php /var/www/html/occ --no-ansi user:info "$1" > /dev/null 2>&1 && exit 0
OC_PASS=$(cat)
export OC_PASS
php /var/www/html/occ --no-ansi --no-interaction user:add --password-from-env --display-name="$2" "$1" > /dev/null
"""


# In the Nextcloud container, through Nextcloud's sub-admin API, as occ has no command for group admins: the account
# $argv[1] is a group admin of exactly the groups the further arguments name.
GROUP_ADMIN = r"""
require '/var/www/html/lib/base.php';
$groups = \OCP\Server::get(\OCP\IGroupManager::class);
$subAdmin = $groups->getSubAdmin();
$user = \OCP\Server::get(\OCP\IUserManager::class)->get($argv[1]);
$wanted = array_slice($argv, 2);
if ($user === null) {
    exit(1);
}
foreach ($subAdmin->getSubAdminsGroups($user) as $group) {
    if (!in_array($group->getGID(), $wanted, true)) {
        $subAdmin->deleteSubAdmin($user, $group);
    }
}
foreach ($wanted as $gid) {
    $group = $groups->get($gid);
    if ($group === null) {
        exit(1);
    }
    if (!$subAdmin->isSubAdminOfGroup($user, $group)) {
        $subAdmin->createSubAdmin($user, $group);
    }
}
"""


# In the Nextcloud container, through Nextcloud's sub-admin API: each group admin's groups, as a JSON object by its
# username.
GROUP_ADMINS = r"""
require '/var/www/html/lib/base.php';
$groups = \OCP\Server::get(\OCP\IGroupManager::class);
$admins = [];
foreach ($groups->search('') as $group) {
    foreach ($groups->getSubAdmin()->getGroupsSubAdmins($group) as $user) {
        $admins[$user->getUID()][] = $group->getGID();
    }
}
echo json_encode((object) $admins, JSON_THROW_ON_ERROR);
"""


# In the Nextcloud container, through its CalDAV backend, as occ neither shares nor publishes a calendar: the calendar $name
# of the account $owner, which the group $group edits, with a public read-only link. With days on stdin it makes what is
# missing: the calendar with every day in one transaction, so a run cut short leaves none and a calendar that is there
# gets no day; the share; and the link. It prints whether the group edits it and its link, '' without one.
CALENDAR = r"""
require '/var/www/html/lib/base.php';
\OCP\Server::get(\OCP\App\IAppManager::class)->loadApp('dav');
[, $owner, $name, $group] = $argv;
$days = json_decode(stream_get_contents(STDIN), true);
$principal = "principals/users/$owner";
$dav = \OCP\Server::get(\OCA\DAV\CalDAV\CalDavBackend::class);
if ($days && !$dav->getCalendarByUri($principal, $owner)) {
    $db = \OCP\Server::get(\OCP\IDBConnection::class);
    $db->beginTransaction();
    $id = $dav->createCalendar($principal, $owner, ['{DAV:}displayname' => $name]);
    foreach ($days as $day) {
        $file = new \Sabre\VObject\Component\VCalendar();
        $event = $file->add('VEVENT', [
            'UID' => $day['id'],
            'SUMMARY' => $day['name'],
            'RRULE' => $day['rrule'],
            'DESCRIPTION' => "Fuente: {$day['source']}",
            'URL' => $day['source'],
            'TRANSP' => 'TRANSPARENT',  // the day leaves a jefatura free
        ]);
        foreach (['DTSTART' => $day['start'], 'DTEND' => $day['end']] as $property => $date) {
            $event->add($property, str_replace('-', '', $date), ['VALUE' => 'DATE']);
        }
        $dav->createCalendarObject($id, "{$day['id']}.ics", $file->serialize());
    }
    $db->commit();
}
$row = $dav->getCalendarByUri($principal, $owner);
if (!$row) {
    exit('{"shared": false, "link": ""}');
}
$calendar = new \OCA\DAV\CalDAV\Calendar(
    $dav,
    $row,
    \OCP\Server::get(\OCP\L10N\IFactory::class)->get('dav'),
    \OCP\Server::get(\OCP\IConfig::class),
    \OCP\Server::get(\Psr\Log\LoggerInterface::class),
);
$editors = "principal:principals/groups/$group";
$shared = fn() => in_array([$editors, false], array_map(fn($s) => [$s['href'], $s['readOnly']], $calendar->getShares()));
if ($days && !$shared()) {
    $dav->updateShares($calendar, [['href' => $editors, 'readOnly' => false]], []);
}
$token = $dav->getPublishStatus($calendar) ?: ($days ? $dav->setPublishStatus(true, $calendar) : '');
$urls = \OCP\Server::get(\OCP\IURLGenerator::class);
echo json_encode([
    'shared' => $shared(),
    'link' => $token ? $urls->getAbsoluteURL("/remote.php/dav/public-calendars/$token?export") : '',
], JSON_THROW_ON_ERROR);
"""


# In the Nextcloud container, the app $1's tarball, in base64 on stdin, in place of any copy in custom_apps.
UNPACK = """set -eu
rm -rf "/var/www/html/custom_apps/${1:?}"
base64 -d | tar -xzf - -C /var/www/html/custom_apps"""


def downloads(listed, downloading):
    """A reader of AIO's start answer, given its text so far each time more arrives: it hands `downloading` each
    container of `listed`, as `containers` lists them, whose image AIO begins to download, once and in turn."""
    by_name, told = {c["name"]: c for c in listed}, 0

    def read(text):
        nonlocal told
        found = DOWNLOAD_LINE.findall(text)
        for name in found[told:]:
            if (container := by_name.get(html.unescape(name))) is not None:
                downloading(container)
        told = len(found)

    return read


def exec_prefix(container, interactive):
    """The `docker exec` words that run a command in the container as its web user, keeping stdin open when
    `interactive`."""
    flag = ["--interactive"] if interactive else []
    return ["docker", "exec", *flag, "--user", "www-data", container]


def host(*command, failed, timeout=120):
    """What a command on this server printed; a failure logs its errors only and is Unreachable with `failed`."""
    try:
        run = subprocess.run(
            command, capture_output=True, text=True, timeout=timeout, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        print(f"{command[0]}: {error}", file=sys.stderr)
        raise Unreachable(failed) from error
    if run.returncode:
        print(f"{' '.join(command[:2])}: {run.stderr[-2000:]}", file=sys.stderr)
        raise Unreachable(failed)
    return run.stdout


def space(folder):
    """The size and free space, in bytes, of the filesystem a folder is on, as the bootstrap's disk check counts it:
    what anyone but root may still use."""
    stat = os.statvfs(folder)
    return {
        "size": stat.f_blocks * stat.f_frsize,
        "free": stat.f_bavail * stat.f_frsize,
    }


@contextlib.contextmanager
def read_only(device, filesystem, options):
    """A temporary folder where the filesystem nobody has mounted is mounted read-only, unmounted at once afterwards; None
    when the mount fails. The folder goes only once it is empty again: rmdir never reaches into a disk still mounted
    there."""
    folder = tempfile.mkdtemp(prefix="aps-disk-")
    try:
        mount = subprocess.run(
            ["mount", "-t", filesystem, "-o", options, device, folder],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if mount.returncode != 0:
            yield None
            return
        try:
            yield folder
        finally:
            subprocess.run(
                ["umount", folder], capture_output=True, timeout=60, check=True
            )
    finally:
        os.rmdir(folder)


def mounted(folder):
    """Whether something is mounted at the folder, a folder of the same filesystem too, which os.path.ismount misses."""
    return (
        subprocess.run(["mountpoint", "--quiet", str(folder)], check=False).returncode
        == 0
    )


def unmounted_free(device, filesystem):
    """The free space of a Linux filesystem nobody has mounted, through a read-only mount that replays no journal; None
    for any other filesystem, or when the mount fails."""
    if filesystem not in READ_ONLY:
        return None
    with read_only(device, filesystem, READ_ONLY[filesystem]) as folder:
        return folder and space(folder)["free"]


def boot_entry(disk, point):
    """The /etc/fstab line that mounts the disk at the point, by its filesystem's UUID, at every boot: a missing disk
    neither stops nor holds up the boot, and Docker starts after it."""
    return (
        f"UUID={disk['id']} {point} {disk['filesystem']} "
        "defaults,nofail,x-systemd.device-timeout=10s,x-systemd.before=docker.service 0 2\n"
    )


def write_root_only(path, text):
    """Replace the file with `text`, readable by its owner (root, on the server) alone."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    with os.fdopen(
        os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8"
    ) as fh:
        fh.write(text)
    os.replace(tmp, path)


class AioPage:
    """AIO's own page on this host's loopback, driven as its interface drives it from a same-origin browser: the login
    form, then the forms its page posts with the session's CSRF token. Its certificate is trusted only if AIO's internal
    authority signed it."""

    def __init__(self, authority, host):
        self.context = ssl.create_default_context(cadata=authority)
        self.context.check_hostname = (
            False  # the loopback address: the authority alone vouches for the page
        )
        self.host = host  # what AIO records as its own address (AIO_URL), as a browser's address bar would
        self.cookie = ""
        self.csrf = {}

    def request(self, method, path, form=None, timeout=60, each=None):
        """The status and text AIO answers; `each`, if given, gets the text so far each time more of it arrives."""
        headers = {"Host": self.host, "Sec-Fetch-Site": "same-origin"}
        if self.cookie:
            headers["Cookie"] = self.cookie
        body = None
        if form is not None:
            body = urllib.parse.urlencode({**self.csrf, **form})
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        connection = http.client.HTTPSConnection(
            "127.0.0.1", ports.of("aio"), context=self.context, timeout=timeout
        )
        try:
            connection.request(method, path, body, headers)
            response = connection.getresponse()
            data = b""
            while chunk := response.read1():
                data += chunk
                if each:
                    each(data.decode(errors="replace"))
            text = data.decode(errors="replace")
        except (OSError, http.client.HTTPException) as error:
            print(f"AIO {path}: {error}", file=sys.stderr)
            raise Unreachable(SUITE_DOWN) from error
        finally:
            connection.close()
        for cookie in response.headers.get_all("Set-Cookie") or ():
            self.cookie = cookie.split(";", 1)[0]  # AIO's one session cookie
        return response.status, text

    def post(self, path, form, expected=201, timeout=60, each=None):
        status, text = self.request("POST", path, form, timeout, each)
        if status == 409:  # AIO's page did nothing, and says why (DockerController.php)
            reason = re.search(r"<div>(.*?)</div>", text)
            raise Unreachable(html.unescape(reason[1]) if reason else SUITE_DOWN)
        if status != expected:
            print(f"AIO {path}: {status} {text[-2000:]}", file=sys.stderr)
            raise Unreachable(SUITE_REFUSED.format(code=status))
        return text

    def log_in(self, passphrase):
        """Sign in with the passphrase."""
        _, page = self.request("GET", "/login")
        self.csrf = dict(
            re.findall(r'name="(csrf_name|csrf_value)" value="([^"]*)"', page)
        )
        self.post("/api/auth/login", {"password": passphrase})


class Suite:
    """The real adapter, driving AIO, the name service and occ on this server."""

    def __init__(self, services, credential=CREDENTIAL):
        """`services` is the release's services.json (aps/release/package.sh): the name service's `url`, the
        `suffix` of its names and the ACME directory, `acme_ca`, the certificates come from."""
        self.services = json.loads(Path(services).read_text(encoding="utf-8"))
        self.suffix = self.services["suffix"]
        self.credential = Path(credential)

    @property
    def test_build(self):
        """Whether this bundle is a test build, as services.json says (package.sh writes it): the wizard lists
        the register's test establishments for the dev sandbox's operator to pick (#214)."""
        return bool(self.services.get("test_build"))

    def call(self, path, body, headers=()):
        """The name service's JSON answer. A name in use is Taken; a credential it does not know is Stale; the claim
        limits, any other refusal or a network failure is Unreachable with its Spanish message, and Unanswered once the
        request may have reached it: a server error or an answer that was lost. Refusals are logged, never a
        credential."""
        request = urllib.request.Request(
            self.services["url"] + path,
            data=json.dumps(body).encode(),
            method="POST",
            headers={
                "Content-Type": "application/json",
                "User-Agent": "aps-conecta-gestion",
                **dict(headers),
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            print(
                f"name service {path}: {error.code} {error.read(500).decode(errors='replace')}",
                file=sys.stderr,
            )
            if error.code == 409:
                raise Taken() from error
            if error.code == 401:
                raise Stale() from error
            if error.code == 429 and path == "/claim":
                raise Unreachable(LIMITED) from error
            if error.code >= 500:
                raise Unanswered() from error
            raise Unreachable(REFUSED.format(code=error.code)) from error
        except (OSError, ValueError, http.client.HTTPException) as error:
            print(f"name service {path}: {error}", file=sys.stderr)
            # urllib wraps what fails until the request is sent
            sent = not isinstance(error, urllib.error.URLError)
            raise (Unanswered if sent else Unreachable)() from error

    def stored(self):
        try:
            return json.loads(self.credential.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None

    def claimed(self):
        """The stored claim's DEIS code and name, or None before the claim."""
        credential = self.stored()
        return credential and {
            "code": credential["username"],
            "name": credential["name"],
        }

    def _release(self, credential):
        """The name service drops the name of the claim whose credential this is, with that credential."""
        self.call(
            "/release",
            {"code": credential["username"]},
            headers=(
                ("X-Api-User", credential["username"]),
                ("X-Api-Key", credential["password"]),
            ),
        )

    def free(self):
        """The machine's own name, freed by the stored claim's credential (#214): the name service drops the
        name's records and the claim, and the stored claim goes. None when this machine holds no name;
        Unreachable when the name service cannot be asked."""
        credential = self.stored()
        if credential is None:
            return None
        self._release(credential)
        self.credential.unlink()
        return credential["name"]

    def _restored_claim(self):
        """What AIO's first-run restore brought back of the previous server's claim (#246): AIO's domain as the
        name, and the claim's DEIS code and password among AIO's secrets, which Suite.claim put there; None while
        this machine stores a claim of its own, and when AIO holds no domain or no such credential."""
        if self.stored() is not None:
            return None
        found = self.mastercontainer(
            "sh", "-c", f"cat {AIO_CONFIG} 2>/dev/null || true"
        )
        config = json.loads(found) if found.strip() else {}
        secrets = config.get("secrets") or {}
        if not config.get("domain") or not all(
            secrets.get(key) for key in ("ACMEDNS_USERNAME", "ACMEDNS_PASSWORD")
        ):
            return None
        return {
            "name": config["domain"],
            "username": secrets["ACMEDNS_USERNAME"],
            "password": secrets["ACMEDNS_PASSWORD"],
        }

    def claim(self, code, name):
        """Claim the DEIS code's name unless a claim is stored, set AIO to the stored claim's name and return it. A
        restored AIO's claim of the same name is freed first with its own credential, and one of another name is
        Restored (#246). The name service answers the name; `name`, the slug table's, is what the fake answers."""
        credential = self.stored()
        if credential is None:
            restored = self._restored_claim()
            if restored and restored["name"] != name:
                raise Restored(restored["name"])
            if restored:
                try:
                    self._release(restored)
                    print(FREED.format(name), file=sys.stderr)
                except Stale:
                    pass  # the previous server, or an earlier try, freed the name already
            credential = self.call("/claim", {"code": code})
            write_root_only(self.credential, json.dumps(credential))
        values = {
            "ACMEDNS_USERNAME": credential["username"],
            "ACMEDNS_PASSWORD": credential["password"],
            "ACMEDNS_SUBDOMAIN": credential["subdomain"],
            "ACMEDNS_SERVER_URL": credential["server_url"],
            "ACME_CA": self.services["acme_ca"],
        }
        self.mastercontainer(
            "php",
            "-r",
            CONFIGURE,
            stdin=json.dumps({"domain": credential["name"], "secrets": values}),
        )
        return credential["name"]

    @staticmethod
    def execute(container, command, stdin="", failed=None, timeout=120):
        """What a command run in the container as its web user printed, within `timeout` seconds. What it printed may
        be a secret and is never logged; a failure logs its errors only and is Unreachable: the container's own message
        when it does not answer, `failed` when the command fails. A command without input gets no stdin: Docker's attach
        now and then loses an empty stdin's close, and a command reading it waits forever (#149)."""
        try:
            run = subprocess.run(
                [*exec_prefix(container, bool(stdin)), *command],
                input=stdin or None,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            print(f"{container} {command[0]}: {error}", file=sys.stderr)
            raise Unreachable(DOWN[container]) from error
        if run.returncode:
            print(f"{container} {command[0]}: {run.stderr}", file=sys.stderr)
            answered = (
                "Error response from daemon" not in run.stderr
                and "No such container" not in run.stderr
            )
            raise Unreachable(failed if failed and answered else DOWN[container])
        return run.stdout

    def mastercontainer(self, *command, stdin="", timeout=120):
        return self.execute(MASTERCONTAINER, command, stdin, timeout=timeout)

    def occ(self, *args, timeout=120):
        """What Nextcloud's command line printed, within `timeout` seconds."""
        return self.execute(
            NEXTCLOUD,
            ("php", "/var/www/html/occ", "--no-ansi", "--no-interaction", *args),
            failed=OCC_FAILED.format(" ".join(args)),
            timeout=timeout,
        )

    def notify(self, subject, message):
        """A notification for each administrator, through AIO's own script; one with the same subject takes its place."""
        self.execute(
            NEXTCLOUD,
            ("bash", "/notify.sh", subject, message),
            failed=OCC_FAILED.format("notification:generate"),
        )

    def browser_texts(self):
        """The browser's texts of the apps Nextcloud holds now, as the image's browser-texts.php builds them from the
        theme folders."""
        self.execute(NEXTCLOUD, ("php", "/browser-texts.php"), failed=TEXTS_FAILED)

    @staticmethod
    def download(url, what, method="GET"):
        """What GitHub serves at the URL, or for HEAD the URL it redirects to; a failure is Unreachable, naming `what`:
        GitHub's rate limit (403 or 429 without a token) asks to retry later. GitHub's own failures now and then (an
        answer of 500 or more, a dropped or timed-out connection) are tried again after each of DOWNLOAD_RETRIES first."""
        request = urllib.request.Request(
            url, method=method, headers={"User-Agent": "aps-conecta-gestion"}
        )
        for wait in (*DOWNLOAD_RETRIES, None):
            try:
                with urllib.request.urlopen(request, timeout=60) as response:
                    return response.geturl() if method == "HEAD" else response.read()
            except (OSError, http.client.HTTPException) as error:
                print(f"GitHub {url}: {error}", file=sys.stderr)
                answered = isinstance(error, urllib.error.HTTPError)
                if wait is None or (answered and error.code < 500):
                    limited = answered and error.code in (403, 429)
                    raise Unreachable(
                        (GITHUB_LIMITED if limited else GITHUB_FAILED).format(what)
                    ) from error
                time.sleep(wait)

    def add_user(self, user, name, password):
        """The account, with its name and first password, unless it exists: an existing account keeps its own."""
        self.execute(
            NEXTCLOUD,
            ("sh", "-c", ADD_USER, "sh", user, name),
            password,
            OCC_FAILED.format(f"user:add {user}"),
        )

    def group_admin(self, user, groups):
        """The account is a group admin of exactly these groups, none for an empty list."""
        self.execute(
            NEXTCLOUD,
            ("php", "-r", GROUP_ADMIN, "--", user, *groups),
            failed=GROUP_ADMIN_FAILED,
        )

    def group_admins(self):
        """Each group admin's groups, by its username."""
        return json.loads(
            self.execute(
                NEXTCLOUD, ("php", "-r", GROUP_ADMINS), failed=GROUP_ADMIN_FAILED
            )
        )

    def calendar(self, owner, name, group, days=()):
        """Whether the group edits the account's calendar (`shared`) and its public `link`, '' without one. With `days`,
        each its id, name, rrule, start, end and source, what is missing is made first; a calendar that is there keeps
        its days."""
        return json.loads(
            self.execute(
                NEXTCLOUD,
                ("php", "-r", CALENDAR, "--", owner, name, group),
                json.dumps(days) if days else "",
                CALENDAR_FAILED.format(name),
            )
        )

    def secrets(self):
        """AIO's passphrase, the first password of the suite's administrator, `admin`, and the backup's encryption
        password, as AIO keeps them here; without the last, Unreachable."""
        config = json.loads(self.mastercontainer("cat", AIO_CONFIG))
        backup_password = config["secrets"].get("BORGBACKUP_PASSWORD")
        if not backup_password:
            raise Unreachable(NO_BACKUP_PASSWORD)
        return {
            "passphrase": config["password"],
            "administrator": config["secrets"]["NEXTCLOUD_PASSWORD"],
            "backup_password": backup_password,
        }

    def _signed_in(self):
        """AIO's page, signed in, with the page after login opened, which joins the mastercontainer to the suite's
        network."""
        page = self._page(self.stored()["name"])
        page.request("GET", "/containers")
        return page

    def _page(self, host):
        """AIO's page as `host`, signed in with the passphrase AIO's first-run setup stored on this server."""
        page = AioPage(
            self.mastercontainer("cat", AIO_AUTHORITY), f"{host}:{ports.of('aio')}"
        )
        page.log_in(json.loads(self.mastercontainer("cat", AIO_CONFIG))["password"])
        return page

    @staticmethod
    def hardware():
        """The CPU cores, the memory and the CPU the Model needs of this server, which runs the suite; the memory in
        GiB, rounded up as the bootstrap's check rounds it — the least of the container's own cgroup limit,
        /proc/meminfo and the physical pages, so a limited container, an LXD box among them, reads its own limit
        and not its host's — and whether the CPU is x86_64 with AVX2, as /proc/cpuinfo's flags report it (every
        core of a server carries the same flags)."""
        memory = min(
            source
            for source in (
                os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES"),
                total_memory(),
                cgroup_limit(),
            )
            if source is not None
        )
        flags = [
            line
            for line in Path("/proc/cpuinfo").read_text(encoding="ascii").splitlines()
            if line.startswith("flags")
        ]
        return {
            "cpus": len(os.sched_getaffinity(0)),
            "memory_gib": (memory + 2**30 - 1) // 2**30,
            "x86_64": os.uname().machine == "x86_64",
            "avx2": bool(flags) and all("avx2" in line.split() for line in flags),
        }

    @staticmethod
    def gpu():
        """The dedicated GPU of this server that the engine is given, as its vendor and its own memory in GiB, which
        the Models are sized to, 0 when it cannot be read: "nvidia" for one that Docker reaches, "amd" or "intel" for
        one with a render device, which the bootstrap hands to AIO, and "nvidia-unready" for an NVIDIA card that
        Docker does not reach, for which AIO's NVIDIA switch stays off. None for no such card: the CPU, integrated
        graphics included. Whether Ollama uses the one it is given is its own to decide."""
        if nvidia_ready():
            return {"vendor": "nvidia", "memory_gib": nvidia_memory_gib()}
        if found := list(dedicated_gpus()):
            return max(found, key=lambda gpu: gpu["memory_gib"])
        for card in PCI.glob("*"):
            if kernel_text(card / "vendor") == NVIDIA_PCI and kernel_text(
                card / "class"
            ).startswith(DISPLAY_CLASS):
                return {"vendor": "nvidia-unready", "memory_gib": 0}
        return None

    @staticmethod
    def disks():
        """Each filesystem of this server's disks: whole disks, partitions, LVM volumes and software RAID, skipping
        loop, RAM and optical devices, swap, the boot partitions and anything under 1 GB; a disk or partition with no
        filesystem is listed too, unformatted. Each with its filesystem's UUID as its id (its device when it has none),
        its device, the drive it is on (the whole disk at the top of lsblk's tree, for one drive is one disk), model,
        size and free space in bytes, its filesystem, whether it is the system disk, whether it hangs off USB or is
        removable, where it is mounted and whether that mount comes back at boot. The system disk comes first. The free
        space of a Linux filesystem nobody has mounted is read through a read-only mount in a temporary folder,
        unmounted at once; None when that mount fails."""
        target = next(path for path in DOCKER_STORAGE if os.path.isdir(path))
        system = json.loads(
            subprocess.run(
                [
                    "findmnt",
                    "--json",
                    "--output",
                    "SOURCE,TARGET,FSTYPE,UUID",
                    "--target",
                    target,
                ],
                capture_output=True,
                text=True,
                timeout=30,
                check=True,
            ).stdout
        )
        system = system["filesystems"][0]
        source = system["source"].split("[", 1)[
            0
        ]  # a btrfs subvolume's source names it in brackets
        # The NAME column makes lsblk nest each partition, volume and array under what it is made of.
        listed = json.loads(
            subprocess.run(
                [
                    "lsblk",
                    "--json",
                    "--bytes",
                    "--output",
                    "NAME,PATH,TYPE,SIZE,FSTYPE,UUID,MODEL,TRAN,RM,MOUNTPOINT",
                ],
                capture_output=True,
                text=True,
                timeout=30,
                check=True,
            ).stdout
        )
        # What /etc/fstab mounts at boot, each entry's UUID=, LABEL= or other name resolved to its device.
        fstab = subprocess.run(
            [
                "findmnt",
                "--fstab",
                "--evaluate",
                "--json",
                "--output",
                "SOURCE,TARGET,OPTIONS",
            ],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        ).stdout
        boot = [
            entry
            for entry in json.loads(fstab or '{"filesystems": []}')["filesystems"]
            if "noauto" not in (entry.get("options") or "").split(",")
        ]
        found = {
            source: {
                "id": system.get("uuid") or source,
                "device": source,
                "drive": source,
                "model": "",
                **space(system["target"]),
                "filesystem": system.get("fstype"),
                "system": True,
                "usb": False,
                "mounted": system["target"],
                "at_boot": True,
            }
        }

        def walk(devices, usb, model, drive):
            for device in devices:
                on_usb = (
                    usb
                    or device.get("tran") == "usb"
                    or device.get("rm") in (True, "1")
                )
                named = (device.get("model") or model or "").strip()
                on = drive or device["path"]
                children = device.get("children") or []
                walk(children, on_usb, named, on)
                path, filesystem, uuid = (
                    device["path"],
                    device.get("fstype"),
                    device.get("uuid"),
                )
                mounted = device.get("mountpoint")
                size = int(device.get("size") or 0)
                if (
                    path == source
                ):  # the system disk, read through Docker's storage, gets lsblk's model and transport
                    found[source].update(model=named, usb=on_usb, drive=on)
                    continue
                if (
                    path in found
                    or device["type"] in ("loop", "rom", "ram")
                    or path.startswith("/dev/zram")
                    or filesystem in NOT_FILESYSTEMS
                    or mounted in BOOT
                    or size < SMALLEST_DISK
                    or (children and not filesystem)
                ):
                    continue
                at_boot = any(
                    entry["source"] == path or (mounted and entry["target"] == mounted)
                    for entry in boot
                )
                free = (
                    space(mounted)["free"]
                    if mounted
                    else unmounted_free(path, filesystem)
                )
                found[path] = {
                    "id": uuid or path,
                    "device": path,
                    "drive": on,
                    "model": named,
                    "size": size,
                    "free": free,
                    "filesystem": filesystem,
                    "system": False,
                    "usb": on_usb,
                    "mounted": mounted,
                    "at_boot": at_boot,
                }

        walk(listed["blockdevices"], False, "", None)
        return list(found.values())

    @staticmethod
    def mount(disk):
        """The disk mounted for good under MOUNTS, at its filesystem's UUID: unless it has a boot entry already, an
        /etc/fstab entry by that UUID, marked so that a missing disk neither stops nor holds up the boot, and ordered
        before Docker, whose containers then find it mounted; and the disk mounted there now. Before the first mount
        the empty mount point is made immutable, so that while the disk is missing nothing, Docker included, can create
        folders in its place. Its mount point."""
        point = f"{MOUNTS}/{disk['id']}"
        failed = MOUNT_FAILED.format(disk["device"], point)
        try:
            os.makedirs(point, exist_ok=True)
            if not disk["at_boot"]:
                with FSTAB.open("a+", encoding="utf-8") as entries:
                    entries.seek(0)
                    whole = entries.read()[-1:] in ("", "\n")
                    entries.write(("" if whole else "\n") + boot_entry(disk, point))
                host("systemctl", "daemon-reload", failed=failed)
        except OSError as error:
            print(f"mount {point}: {error}", file=sys.stderr)
            raise Unreachable(failed) from error
        if not os.path.ismount(point):
            host("chattr", "+i", point, failed=failed)
            host("mount", point, failed=failed)
        return point

    @staticmethod
    def unmount(disk, point):
        """Undo `mount` of a disk that had no boot entry: unmounted, its entry gone, whatever its options are now, and its
        empty mount point too. No other line of /etc/fstab changes."""
        failed = UNMOUNT_FAILED.format(disk["device"], point)
        if os.path.ismount(point):
            host("umount", point, failed=failed)
        entries = FSTAB.with_name("fstab.aps-conecta")
        try:
            shutil.copy2(FSTAB, entries)
            own = [f"UUID={disk['id']}".encode(), os.fsencode(point)]
            lines = FSTAB.read_bytes().splitlines(keepends=True)
            entries.write_bytes(b"".join(x for x in lines if x.split()[:2] != own))
            os.replace(entries, FSTAB)
        except OSError as error:
            print(f"unmount {point}: {error}", file=sys.stderr)
            raise Unreachable(failed) from error
        host("systemctl", "daemon-reload", failed=failed)
        if not os.path.isdir(point):
            return
        host("chattr", "-i", point, failed=failed)
        with contextlib.suppress(OSError):
            os.rmdir(point)

    @staticmethod
    def files_folder():
        """The folder AIO keeps the staff's files in: the mastercontainer's NEXTCLOUD_DATADIR, None for AIO's own
        volume."""
        env = host(
            "docker",
            "container",
            "inspect",
            "--format",
            "{{range .Config.Env}}{{println .}}{{end}}",
            MASTERCONTAINER,
            failed=SUITE_DOWN,
        )
        return next(
            (
                line.split("=", 1)[1]
                for line in env.splitlines()
                if line.startswith("NEXTCLOUD_DATADIR=")
            ),
            None,
        )

    def files_held(self):
        """Whether AIO already holds the staff's files: once Nextcloud's container exists, and before it when its data
        folder carries a Nextcloud data folder's mark, as AIO's restore leaves it (#255)."""
        if self._there(NEXTCLOUD):
            return True
        own = host("docker", "volume", "ls", "--format", OWN_FOLDER, failed=SUITE_DOWN)
        folder = self.files_folder() or own.strip()
        return bool(folder) and self.carries_files(folder)

    @staticmethod
    def carries_files(folder):
        """Whether the folder is a Nextcloud's data folder already, by its mark."""
        return any(os.path.isfile(f"{folder}/{mark}") for mark in DATA_MARKS)

    def place_files(self, folder):
        """AIO keeps the staff's files in the folder from its next start of Nextcloud's container on, unless it already
        does: the folder made as Nextcloud's container needs it (owned by its web user and group root, mode 750),
        written where the bundle's mastercontainer start reads it, and the mastercontainer started again through that
        start, which passes it to AIO as NEXTCLOUD_DATADIR; then AIO's page answers again, at the suite's name once this
        server has one. Once Nextcloud's container
        exists, or AIO holds the files anyhow (files_held), another folder is Unreachable, FILES_STAY; nothing moves."""
        held = self.files_folder()
        if held == folder:
            return
        if self.files_held():
            raise Unreachable(FILES_STAY.format(held or OWN_VOLUME, folder))
        try:
            os.makedirs(folder, exist_ok=True)
            os.chown(folder, WWW_DATA, 0)
            os.chmod(folder, 0o750)
            write_root_only(FILES_FOLDER, f"{folder}\n")
        except OSError as error:
            print(f"files folder {folder}: {error}", file=sys.stderr)
            raise Unreachable(FILES_FAILED.format(folder)) from error
        host("bash", str(START), "keep", failed=SUITE_DOWN, timeout=900)
        deadline = time.monotonic() + AIO_BACK
        while True:
            try:
                if self.stored():
                    self._signed_in()
                else:
                    self._page("127.0.0.1")
                return
            except Unreachable:
                if time.monotonic() > deadline:
                    raise
                time.sleep(5)

    @contextlib.contextmanager
    def turn(self):
        """While the block runs, nobody else stops or starts the suite (Containers/mastercontainer/suite-back.sh), unless
        the block replaces the mastercontainer; Unreachable, with who has it, while another task does or a night has still
        to go on."""
        with subprocess.Popen(
            [*exec_prefix(MASTERCONTAINER, True), "bash", "-c", TURN],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        ) as holder:
            if (said := holder.stdout.readline().strip()) != "held":
                raise Unreachable(said or SUITE_DOWN)
            yield

    @staticmethod
    def _inspected(container, asked):
        return host(
            "docker",
            "container",
            "inspect",
            "--format",
            asked,
            container,
            failed=SUITE_DOWN,
        ).split()

    def engine_has(self, vendor):
        """Whether AIO made the engine's container with the server's card of that vendor."""
        asked = (
            "{{range .HostConfig.DeviceRequests}}{{println .Driver}}{{end}}"
            "{{range .HostConfig.Devices}}{{println .PathOnHost}}{{end}}"
        )
        given = "nvidia" if vendor == "nvidia" else RENDER_DEVICES
        return given in self._inspected(OLLAMA, asked)

    @staticmethod
    def engine_made():
        """Whether Docker has the engine's container and started it once: one that is deleted, or created alone, is what
        a cut leaves while AIO makes it again."""
        state = host(
            "docker",
            "container",
            "ls",
            "--all",
            "--filter",
            f"name=^{OLLAMA}$",
            "--format",
            "{{.State}}",
            failed=SUITE_DOWN,
        ).strip()
        return state not in ("", "created")

    def aio_has_devices(self):
        """Whether the mastercontainer was made with the folder of render devices, which AIO gives an AMD or Intel card
        by."""
        asked = "{{range .Mounts}}{{println .Destination}}{{end}}"
        return RENDER_DEVICES in self._inspected(MASTERCONTAINER, asked)

    @staticmethod
    def remake_aio(how):
        """The mastercontainer made again with the render devices ("card"), the one before in its place once more
        ("back"), or that one gone when all went well, a cut mended ("settle"), as the bundle's start does each."""
        host("bash", str(START), how, failed=AIO_FAILED, timeout=20 * 60)

    def _switch_container(self, container, on, **settings):
        """SWITCH_CONTAINER's run for one of «IA»'s community containers, with the settings it takes."""
        self.mastercontainer(
            "php",
            "-r",
            SWITCH_CONTAINER,
            stdin=json.dumps({"container": container, "on": on, **settings}),
            timeout=30 * 60,
        )

    def switch_ollama(self, settings):
        """«IA»'s container on, with these settings, the vendor of the GPU found ("gpu"), the memory cap
        ("memory_gib") and how many models it keeps loaded ("loaded"), or, with None, off: it stops and AIO no longer
        runs it, and its volume, with the models, stays.
        AIO's own code pulls its pinned image, which can take minutes."""
        on = settings is not None
        self._switch_container(
            "ollama",
            on,
            nvidia=on and settings["gpu"] == "nvidia",
            secrets={
                "OLLAMA_MEMORY_LIMIT": str(settings["memory_gib"] * 2**30),
                "OLLAMA_MAX_LOADED_MODELS": str(settings["loaded"]),
            }
            if on
            else {},
        )

    def switch_speech(self, settings):
        """The Speech model's container on, under its own memory cap ("memory_gib") and on its device ("device", as its
        image takes it), or, with None, off: on, it joins AIO's community containers and AIO's own code recreates and starts it, as AIO's start does; off, it
        stops and AIO removes it, and it leaves the list (it has no volume). AIO's own code pulls its pinned image,
        which can take minutes."""
        on = settings is not None
        self._switch_container(
            "speech",
            on,
            secrets={
                "SPEECH_MEMORY_LIMIT": str(settings["memory_gib"] * 2**30),
                "SPEECH_DEVICE": settings["device"],
            }
            if on
            else {},
        )

    def switch_reader(self, on):
        """The reader's two containers on, under the memory caps of their definition, or off, as the Speech model's:
        their shared volume holds one document at a time and stays, empty."""
        self._switch_container("reader", on)

    def _held_models(self, path="tags"):
        """The models Ollama holds, or with "ps" those it has loaded, as its API lists them; Unreachable while it does
        not answer."""
        listed = self.execute(
            NEXTCLOUD,
            ("curl", "-fsS", "--max-time", "20", OLLAMA_API + path),
            failed=OLLAMA_FAILED.format("responder"),
        )
        return json.loads(listed)["models"]

    def models(self):
        """The models Ollama holds, each tag's digest as its registry names it; Unreachable while it does not
        answer."""
        return {
            model["name"]: f"sha256:{model['digest']}" for model in self._held_models()
        }

    def model_memory(self, model):
        """The memory a model Ollama holds needs, in GiB: its size rounded up, which for the Model list's gives the
        need the list states."""
        sizes = {held["name"]: held["size"] for held in self._held_models()}
        return math.ceil(sizes[model] / 2**30)

    def on_gpu(self, model):
        """How much of a loaded model Ollama has on the GPU: "all", "part" or "none", as `ollama ps` reads the same
        figures; Unreachable while it does not answer or has not loaded it."""
        for loaded in self._held_models("ps"):
            if loaded["name"] == model:
                if not loaded["size_vram"]:
                    return "none"
                return "all" if loaded["size_vram"] == loaded["size"] else "part"
        raise Unreachable(OLLAMA_FAILED.format(f"cargar el modelo {model}"))

    def _ask_ollama(self, method, path, body, doing, wait=60):
        """Ollama's API at `path`, with the JSON body; Unreachable, naming what «IA» was `doing`, when it refuses or
        takes longer than `wait` seconds."""
        self.execute(
            NEXTCLOUD,
            (
                "curl",
                "-fsS",
                "--max-time",
                str(wait),
                "--request",
                method,
                "--data-binary",
                "@-",
                OLLAMA_API + path,
            ),
            json.dumps(body),
            OLLAMA_FAILED.format(doing),
            timeout=wait + 60,
        )

    def answer(self, model):
        """One word asked of a model, which loads it; Unreachable when Ollama refuses or takes longer than
        ANSWER_WAIT."""
        self._ask_ollama(
            "POST",
            "generate",
            {
                "model": model,
                "prompt": "Hola",
                "stream": False,
                "options": {"num_predict": 1},
            },
            f"responder con el modelo {model}",
            ANSWER_WAIT,
        )

    def pull(self, model, progress):
        """Ollama pulls the model's tag, with no time limit; `progress` hears the bytes held so far, every
        layer's, and a pull that ends short of success is Unreachable. It resumes a pull cut short."""
        command = exec_prefix(NEXTCLOUD, True)
        command += ["curl", "-fsSN", "--data-binary", "@-", OLLAMA_API + "pull"]
        done, layers = False, {}
        try:
            with subprocess.Popen(
                command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
            ) as run:
                run.stdin.write(json.dumps({"model": model}))
                run.stdin.close()
                for line in run.stdout:
                    reading = json.loads(line)
                    done = done or reading.get("status") == "success"
                    if reading.get("total"):
                        layers[reading.get("digest")] = reading.get("completed", 0)
                        progress(sum(layers.values()))
        except (OSError, ValueError) as error:
            print(f"{NEXTCLOUD} curl: {error}", file=sys.stderr)
            raise Unreachable(DOWN[NEXTCLOUD]) from error
        if run.returncode or not done:
            raise Unreachable(OLLAMA_FAILED.format(f"descargar el modelo {model}"))

    def switch(self, components):
        """Turn the given optional containers on and every other one off, with AIO's optional-containers form
        (php/templates/includes/optional-containers.twig): a switch it does not send is off, and the office suite is
        one choice."""
        form = {"options-form": "options-form", "office_suite_choice": ""}
        for component in components:
            if component in OFFICE_SUITES:
                form["office_suite_choice"] = component
            else:
                form[component] = "on"
        self._signed_in().post("/api/configuration", form)

    def components(self):
        """The optional containers AIO has on, by its switch for each: AIO lists no container whose switch is off."""
        return {c["id"].removeprefix("nextcloud-aio-") for c in self.containers()}

    def back_up(self, destination, kept=False):
        """AIO's own backup to the destination, a folder on this server or a remote repository. Set through AIO's own
        code in its mastercontainer, the same calls its page makes, so a destination changed once the suite runs, when
        the page's login is closed, reaches AIO too. `kept`: the repository is already in place, AIO's own, which
        BACK_UP marks as AIO marks one its backup made; without the mark AIO's backup refuses it. Another computer is
        held to how it identified itself to `reachable`."""
        if copies.elsewhere(destination):
            self._hand_over_hosts(SUITE_DOWN)
        self.mastercontainer(
            "php",
            "-r",
            BACK_UP,
            stdin=json.dumps({"destination": destination, "kept": kept}),
        )

    def _hand_over_hosts(self, failed):
        """The SSH of AIO's borg container knows each computer as it identified itself to ours, and those alone, or it
        would take any that answers; Unreachable with `failed`."""
        self.borg(
            "sh",
            "-c",
            f"install -D -m 600 {BORG_HOSTS} {BORG_HOME_HOSTS}",
            failed=failed,
            volumes=(BORG_HOME,),
        )

    def nightly_backup(self, time, updates=True):
        """AIO's backup daily at the time (UTC), with its success notification and its automatic updates on, unless an
        administrator paused them: AIO's nightly job then stops the suite for the backup, restarts the containers on the
        pins the release holds, and the suite app updates the store's apps, so security fixes reach the suite between
        releases. `updates` counts only while AIO holds no time. Set through AIO's own code, as `back_up`."""
        asked = json.dumps({"time": time, "updates": updates})
        self.mastercontainer("php", "-r", NIGHTLY_BACKUP, stdin=asked)

    def night(self):
        """AIO's nightly backup time (UTC) and whether its updates are on; None without a daily backup, with no file."""
        held = self.mastercontainer(
            "sh", "-c", f"[ ! -e {AIO_BACKUP_TIME} ] || cat {AIO_BACKUP_TIME}"
        ).splitlines()
        on = "automaticUpdatesAreNotEnabled" not in held
        return {"time": held[0], "updates": on} if held else None

    def backup_settings(self):
        """Where AIO's nightly backup goes, a folder or a remote repository, and at what time (UTC), as AIO holds
        them; no time without a daily backup, which has no file."""
        config = json.loads(self.mastercontainer("cat", AIO_CONFIG))
        night = self.night()
        return config.get("borg_backup_host_location") or config.get(
            "borg_remote_repo"
        ), night and night["time"]

    def ssh_key(self):
        """AIO's public key for remote backups, made first when AIO has none, as AIO's backup script makes it: in the
        mastercontainer's volume, by AIO's pinned borg image. The private half never leaves that volume."""
        if not self.mastercontainer(
            "sh", "-c", f"test -f {AIO_DATA}/id_borg && echo held || true"
        ).strip():
            self.borg("ssh-keygen", "-q", "-f", BORG_KEY, "-N", "", failed=SUITE_DOWN)
        return self.mastercontainer("cat", f"{AIO_DATA}/id_borg.pub").strip()

    def reachable(self, repo):
        """The other computer takes AIO's backup at the remote repository, Borg alone, from AIO's pinned borg image with
        AIO's key and passphrase, the passphrase made first as AIO makes it when it has none yet: a repository it
        opens passes; where there is none yet, one is made as AIO's first backup makes it and then deleted, which proves
        the folder takes it. Whether AIO's repository is in place: one that opens, or the one made when the computer
        keeps it whole, as an append-only hosting account does. The destination is not written in AIO: `back_up` sets
        and marks it. Unreachable, with why, when the computer does not take it."""
        passphrase = self.mastercontainer("php", "-r", BACKUP_ENCRYPTION)
        env = {
            "BORG_REPO": repo,
            "BORG_PASSPHRASE": passphrase,
            "BORG_RSH": BORG_RSH,
        }
        # not `info`, which first reads the list of files of every copy
        answer = self.borg("borg", "list", "--short", env=env, failed=None)
        if answer is None:
            return True
        if (why := remote_failure(answer)) != "empty":
            raise remote_refusal(why, repo)
        if (
            self.borg(
                "borg", "init", "--encryption=repokey-blake2", env=env, failed=None
            )
            is not None
        ):
            raise remote_refusal("folder", repo)
        if (
            self.borg(
                "borg",
                "delete",
                env={**env, "BORG_DELETE_I_KNOW_WHAT_I_AM_DOING": "YES"},
                failed=None,
            )
            is None
        ):
            return False
        return (
            self.borg("borg", "info", env=env, failed=None) is None
        )  # kept whole, not half deleted

    def borg_image(self):
        """The thin Borg image the bundle pins."""
        return next(
            line.strip()
            for line in IMAGES.read_text(encoding="utf-8").splitlines()
            if "/gestion-borgbackup@sha256:" in line
        )

    def _borg_run(self, command, options, env, failed, timeout):
        """A command in a throwaway container of `borg_image`, started with these `docker run` options and `env` passed
        by name, so no value reaches a command line: how it ended and what it printed; Unreachable with `failed` when it
        did not run to its end in time."""
        names = [part for key in env for part in ("--env", key)]
        try:
            return subprocess.run(
                [
                    "docker",
                    "run",
                    "--rm",
                    *options,
                    *names,
                    "--entrypoint",
                    command[0],
                    self.borg_image(),
                    *command[1:],
                ],
                env={**os.environ, **env},
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        except (
            OSError,
            subprocess.TimeoutExpired,
        ) as error:  # the first run also pulls the image, which may be slow
            print(f"{command[0]} in AIO's borg image: {error}", file=sys.stderr)
            raise Unreachable(failed) from error

    def borg(self, *command, env=None, failed=None, timeout=600, volumes=()):
        """A command in the thin Borg image, with the mastercontainer's volume where AIO's borg container has it, and any
        of `volumes` besides. None when it succeeds, what it printed when it fails and `failed` is None, Unreachable with
        `failed` otherwise."""
        run = self._borg_run(
            command,
            [part for held in (AIO_IN_BORG, *volumes) for part in ("--volume", held)],
            env or {},
            failed or SUITE_DOWN,
            timeout,
        )
        if run.returncode == 0:
            return None
        if failed is None:
            return run.stdout + run.stderr
        print(
            f"{command[0]} in AIO's borg image: {run.stderr[-2000:]}", file=sys.stderr
        )
        raise Unreachable(failed)

    @staticmethod
    def kept_copies():
        """The folders with copies that an uninstall kept on the disks this server has mounted, the last uninstall first,
        each with the centre and the date its note tells or, without a note, the name of its folder, which has both."""
        # a network folder whose server is gone would never answer
        local = (
            "--real",
            "--types",
            "nonfs,nfs4,cifs,smb3,fuse.sshfs",
            "--output",
            "TARGET",
        )
        listed = host("findmnt", "--json", "--list", *local, failed=copies.NOT_OPENED)
        places = [SRV, *(at["target"] for at in json.loads(listed)["filesystems"])]
        found = set()
        for place in places:
            try:
                for config in Path(place).glob(copies.KEPT):
                    found.add(Path(os.path.realpath(config)).parents[1])
            except OSError as error:  # a dead disk hides none of the others
                print(f"kept copies in {place}: {error}", file=sys.stderr)

        def of(folder):
            try:
                note = (folder.parent / copies.KEPT_NOTE).read_text(encoding="utf-8")
                return note.splitlines()[1]
            except (OSError, ValueError, IndexError):
                return folder.parent.name

        return [
            {"folder": str(folder), "of": of(folder)}
            for folder in sorted(found, key=lambda f: f.parts[-2:], reverse=True)
        ]

    @staticmethod
    def kept_key(folder):
        """The key beside the copies that `kept_copies` found in the folder; empty when nobody can read one there."""
        try:
            return (
                (Path(folder).parent / copies.KEPT_KEY_FILE).read_text("utf-8").strip()
            )
        except (OSError, ValueError):
            return ""

    @contextlib.contextmanager
    def copies_view(self, place, folders=("",)):
        """The folder with the copies, as Borg and AIO may open it while nothing on its disk is written: over its
        read-only mount lies an overlay that keeps on the system disk what Borg writes to open a repository. All of it
        goes afterwards, and AIO forgets the copies and their key. `place` is a folder's path or a disk as `disks` lists
        it: one nobody mounted is mounted read-only, replaying no journal, and unmounted again. The copies are in the
        first of its `folders` that exists. Unopened when none does, as another program's place when it holds anything
        and as an empty one otherwise, or when AIO holds a backup container of its own page's doing. A repository on
        another computer is its own view: nothing is mounted."""
        if VIEW.exists():
            self.close_copies_view()
        elif self._there(BORGBACKUP):
            raise copies.Unopened(copies.BY_HAND)
        VIEW.mkdir(mode=0o700, parents=True)
        source, layers = VIEW / "from", VIEW / "copies"
        try:
            if copies.elsewhere(place):
                yield place
                return
            for folder in (source, layers, VIEW / "upper", VIEW / "work"):
                folder.mkdir()
            path = place["mounted"] if isinstance(place, dict) else place
            if path is None:
                kind = place["filesystem"]
                how = ("-t", kind, "-o", READ_ONLY[kind], place["device"])
            elif os.path.isdir(path):
                how = ("--bind", "-o", "ro", path)
            else:
                # not what was typed after it, which may be the key in the wrong field
                there = next(part for part in Path(path).parents if os.path.isdir(part))
                raise copies.nothing(
                    f"the path asked for exists only up to {str(there)!r}"
                )
            host("mount", *how, str(source), failed=copies.NOT_OPENED)
            folder = next(
                (source / part for part in folders if (source / part).is_dir()), None
            )
            if folder is None:
                if copies.contents(source):
                    raise copies.Unopened(copies.OTHER)
                raise copies.nothing(f"none of {folders} in the place, which holds []")
            host(
                "mount",
                "-t",
                "overlay",
                "-o",
                f"lowerdir={folder},upperdir={VIEW / 'upper'},workdir={VIEW / 'work'}",
                "overlay",
                str(layers),
                failed=copies.NOT_OPENED,
            )
            yield layers
        finally:
            self.close_copies_view()

    @staticmethod
    def _there(container):
        """Whether the container exists, running or not."""
        return bool(
            host(
                "docker",
                "ps",
                "--all",
                "--quiet",
                "--filter",
                f"name=^{container}$",
                failed=SUITE_DOWN,
            ).strip()
        )

    def close_copies_view(self):
        """What `copies_view` leaves behind, also when the Provisionador stopped halfway: nothing. The containers go
        first, for they hold the mounts, and the folders only once nothing is mounted there: rmdir never reaches into a
        disk; Unreachable when one stays. AIO is restarted first when it may still start the test or a restore, or it
        would make its container afterwards."""
        if not VIEW.exists():
            return
        if (VIEW / TESTING).exists():
            host("docker", "restart", MASTERCONTAINER, failed=SUITE_DOWN)
        for container in (READER, BORGBACKUP):
            if self._there(container):
                host("docker", "rm", "--force", container, failed=SUITE_DOWN)
        self._forget_copies()
        try:
            for folder in (VIEW / "copies", VIEW / "from"):
                while folder.exists() and mounted(folder):
                    host("umount", str(folder), failed=copies.NOT_OPENED)
                if folder.exists():
                    folder.rmdir()
            shutil.rmtree(VIEW)
        except OSError as error:
            print(f"copies: {error}", file=sys.stderr)
            raise Unreachable(copies.NOT_OPENED) from error

    def _forget_copies(self):
        """AIO as it was before its test of the copies, when it was asked for one: without their place, key and list, and
        without settings at all when it had none, so its first page and «Dirección» find it new. After a restore, begun
        or done, it keeps the settings it has, but no backup destination and no nightly time."""
        touched = VIEW / TOUCHED
        if not touched.exists():
            return
        self.mastercontainer("php", "-r", FORGET_COPIES)
        made = [f"{AIO_DATA}/backup_archives.list"]
        if touched.read_text(encoding="utf-8") == NEW:
            made += [AIO_CONFIG, f"{AIO_DATA}/backupsecret"]
        self.mastercontainer("rm", "-f", *made)

    def read_copies(self, folder, key, chosen=""):
        """Borg's own reading of the copies in the folder with their key (copies.READ), and of the `chosen` one's
        version: its exit code and what it printed. On another computer Borg reads them over SSH with AIO's key;
        RemoteRefusal says why it does not reach them."""
        remote = copies.elsewhere(folder)
        env = {"BORG_PASSPHRASE": key}
        if remote:
            env["BORG_RSH"] = BORG_RSH
            repository, options = folder, ("--volume", AIO_IN_BORG)
        else:
            repository = f"/copies/{copies.BORG}"
            options = ("--network", "none", "--volume", f"{folder}:/copies")
        run = self._borg_run(
            copies.reading(repository, chosen),
            ("--name", READER, *options),
            env,
            copies.NOT_OPENED,
            600,
        )
        if run.returncode:
            print(f"copies: {run.stderr[-2000:]}", file=sys.stderr)
            if remote and (why := remote_failure(run.stderr)) != "folder":
                raise remote_refusal(why, folder)
        return run.returncode, run.stdout

    def test_copies(self, folder, key):
        """AIO's own test of a backup's place and key, as its first-run page runs it before a restore: it opens the
        copies in the folder, or Unreachable. Another computer is held to how it identified itself to `read_copies`."""
        remote = copies.elsewhere(folder)
        if remote:
            self._hand_over_hosts(copies.NOT_OPENED)
        kept = self.mastercontainer("sh", "-c", f"[ ! -e {AIO_CONFIG} ] || echo kept")
        (VIEW / TOUCHED).write_text("" if kept.strip() else NEW, encoding="utf-8")
        self.mastercontainer("php", "-r", SET_UP)
        page = self._page("127.0.0.1")
        page.post(
            "/api/configuration",
            {
                "borg_restore_host_location": "" if remote else str(folder),
                "borg_restore_remote_repo": folder if remote else "",
                "borg_restore_password": key,
            },
        )
        # over the network AIO's test may take long, for it downloads every copy's list of files
        wait = 7200 if remote else 600
        self._run_borg(page, "/api/docker/backup-test", {}, copies.NOT_OPENED, wait)

    def restore(self, archive):
        """AIO's own restore of that archive over what this server holds, from the folder `test_copies` just opened, or
        Unreachable. Twice, as AIO's page asks: the first brings the list of the copy's community containers, and only
        with it does AIO reach their volumes. AIO keeps its passphrase and what the copy brought. The answer is that
        list."""
        (VIEW / TOUCHED).write_text("", encoding="utf-8")
        for _ in range(2):
            self._run_borg(
                self._page("127.0.0.1"),
                "/api/docker/restore",
                {"selected_restore_time": archive},
                copies.CUT,
                None,
            )
        config = json.loads(self.mastercontainer("cat", AIO_CONFIG))
        return config.get("aio_community_containers", "").split()

    @staticmethod
    def copied_model():
        """The tag the connector holds in the copy `restore` brought back, from the database dump AIO keeps for its
        backups, for the suite does not answer yet; None when it holds none or this server cannot read it."""
        try:
            folder = host(
                "docker",
                "volume",
                "inspect",
                "--format",
                "{{.Mountpoint}}",
                DUMP_VOLUME,
                failed=SUITE_DOWN,
            )
            with open(f"{folder.strip()}/database-dump.sql", "rb") as dump:
                row = next((line for line in dump if line.startswith(MODEL_ROW)), None)
        except (OSError, Unreachable) as error:
            print(f"the copy's Model: {error}", file=sys.stderr)
            return None
        return row and row.split(b"\t")[2].decode(errors="replace")

    def _run_borg(self, page, path, form, failed, timeout):
        """AIO's borg container, run by its page's form and waited for: the page answers once the container runs, and
        how it ends is the answer, Unreachable with `failed` unless it ends well."""
        (VIEW / TESTING).touch()
        page.post(path, form, expected=200, timeout=900)
        (VIEW / TESTING).unlink()
        ended = host(
            "docker", "wait", BORGBACKUP, failed=failed, timeout=timeout
        ).strip()
        if ended != "0":
            print(f"AIO {path}: its borg container ended with {ended}", file=sys.stderr)
            raise Unreachable(failed)

    @staticmethod
    def writable(folder):
        """The backup destination takes a file: the folder made if missing, a test file written there and removed at
        once. A missing disk's empty mount point is immutable, so nothing is made in its place. Whether AIO's repository
        is already there, as a restored server finds the one its copy came from."""
        test = Path(folder) / ".aps-conecta-prueba"
        try:
            os.makedirs(folder, exist_ok=True)
            test.write_text("APS Conecta Gestión\n", encoding="utf-8")
            test.unlink()
        except OSError as error:
            print(f"backup destination {folder}: {error}", file=sys.stderr)
            raise Unreachable(UNWRITABLE.format(folder)) from error
        return (Path(folder) / copies.BORG / "config").is_file()

    def start(self, downloading):
        """AIO's start button: it pulls, creates and starts every container in order, and answers once it is done. As
        its answer arrives, `downloading` gets each container whose image AIO begins to download."""
        page = self._signed_in()
        text = page.post(
            "/api/docker/start",
            {},
            expected=200,
            timeout=900,
            each=downloads(self.containers(), downloading),
        )
        if not text.rstrip().endswith(STARTED):
            print(f"AIO did not start the suite: {text[-2000:]}", file=sys.stderr)
            raise Unreachable(NOT_STARTED)

    def stop(self):
        """AIO's stop button, pressed through its own cron script, for its page's login closes while the suite runs:
        every container stops, so the release's start can update them. Unreachable, with who has the suite, while
        another task stops and starts it."""
        if refused := self.mastercontainer("bash", "-c", STOP).strip():
            raise Unreachable(f"{refused} Espera a que termine y vuelve a intentarlo.")

    def containers(self):
        """Each container AIO's page lists, by its id and AIO's name, with its state: stopped, starting or running."""
        listed = json.loads(self.mastercontainer("php", "-r", CONTAINERS))
        return [
            {
                **c,
                "state": c["state"]
                if c["state"] in ("starting", "running")
                else "stopped",
            }
            for c in listed
        ]

    def publish(self, address):
        """Point the claimed name at `address`; nothing before the claim."""
        credential = self.stored()
        if credential is not None:
            self.call(
                "/address",
                {"address": address},
                {
                    "X-Api-User": credential["username"],
                    "X-Api-Key": credential["password"],
                },
            )

    def answers(self, name, address):
        """Whether what answers at the server's inside address presents a certificate for the name: only the suite's
        reverse proxy has one. The operator's browser, not this probe, judges the certificate."""
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        try:
            with (
                socket.create_connection((address, 443), timeout=3) as raw,
                context.wrap_socket(raw, server_hostname=name) as secure,
            ):
                return name.encode() in secure.getpeercert(binary_form=True)
        except OSError:
            return False

    @staticmethod
    def neighbour(address):
        """What another program answers on 443 and 80 at the server's inside address, by port."""
        return others.answers(address)

    def note_others(self):
        """The mastercontainer keeps who else has 443 and 80, as it does each night, for «Administración de la suite»."""
        note = "source /release-before.sh && note_others"
        host("docker", "exec", MASTERCONTAINER, "bash", "-c", note, failed=SUITE_DOWN)

    def close_entrance(self):
        """The Entrance leaves 443 and 80 to the program that has them, until the next start of the suite."""
        host("docker", "stop", ENTRANCE, failed=NOT_STARTED)


class FakeSuite:
    """The in-memory suite of the wizard-API tests, with the name service it claims from."""

    suffix = "gestion.apsconecta.cl"
    test_build = False  # a release's shape; a test build's tests flip it, as its services.json would (#214)
    nextcloud = 34  # the major version of the Nextcloud it runs
    ADMINISTRATOR = "primera-contraseña-del-administrador"
    PASSPHRASE = "frase de contraseña de AIO"
    BACKUP_PASSWORD = "clave-de-cifrado-de-aio"
    SSH_KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAPSConectaGestionFakeKeyForRemoteBackups root@nextcloud-aio"
    # The fake's one disk until a test adds others: the system disk, which holds Docker's storage — nearly empty,
    # with the room a Model's install needs beside the suite's floors.
    SYSTEM_DISK: ClassVar[dict] = {
        "id": "0b1e5c2a-7d3f-4c8e-9a61-2f4d8b7c9e10",
        "device": "/dev/vda1",
        "drive": "/dev/vda",
        "model": "",
        "size": 60 * 10**9,
        "free": 50 * 10**9,
        "filesystem": "ext4",
        "system": True,
        "usb": False,
        "mounted": "/",
        "at_boot": True,
    }

    def __init__(self):
        self.in_use = set()  # DEIS codes whose name another installation holds
        # Calls in an outage: the name service's "claim", "release" and "address", "aio" (the mastercontainer), "nextcloud"
        # (Nextcloud's container), "steps" (Nextcloud's pending steps of the Suite app) and "site" (IntraVox's site command).
        self.down = set()
        self.others = {}  # what another program answers on 443 and 80, by port
        self.noted = 0  # the times that who else has them was noted
        self.disturbed = None  # what it answers instead while the Entrance runs
        self.failed_steps = []  # the suite app's sentence for each of its steps that fails
        self.failed_now = []  # its sentences for the apps and the site command that failed in its last run
        self.limited = False  # the name service refuses claims over its limits
        self.claims = []  # the DEIS codes the name service gave a name
        self.freed = []  # the DEIS codes whose names the machine freed (#214)
        self.credential = None  # the stored claim
        self.domain = None  # the name AIO is set to
        # what AIO's first-run restore brought back of the previous server's claim among AIO's secrets (#246):
        # {"name", "username"}, and "freed" once the name service dropped it
        self.restored_claim = None
        self.published = []  # the inside addresses published
        # Each account, by its username.
        self.users = {
            "admin": {"name": "admin", "password": self.ADMINISTRATOR, "enabled": True}
        }
        self.groups = {
            "admin": {"name": "admin", "members": {"admin"}}
        }  # each group, by its id: its name and members
        self.sub_admins = {}  # each group admin's groups, by its username: Nextcloud's sub-admins
        self.group_folders = []  # each group folder's mount point
        self.sites = []  # what each run of the Suite app's welcome step found: the apps that are on and the calendar's link
        self.answering = True  # whether the suite's reverse proxy answers at its name
        self.machine = {
            "cpus": 2,
            "memory_gib": 8,
            "x86_64": True,
            "avx2": True,
        }  # the server's hardware:
        # install.sh's floors (Recording tests) and a CPU the Model needs («IA» tests); "limit_gib", which a
        # test may set, is the container's cgroup limit, which the port reads beside /proc/meminfo and the physical
        # pages and takes the least of
        self.found_gpu = None  # the dedicated GPU the server offers Ollama, as gpu() answers it, or None, the CPU
        self.aio_devices = True  # whether AIO's container has the render devices
        self.aio_before = False  # whether the one from before that is set aside
        self.aio_remade = []  # each way the mastercontainer was asked to be made again
        self.aio_fails = False  # whether it does not come up with the card
        self.engine_card = None  # the vendor of the card the engine's container has
        self.engine_refuses = ()  # the vendors of the cards Docker does not start it with
        self.turns = 0  # how often a start of the server had the suite for itself
        self.in_turn = False
        self.busy = None  # who has the suite, when another task does
        self.placed = "all"  # how much of the Model Ollama has on a GPU it is given, as on_gpu() answers it, None unknown
        self.found_disks = [
            dict(self.SYSTEM_DISK)
        ]  # the server's disks, as the suite port reads them
        self.mounts = []  # each disk the port mounted for good, in turn: (its id, its mount point)
        self.files_in = None  # AIO's NEXTCLOUD_DATADIR: the folder it keeps the staff's files in; None, its own volume
        self.restored_files = (
            False  # whether AIO's restore put the staff's files where it keeps them
        )
        self.carrying = set()  # the folders that are a Nextcloud's data folder already
        self.restores = []  # each restore AIO ended: (the copies' folder, their key, the archive)
        self.restore_goes_on = threading.Event()  # AIO's restore ends once it is set
        self.restore_goes_on.set()
        self.restore_dies = False  # the Provisionador dies while AIO's restore runs
        self.copied_containers = [
            "caddy"
        ]  # AIO's community containers, as the copy brings them
        self.files_at_start = (
            None  # where AIO kept the staff's files when its start was last pressed
        )
        self.restarts = (
            0  # how often the mastercontainer was started again for a new files folder
        )
        self.ollama = (
            None  # the settings «IA»'s container runs with, None while it is off
        )
        self.speech = None  # the settings the Speech model's container runs under, its memory cap and device, None while off
        self.volumes = (
            set()
        )  # the Docker volumes «IA» made, which outlive its container
        self.registry = {}  # what Ollama's registry serves, each model's tag with its digest
        self.pulled = {}  # the models Ollama holds in its volume, each tag with its digest
        self.pulls = []  # each model Ollama pulled to the end, in turn
        self.pull_failures = 0  # the pulls that fail before one succeeds
        self.switch_failures = 0  # the starts of «IA» that fail before one succeeds
        self.pull_bytes = (10**8, 2 * 10**9, 9 * 10**9)  # held as a pull goes
        self.model_needs = {}  # the memory each model needs, in GiB, by its tag
        self.mute = set()  # the models Ollama holds that give no answer
        self.switched = (
            None  # the optional containers AIO was set to run; every other one is off
        )
        self.backup = None  # AIO's nightly backup: (destination, time), the time None until one is set
        self.copies_folders = {}  # the folder with the copies on each place that has one, by its path or its disk's id
        self.kept = {}  # what an uninstall kept, each folder with copies: (the centre and the date, their key)
        self.viewed = []  # the places looked at for copies, in turn
        self.copies_key = "clave-de-las-copias"  # what opens them
        self.copied_night = {"time": "06:00", "updates": True}  # `night` as they had it
        self.copies = {
            "archives": 0,
            "copies": [],
            "address": None,
            "code": None,
            "version": None,
            "release": None,
        }
        self.borg_code = 0  # how Borg's reading ends with the right key
        self.aio_tested = []  # each folder and key AIO's own test opened
        self.unwritable = set()  # backup destinations a file cannot be written to
        self.repositories = (
            set()
        )  # backup destinations that hold AIO's repository already
        self.tested = []  # each backup destination tested, in turn: a folder written to or a repository reached
        self.repository = None  # where AIO's borg.config holds the repository its backups went to, None before any
        self.ssh_key_made = False  # whether AIO's key for remote backups was made
        # why the other computer refuses AIO's backup or a look at its copies, a key of REMOTE, or None: it does not
        self.remote_answer = None
        self.remote_kept = False  # whether it keeps the test's repository whole, as an append-only hosting account does
        self.automatic_updates = None  # whether AIO's automatic updates are on, None while no backup time is set
        self.backup_password = (
            self.BACKUP_PASSWORD
        )  # its encryption password, which AIO made, or None
        self.starts = 0  # how often AIO's start button was pressed
        self.stops = 0  # how often the suite's containers were stopped
        self.stopped = False  # whether they are down since a stop: until AIO's start, Nextcloud and the proxy with them
        self.states = {}  # what AIO reports per container id: (AIO's name, state: stopped, starting or running)
        self.release = (
            threading.Event()
        )  # AIO's start answers once it is set: tests clear it to watch a start
        self.release.set()
        self.dies = False  # the Provisionador dies while AIO's start runs; AIO goes on
        self.system = {}  # Nextcloud's system settings
        # Each installed app's settings, as Nextcloud ships them: its Dashboard on.
        self.apps = {
            "core": {},
            "eurooffice": {},
            "dashboard": {"enabled": "yes"},
        }
        # The apps AIO's start installs and sets up with the components' switches: the antivirus, which only logs what
        # its background scan finds infected, and full-text search, with the store's files provider.
        self.apps |= {
            "files_antivirus": {"enabled": "yes", "av_infected_action": "only_log"},
            **{
                app: {"enabled": "yes"}
                for app in (
                    "fulltextsearch",
                    "fulltextsearch_elasticsearch",
                    "files_fulltextsearch",
                )
            },
        }
        self.indexed = False  # whether full-text search's index was built
        self.delegated = {}  # the groups each administration class is delegated to
        self.calendars = {}  # by its owner: name, days by id, the group that edits it and its public link
        self.commands = []  # every occ command, by its arguments
        self.notified = []  # what the administrators were told: each subject and message
        self.store = set()  # the ids of the apps the open app store offers
        self.unpacked = []  # each app id and tarball unpacked into custom_apps, in turn
        self.api_calls = 0  # the calls to GitHub's API
        self.texts_built = []  # each build of the browser's texts: the enabled apps it found

    def claim(self, code, name):
        if self.credential is None and self.restored_claim:
            if self.restored_claim["name"] != name:
                raise Restored(self.restored_claim["name"])
            if not self.restored_claim.get("freed"):
                if "release" in self.down:
                    raise Unreachable()
                self.freed.append(self.restored_claim["username"])
                self.restored_claim["freed"] = True
        if self.credential is None:
            if "claim" in self.down:
                raise Unreachable()
            if self.limited:
                raise Unreachable(LIMITED)
            if code in self.in_use:
                raise Taken()
            self.claims.append(code)
            self.credential = {"username": code, "name": name}
        self.domain = self.credential["name"]
        return self.domain

    def claimed(self):
        return self.credential and {
            "code": self.credential["username"],
            "name": self.credential["name"],
        }

    def free(self):
        """The fake's stored claim, freed with its own credential: the name it held, and None before a claim."""
        if self.credential is None:
            return None
        self.freed.append(self.credential["username"])
        name = self.credential["name"]
        self.credential = None
        return name

    def publish(self, address):
        if self.credential is None:
            return
        if "address" in self.down:
            raise Unreachable()
        self.published.append(address)

    def answers(self, name, address):
        return self.answering and not self.stopped and name == self.domain

    def neighbour(self, address):
        """What the other program answers, by port; `disturbed` instead while the Entrance runs."""
        runs = self.states.get(ENTRANCE, ("", ""))[1] in ("starting", "running")
        return self.disturbed if runs and self.disturbed is not None else self.others

    def note_others(self):
        self.noted += 1

    def close_entrance(self):
        self.states[ENTRANCE] = (self.states[ENTRANCE][0], "stopped")

    def _outage_guard(self, part="aio"):
        if part in self.down or (part == "nextcloud" and self.stopped):
            raise Unreachable(NEXTCLOUD_DOWN if part == "nextcloud" else SUITE_DOWN)

    def _signed_in(self):
        """AIO's login, which closes once Apache runs."""
        self._outage_guard()
        if self.states.get("nextcloud-aio-apache", (None, None))[1] == "running":
            raise Unreachable(SUITE_REFUSED.format(code=403))

    def hardware(self):
        machine = dict(self.machine)
        if (limit := machine.pop("limit_gib", None)) is not None:
            machine["memory_gib"] = min(
                machine["memory_gib"], limit
            )  # the least of the sources, as the real port reads it
        return machine

    def gpu(self):
        return self.found_gpu

    def disks(self):
        return [dict(disk) for disk in self.found_disks]

    def mount(self, disk):
        point = f"{MOUNTS}/{disk['id']}"
        found = next(found for found in self.found_disks if found["id"] == disk["id"])
        found.update(mounted=point, at_boot=True)
        self.mounts.append((disk["id"], point))
        return point

    def files_folder(self):
        return self.files_in

    def files_held(self):
        return bool(self.starts) or self.restored_files

    def carries_files(self, folder):
        return folder in self.carrying

    def place_files(self, folder):
        if self.files_in != folder:
            if self.files_held():
                raise Unreachable(
                    FILES_STAY.format(self.files_in or OWN_VOLUME, folder)
                )
            self.files_in = folder
            self.restarts += 1

    @contextlib.contextmanager
    def turn(self):
        if self.busy:
            raise Unreachable(self.busy)
        self.turns += 1
        self.in_turn = True
        try:
            yield
        finally:
            self.in_turn = False

    def engine_has(self, vendor):
        return self.engine_card == vendor

    def engine_made(self):
        return self.states[OLLAMA][1] not in ("image_does_not_exist", "created")

    def aio_has_devices(self):
        return self.aio_devices

    def remake_aio(self, how):
        if how == "settle" and not self.aio_before:
            return
        self.aio_remade.append(how)
        if how == "card" and self.aio_fails:
            raise Unreachable(AIO_FAILED)
        self.aio_before = how == "card"
        if how != "settle":
            self.aio_devices = how == "card"
            self.in_turn = False  # who had the suite went with the container

    def switch_ollama(self, settings):
        """«IA»'s container, as AIO creates and starts it with the settings, or stops and removes it, its volume
        kept. A card Docker refuses, AIO leaves out."""
        self._outage_guard()
        if settings is not None and self.switch_failures:
            self.switch_failures -= 1
            # AIO had deleted the one before, and lists it still.
            self.engine_card = None
            self.states[OLLAMA] = ("IA (Ollama)", "image_does_not_exist")
            raise Unreachable(SUITE_DOWN)
        self.ollama = settings
        if settings is None:
            self.states.pop(OLLAMA, None)
        else:
            self.volumes.add("nextcloud_aio_ollama")
            card = settings["gpu"]
            given = card == "nvidia" or (card in ("amd", "intel") and self.aio_devices)
            self.engine_card = (
                card if given and card not in self.engine_refuses else None
            )
            self.states[OLLAMA] = ("IA (Ollama)", "running")

    def switch_reader(self, on):
        """The reader's two containers, as AIO creates and starts them, or stops and removes them."""
        self._outage_guard()
        for part, name in (
            (IA_READER, "IA (lector)"),
            (IA_READER_PARSER, "IA (lector aislado)"),
        ):
            if on:
                self.states[part] = (name, "running")
            else:
                self.states.pop(part, None)

    def switch_speech(self, settings):
        """The Speech model's container, as AIO creates and starts it with its settings, or stops and removes it:
        it has no volume."""
        self._outage_guard()
        self.speech = settings
        if settings is None:
            self.states.pop(SPEECH, None)
        else:
            self.states[SPEECH] = ("IA (modelo de voz)", "running")

    def notify(self, subject, message):
        self._outage_guard("nextcloud")
        self.notified.append((subject, message))

    def _ia_step(self):
        """The suite app's «IA» step, as its own tests hold it (aps/suite/seam/test_local_ai.py): the pick, the Model
        in use or the preselected one, the first the server can run."""
        self._ollama_answers()
        handed = json.loads(self.apps["aps_suite"]["ia"])
        connector, ia = self.apps["integration_openai"], self.apps["ia"]
        used = connector.get("default_completion_model_id", "").removesuffix("-aps")
        carried = Path(__file__).with_name("model.json").read_text(encoding="utf-8")
        listed = {model["model"]: model for model in json.loads(carried)}

        def runs(tag):
            if tag not in listed and tag not in self.pulled:
                return False
            need = listed.get(tag, {}).get("memory_gib") or self.model_needs[tag]
            room = handed["room_in_use" if tag == used else "room"]
            on_card = need <= handed["gpu_room"] and self.placed != "none"
            in_memory = need <= room and not listed.get(tag, {}).get("gpu_only")
            return in_memory or on_card

        wanted = (handed["model"] or used, used)
        model = next((tag for tag in wanted if tag and runs(tag)), next(iter(listed)))
        if model not in self.pulled:
            self.pull(model, lambda held: None)
        self.pulled[threaded(model)] = "sha256:" + "f" * 64
        connector |= {
            "url": OLLAMA_URL + "v1",
            "default_completion_model_id": threaded(model),
        }
        on = handed["embeddings"]
        both = self.model_needs[model] + self.model_needs["bge-m3:567m"]
        ia |= {
            "engine_url": OLLAMA_URL,
            "embeddings": {"url": OLLAMA_URL, "model": "bge-m3:567m"} if on else [],
            "embeddings_device": "cpu" if on and both > handed["gpu_room"] else "",
        }
        if self.backup and self.backup[1]:
            ia["backup_time"] = self.backup[1]
        self.apps["aps_suite"]["ia"] = json.dumps(handed | {"model": ""})

    def _ollama_answers(self):
        self._outage_guard("nextcloud")
        if self.states.get(OLLAMA, (None, None))[1] != "running":
            raise Unreachable(OLLAMA_FAILED.format("responder"))

    def models(self):
        self._ollama_answers()
        return dict(self.pulled)

    def model_memory(self, model):
        self._ollama_answers()
        return self.model_needs[model]

    def answer(self, model):
        self._ollama_answers()
        if model in self.mute or model not in self.pulled:
            raise Unreachable(OLLAMA_FAILED.format(f"responder con el modelo {model}"))

    def on_gpu(self, model):
        self._ollama_answers()
        if self.placed is None:
            raise Unreachable(OLLAMA_FAILED.format(f"cargar el modelo {model}"))
        return "none" if self.ollama["gpu"] in (None, "nvidia-unready") else self.placed

    def pull(self, model, progress):
        self._ollama_answers()
        if self.pull_failures:
            self.pull_failures -= 1
            raise Unreachable(OLLAMA_FAILED.format(f"descargar el modelo {model}"))
        for held in self.pull_bytes:
            progress(held)
        self.pulls.append(model)
        self.pulled[model] = self.registry[model]

    def switch(self, components):
        self._signed_in()
        self.switched = set(components)

    def components(self):
        """Those of `switch`, or, on a server that holds a copy, every one the copy's server ran."""
        self._outage_guard()
        if self.switched is None:
            return {"talk", "eurooffice", "imaginary", "clamav", "fulltextsearch"}
        return self.switched

    def back_up(self, destination, kept=False):
        self._outage_guard()
        if (
            self.backup and self.backup[0] != destination
        ):  # AIO's reset: its next backup starts a repository afresh
            self.repository = None
        if kept:
            self.repository = destination
        self.backup = (destination, self.backup and self.backup[1])

    def nightly_backup(self, time, updates=True):
        self._outage_guard()
        self.backup, self.automatic_updates = (
            ((self.backup or (None, None))[0], time),
            updates if self.automatic_updates is None else self.automatic_updates,
        )

    def night(self):
        return self.copied_night

    def backup_settings(self):
        self._outage_guard()
        return self.backup or (None, None)

    def kept_copies(self):
        return [{"folder": folder, "of": of} for folder, (of, _) in self.kept.items()]

    def kept_key(self, folder):
        return self.kept[folder][1].strip()

    @contextlib.contextmanager
    def copies_view(self, place, folders=("",)):
        self._outage_guard()
        self.viewed.append(place["id"] if isinstance(place, dict) else place)
        if copies.elsewhere(place):
            yield place
            return
        if self.viewed[-1] not in self.copies_folders:
            raise copies.Unopened(copies.EMPTY)
        yield self.copies_folders[self.viewed[-1]]

    def close_copies_view(self):
        self._outage_guard("copies-view")

    def read_copies(self, folder, key, chosen=""):
        self._outage_guard()
        if copies.elsewhere(folder) and self.remote_answer:
            raise remote_refusal(self.remote_answer, folder)
        if key != self.copies_key:
            return 52, ""
        return self.borg_code, json.dumps(self.copies)

    def test_copies(self, folder, key):
        self._outage_guard("aio-test")
        self.aio_tested.append((str(folder), key))

    def restore(self, archive):
        self.restored_files = True  # from its first file on
        self.restore_goes_on.wait()
        if self.restore_dies:
            raise SystemExit  # the thread ends without a word, as the process would
        self._outage_guard("aio-restore")
        self.restores.append((*self.aio_tested[-1], archive))
        name = self.copies["address"]
        self.domain = name
        self.restored_claim = {"name": name, "username": self.copies["code"]}
        return self.copied_containers

    def copied_model(self):
        return self.apps.get("integration_openai", {}).get(
            "default_completion_model_id"
        )

    def writable(self, folder):
        if folder in self.unwritable:
            raise Unreachable(UNWRITABLE.format(folder))
        self.tested.append(folder)
        return folder in self.repositories

    def ssh_key(self):
        self._outage_guard()
        self.ssh_key_made = True
        return self.SSH_KEY

    def reachable(self, repo):
        self._outage_guard()
        if self.remote_answer:
            raise remote_refusal(self.remote_answer, repo)
        self.tested.append(repo)
        return self.remote_kept

    def start(self, downloading):
        """AIO's start answers once every container it started runs. Its answer streams as AIO's does: each container
        that does not run, in turn, has its image downloaded, with a progress mark, and is started."""
        self._signed_in()
        listed = self.containers()
        read, text = downloads(listed, downloading), ""
        for c in listed:
            if c["state"] == "stopped":
                name = html.escape(c["name"])
                text += f"<div>{name}: {DOWNLOADING}</div><span class='progress-indicator'></span>"
                read(text)
                text += f"<div>{name}: Iniciando el contenedor</div>"
                read(text)
        self.starts += 1
        self.files_at_start = self.files_in
        self.release.wait()
        if self.dies:
            raise SystemExit  # the thread ends without a word, as the process would
        self.stopped = False
        self.states = {id_: (name, "running") for id_, (name, _) in self.states.items()}

    def stop(self):
        """The suite's containers stop; AIO's page lets its forms be posted
        again once they do not run."""
        self._outage_guard()
        self.stops += 1
        self.stopped = True
        self.states = {id_: (name, "stopped") for id_, (name, _) in self.states.items()}

    def containers(self):
        self._outage_guard()
        return [
            {"id": id_, "name": name, "state": state}
            for id_, (name, state) in self.states.items()
        ]

    def occ(self, *args, timeout=120):
        """Nextcloud's command line for the commands the install steps run: settings in, settings out, apps on, the
        teams' groups and folders, and the people's accounts."""
        self._outage_guard("nextcloud")
        self.commands.append(args)
        if args[0].split(":")[0] in ("group", "groupfolders"):
            return self._teams(*args)
        if args[0].startswith("user:"):
            return self._users(*args)
        if args == ("config:list",):
            return json.dumps({"system": self.system, "apps": self.apps})
        if args == ("config:app:get", "aps_suite", "failed", "--default-value=[]"):
            return json.dumps(self.failed_now + self.failed_steps)
        if args[:2] == ("config:app:get", "aps_suite"):
            return self.apps.get("aps_suite", {}).get(args[2], "null")
        if args[0] == "config:app:set" and args[1] == "aps_suite":
            self.apps.setdefault(args[1], {})[args[2]] = args[3].removeprefix(
                "--value="
            )
            return ""
        if args == ("aps_suite:steps", "0021-ia"):
            self._ia_step()
            return ""
        if args == ("aps_suite:steps",):
            if "steps" in self.down:
                raise Unreachable(OCC_FAILED.format("aps_suite:steps"))
            answers = self.apps["aps_suite"]
            # The suite app's apps step enables what is off and names what it could not install.
            missing = []
            for app, name in json.loads(answers["apps"]).items():
                if self._on(app):
                    continue
                if app in self.apps or app in self.store:
                    self.apps.setdefault(app, {})["enabled"] = "yes"
                else:
                    missing.append(f"«{name}»")
            self.failed_now = (
                [
                    f"El paso «0000-apps» falló: Nextcloud no pudo instalar {', '.join(missing)}."
                ]
                if missing
                else []
            )
            if self.failed_steps or self.failed_now:
                raise Unreachable(OCC_FAILED.format("aps_suite:steps"))
            # Its search step builds the index, as the search apps are on.
            self.indexed = self._on("fulltextsearch")
            # Its groups step makes the groups that are missing.
            fixed = Path(__file__).resolve().parents[1] / "suite/lib/groups.json"
            names = {
                group: held["name"].replace("{type}", answers["centre_type"])
                for group, held in json.loads(fixed.read_text(encoding="utf-8")).items()
            }
            names |= {
                team["group"]: team["name"]
                for team in json.loads(answers["teams"])
                if team["group"]
            }
            for group, name in names.items():
                self.groups.setdefault(group, {"name": name, "members": set()})
            # Its folders step makes the folders that are missing; no step here reads their groups.
            for team in json.loads(answers["teams"]):
                if team["folder"] not in self.group_folders:
                    self.group_folders.append(team["folder"])
            # Its welcome step waits for the calendar's link.
            if link := answers.get("efemerides"):
                if "site" in self.down:
                    self.failed_now = [
                        "El paso «0019-welcome» falló: Nextcloud no pudo completar «occ intravox:site»."
                    ]
                    raise Unreachable(OCC_FAILED.format("aps_suite:steps"))
                on = sorted(app for app in self.apps if self._on(app))
                self.sites.append({"apps": on, "efemerides": link})
            return ""
        if args[0] == "config:app:set" and args[3].startswith("--type="):
            value = args[4].removeprefix("--value=")
            self.apps.setdefault(args[1], {})[args[2]] = (
                json.loads(value) if args[3] == "--type=array" else value
            )
            return ""
        if args == ("status", "--output=json"):
            return json.dumps({"installed": True, "version": f"{self.nextcloud}.0.0.0"})
        if args[0] == "app:enable" and len(args) == 2:
            if args[1] not in self.apps and args[1] not in self.store:
                raise Unreachable(OCC_FAILED.format(" ".join(args)))
            self.apps.setdefault(args[1], {})["enabled"] = "yes"
            return ""
        if args[0] == "app:disable" and len(args) == 2:
            if args[1] in self.apps:
                self.apps[args[1]]["enabled"] = "no"
            return ""
        if args == ("admin-delegation:show", "--output=json"):
            return json.dumps(
                [
                    {
                        "id": "ia",
                        "settings": [
                            {
                                "className": name,
                                "delegatedGroups": dict(enumerate(groups)),
                            }
                            for name, groups in self.delegated.items()
                        ],
                    }
                ]
            )
        if args[0] == "admin-delegation:add" and len(args) == 3:
            groups = self.delegated.setdefault(args[1], [])
            if args[2] not in self.groups or args[2] in groups:
                raise Unreachable(OCC_FAILED.format(" ".join(args)))
            groups.append(args[2])
            return ""
        if args[:2] == ("totem:first-setup", "--") and self._on("totem"):
            self.apps["totem"]["first_setup"] = "1"
            return ""
        if args == ("config:app:get", "totem", "first_setup", "--default-value=0"):
            return self.apps.get("totem", {}).get("first_setup", "0") + "\n"
        raise AssertionError(f"the fake suite runs no occ {args}")

    def _on(self, app):
        """Whether Nextcloud has the app enabled for anyone: "yes", or the groups it is limited to."""
        return self.apps.get(app, {}).get("enabled", "no") != "no"

    def browser_texts(self):
        self._outage_guard("nextcloud")
        self.texts_built.append({app for app in self.apps if self._on(app)})

    def secrets(self):
        self._outage_guard()
        if not self.backup_password:
            raise Unreachable(NO_BACKUP_PASSWORD)
        return {
            "passphrase": self.PASSPHRASE,
            "administrator": self.ADMINISTRATOR,
            "backup_password": self.backup_password,
        }

    def _teams(self, command, *args):
        """occ's groups and Groupfolders' folders, as the steps read them. An app's commands fail while it is not enabled,
        as occ does not know them then."""
        failed = Unreachable(OCC_FAILED.format(" ".join((command, *args))))
        app = command.split(":")[0]
        if app != "group" and not self._on(app):
            raise failed
        if (command, args) == ("group:list", ("--info", "--output=json")):
            return json.dumps(
                {
                    gid: {"displayName": g["name"], "users": sorted(g["members"])}
                    for gid, g in self.groups.items()
                }
            )
        if command in ("group:adduser", "group:removeuser") and len(args) == 2:
            if args[0] not in self.groups or args[1] not in self.users:
                raise failed
            if command == "group:adduser":
                self.groups[args[0]]["members"].add(args[1])
            else:
                self.groups[args[0]]["members"].discard(args[1])
        elif (command, args) == ("groupfolders:list", ("--output=json",)):
            return json.dumps(
                [
                    {"id": id_, "mountPoint": mount}
                    for id_, mount in enumerate(self.group_folders, 1)
                ]
            )
        else:
            raise AssertionError(f"the fake suite runs no occ {(command, *args)}")
        return ""

    def _users(self, command, *args):
        """occ's accounts, as the people step reads and sets them: Nextcloud keeps an email trimmed and in lower case,
        and refuses a display name the account already has. occ reads a word that starts with «-» as an option, and
        fails on one it does not know, unless «--» came before it."""
        failed = Unreachable(OCC_FAILED.format(" ".join((command, *args))))
        if (command, args) == ("user:list", ("--info", "--limit=0", "--output=json")):
            return json.dumps(
                {
                    uid: {
                        "display_name": user["name"],
                        "email": user.get("email", ""),
                        "enabled": user["enabled"],
                        "groups": sorted(
                            g
                            for g, group in self.groups.items()
                            if uid in group["members"]
                        ),
                    }
                    for uid, user in self.users.items()
                }
            )
        if command in ("user:disable", "user:enable") and len(args) == 1:
            if args[0] not in self.users:
                raise failed
            self.users[args[0]]["enabled"] = command == "user:enable"
            return ""
        ends = args.index("--") if "--" in args else len(args)
        if any(arg.startswith("-") for arg in args[:ends]):
            raise failed
        args = args[:ends] + args[ends + 1 :]
        if (
            command == "user:setting"
            and len(args) == 4
            and args[1:3] in (("settings", "email"), ("settings", "display_name"))
        ):
            user, _, key, value = args
            if (
                user not in self.users
                or key == "display_name"
                and value in ("", self.users[user]["name"])
            ):
                raise failed
            if key == "email":
                self.users[user]["email"] = value.strip().lower()
            else:
                self.users[user]["name"] = value
            return ""
        raise AssertionError(f"the fake suite runs no occ {(command, *args)}")

    def add_user(self, user, name, password):
        self._outage_guard("nextcloud")
        self.users.setdefault(
            user, {"name": name, "password": password, "enabled": True}
        )

    def group_admin(self, user, groups):
        self._outage_guard("nextcloud")
        if user not in self.users or not set(groups) <= self.groups.keys():
            raise Unreachable(GROUP_ADMIN_FAILED)
        self.sub_admins.pop(user, None)
        if groups:
            self.sub_admins[user] = set(groups)

    def group_admins(self):
        self._outage_guard("nextcloud")
        return {user: sorted(groups) for user, groups in self.sub_admins.items()}

    def calendar(self, owner, name, group, days=()):
        self._outage_guard("nextcloud")
        if days:
            if owner not in self.users or group not in self.groups:
                raise Unreachable(CALENDAR_FAILED.format(name))
            made = {"name": name, "days": {day["id"]: dict(day) for day in days}}
            calendar = self.calendars.setdefault(
                owner, {**made, "editors": "", "link": ""}
            )
            calendar["editors"] = group
            calendar["link"] = (
                calendar["link"] or f"https://fake/{os.urandom(8).hex()}?export"
            )
        calendar = self.calendars.get(owner, {"editors": "", "link": ""})
        return {"shared": calendar["editors"] == group, "link": calendar["link"]}
