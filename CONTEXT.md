<!--
  - SPDX-FileCopyrightText: 2026 APS Conecta
  - SPDX-License-Identifier: AGPL-3.0-or-later
-->

# APS Conecta Gestión AIO

The suite repo: a fork of Nextcloud All-in-One plus the APS layer (bootstrap, Provisionador, suite port,
install steps, Pin file).

## Language

**Suite**:
«APS Conecta Gestión», everything one establishment installs.

**Motto** (lema):
«La salud que compartimos es la que mejora», the suite's slogan. It follows the suite's name on the login and share
pages, in the suite's emails and in the Provisionador.

**Establishment** (establecimiento):
One CESFAM, CECOSF or SAPU, with one installation of the suite.

**Upstream**:
`nextcloud/all-in-one` at the base commit the keep-list names.

**Keep-list**:
The declaration of every path where this repo differs from upstream, each with a reason. The
conformance gate enforces it.

**Suite release**:
One tested set, published as a version of this repo: our master container, our thin Nextcloud image (which carries our
apps at pinned versions, the theme and the Suite app), Caddy, Borg, Speech and reader images, a small address
container, the Entrance and the Place search, all pinned by digest and signed at build, with the pins of Ollama's image and of every Model of its list. A
server takes it only through its channel. No release carries a per-app screenshot (#220): the acceptance run's checks
attach their own screenshots as their evidence.

**Suite app** («Administración de la suite», `aps_suite`):
The Nextcloud app of this repo (aps/suite), built into our thin Nextcloud image and enabled at every start. Only an
administrator reaches it; its OCS API reports the Suite release's version. Its admin section is «Administración de la
suite», where an administrator manages the suite in one place; it records each change made there, and each update of the
suite and of the store apps, in its **Historial** and in Nextcloud's audit log: who, what and when. The Historial also
shows what the server noted of its updates, such as each night held back because its backup failed. A step of it that fails holds back no
other: the wizard names it with what its command said, Nextcloud's «Vista general» shows both to an administrator, and it runs again at the next
update or with «Reintentar». «Vista general» also warns an administrator when ClamAV is on by AIO's switch and the
antivirus app is off or ClamAV does not answer.

**Check after the night** (`NightCheck`):
What the Suite app checks once after each night, with updates paused too: the suite answers, its login page has the APS
brand, its apps are on and ours at the running release's versions, the chosen components' containers run, the Safety
list holds, and the night downloaded the release its channel names. Each check that fails is one notification to every
administrator, which says what to do and goes away once it passes; a healthy night leaves none. A release held back on
purpose and an app an administrator turned off are no failure. When AIO has not answered for a day, it says so.

**Safety list**:
The settings every run of the Suite app's steps sets again, each named in its own step: the antivirus deletes infected
files (`0005-antivirus`), the audit log is on and no «Recordarme» (`0008-security`), and the APS brand (`0012-theme`). It
holds no time limit on a session. When a run undoes an administrator's change to one of them, Nextcloud's log says which
setting, for «Registros» in the administration settings to show. Every other setting an administrator changed stays.

**Suite answers**:
What the install wizard hands to the Suite app as its app configuration before the Suite app's pending steps run, one
key each: `apps`, the Default apps and the Optional apps ticked, and with «IA» on its connector, their names by id as
JSON; `timezone`; the «Centro» answers `centre_code` (the DEIS code), `centre_type` (the register's type),
`centre_comuna_cut` (the comuna's CUT), `centre_short_name`, `centre_name`, `centre_comuna` and `centre_health_service`;
`address`, the Dirección; `teams`, the teams declared on «Equipos», each with its Team group's id and its jefatura's
name, as JSON; `menu_color`, the brand's dark violet; `theming`, the suite's name, address and motto as Nextcloud's
theming takes them, as JSON; and
`ia`, as JSON, once «IA»'s engine runs: the Model picked, what this server gives «IA» — its CPUs, the memory a Model may
take, its graphics card, the Model that a card new to the server could use (`offer`) — and «IA»'s shared destinations;
empty with «IA» off. The wizard runs the steps twice, and hands over the last answer once «IA» and the
calendar are there: `efemerides`, the public link of «Efemérides Salud».
The first of the two runs hands it over empty, so the welcome step (`0019-welcome`) waits for the second.
The apps step (`0000-apps`) runs first, each time the wizard runs the steps, and enables each app of `apps`
that is off; a start of the suite leaves off what an administrator turned off. The establishment step (`0009-establishment`) turns the «Centro» answers into Estadística's `deis_code`,
`establishment_type` and `comuna_cut` and the `establishment` of Recursos Humanos and of Farmacia, and keeps what an
administrator changed afterwards. The groups step (`0011-groups`) runs every time: it makes each group that is missing, the fixed ones of
`aps/suite/lib/groups.json` and the Team groups of `teams`, and keeps a group name an administrator changed. The team
folders step (`0018-team-folders`) runs every time too: it makes each folder that is missing, the fixed ones of
`aps/suite/lib/folders.json`, one per team of `teams` and one per Optional app of `apps` that has a folder, and gives a
folder its groups only as it makes it, so it never changes a grant an administrator or an app changed later. The welcome
step (`0019-welcome`) waits for `efemerides` and then runs every time, after an update from a job once the suite is up:
IntraVox writes «Inicio» from the answers and the apps that are on, the Intranet gets its declared grants and its
advanced permissions again and keeps those an administrator gave other groups, and «Inicio» is the home and Nextcloud's
Dashboard is off until an administrator changes it. The weekly digest's step (`0020-weekly-digest`) runs once, right
after it, on a server with «IA»: «IA» makes its preset Bulletin, «Resumen del establecimiento», which the Jefaturas edit
and may delete for good. The theme step (`0012-theme`) runs every time too: it sets the brand
again, in the colours of the release's brand token file, and writes the establishment's name into the theme from its own
setting `establishment_name`, which is `centre_short_name` until an administrator changes it. «IA»'s step (`0021-ia`)
runs every time, after an update from a job once the suite is up: it sets the connector to the engine and writes the
«IA» contract, and changes the Model only when the server can no longer run it.

**Release candidate** (candidata):
A Suite release before its clean-machine acceptance run: a pre-release under its version, never «Latest». It becomes the
release «Latest» once every check passes, and is withdrawn otherwise.

**Upgrade** (actualización):
A server moves to a newer Suite release through AIO's own nightly job on its channel, from the first release with the
Entrance on: backup, update, start, inside the
ventana nocturna and with no wizard. A night whose backup fails updates nothing: the suite starts on the images it ran,
or, when that start fails because the mastercontainer is already newer, on the ones the mastercontainer names. After
each good backup, before anything is replaced, the server records the Suite release it ran and that backup, and keeps
that release's images until the next good night, so that going back needs no internet
(`Containers/mastercontainer/release-before.sh`). A release marked there as failed on this server is skipped: the nights
make their backup and start the suite as it is, and the administrators' notice says why, until the channel names a newer
release. When an Upgrade leaves the suite down, the Repair command goes back to the recorded release. AIO's Nextcloud
start updates every app the store offers above the installed version when it moves Nextcloud to a newer one, so the store
gate (aps/gates/store.py) fails while the store offers the id of any app of ours
(own, fork or «IA») above its pin in aps/pins.json. Rerunning the one command with a newer release starts the same
update at once: it makes the night's lock file while it has the suite, so no other task gets in before that update, and
the server's next start runs one that a power cut stopped. A pause holds it back, and an equal or older release prints
the address and the version. On a server from before the Entrance the one command changes nothing and says to install in
another server. An
Upgrade never deletes files, accounts, the database, volumes or backups, and keeps the settings an administrator changed
after the install, except the Safety list, which the Suite app sets again after every update, the Intranet's declared
grants and advanced permissions, which it gives back then too, and the search of the team folders' documents, which one
step turns on once, even where it is saved as off. A server that missed nights runs each
release's steps in turn. ADR 0007 records why.

**Pausa de las actualizaciones** (pause):
AIO's switch for automatic updates, turned off by an administrator in «Administración de la suite»: no new Suite release
and no update of a store app, by night or at a start, until an administrator resumes them. The nightly backup keeps
running, and rerunning the one command keeps the pause. A Restored server is paused when the server of its copy was.
_Avoid_: desactivar, apagar las actualizaciones

**Channel** (canal):
The tag of the master container a server follows: `stable` for establishments, `ci` for the test server. `ci` moves
with the nightly test build of main once its checks pass; `stable` moves to a release one day after it became «Latest»,
or the same night when the owner marked it urgent, and never back.

**Ventana nocturna**:
The night hour AIO's backup time sets, 06:00 UTC by default (02:00 or 03:00 in continental Chile), in which the nightly
backup, the Upgrade and the restart happen. An administrator moves it in «Administración de la suite», in the centre's own
time, and rerunning the one command keeps it. A Restored server has the hour of its copy; for a copy without a daily
backup, which holds neither the hour nor the pause, «Revisar» says that the updates are on and at what hour. AIO holds it
in UTC, so when the centre's clock changes it begins an hour earlier or later there: the page gives the date and the new
hour.

**En mantenimiento**:
The branded page our Caddy front shows while the suite is stopped. It follows the state the server's night leaves it: in
the ventana nocturna, the expected return time; while the night restarts a suite that did not come back, which it does
once, that it is restarting; after that, «La suite no pudo volver a iniciar» with the Repair command for whoever
administers it. While the Uninstall runs it says «Esta suite se cerró» and whom to ask for a file, with no hour and no
return; the front has that state only as long as the uninstall holds it, so a suite that is opened again never shows it.
With the suite down for another reason it promises no hour.

**Mi equipo**:
The Suite app's page where a jefatura manages only their own team, without being a Nextcloud administrator.

**Test establishment** (establecimiento de prueba):
APS Conecta's own entries beside the DEIS register, under codes outside DEIS's. «Centro» never lists them, and only
APS's token claims their names — except on the name service's open CI deployment, where a test build's «Centro»
lists the register's test rows, claims them without the token, and a re-claim replaces the last, records and all,
so a wiped machine's hold never blocks the next install (#214); the Repair command's `liberar` frees the machine's
own name. The register may hold further entries — the dev sandbox's among them — which no release's job claims.

**Cut establishment** (establecimiento de corte):
APS Conecta's entries of the corte register (establecimientos-corte.csv), a release's jobs' alone (#218): never listed
in «Centro», claimed with APS's token on every deployment, never freed and replaced. Each installation of a release's
cut has a row of its own, in order — the upgrade path the first of the previous release's own register; the from-scratch acceptance the
second; the Uninstall's run on Debian the third; the one on Ubuntu the fourth, and the fifth for the installation after
it; the restore of the Kept data the sixth; the install on the strict server the seventh — so no two spend one name's Let's Encrypt duplicate-certificate budget: one
certificate per row per cut, five cuts a week, a job run again counting as one more. The restore brings the same centre
back with the certificate it had. A cut takes eight of the 50 names that the Name service gives in a week, for that
restore claims its name twice.

**Operator** (operador):
The person who runs the install.

**Repair command** (comando de reparación, `sudo aps-conecta`):
The one command the installer leaves on the server: it says whether the suite, its address, its disks and its last
backup are well, and offers a restart, unless another task has the suite already, or Nextcloud updates itself: AIO's
page and this command leave that update to end for an hour. When the Entrance alone does not work it says that, and
offers to start it again and nothing else. The night, the start without the server's graphics card, the one that gives
«IA» a new card, this command, AIO's page and the installer's Upgrade have the suite one at a time, and whoever
finds it taken is told by whom. With `destrabar` it cuts a night that hangs, which frees AIO's page and this command. After an
Upgrade that left the suite down it first offers to go back: the whole data of the backup made just before it, together
with the images of the release that made it, for whoever types the centre's name. It makes a Safety copy first, marks
the release that failed, and a power cut on the way leaves what the same command ends. With `disco` it prepares a new
Backup disk. With `abrir` it opens AIO's page to the server's network for 30 minutes, on a free port and only for
whoever has the link it prints; `cerrar` closes it before. With `cuentas` it opens the suite to everyone without the
Accounts review, for when no administrator can make it. With `liberar` it frees the centre's name, to move the
suite to another server or retire this one, once the person at the terminal says yes; the installed Provisionador does
that one. With `desinstalar`, the one action that runs on the server itself, it prints a One-time link to the page that
removes the suite, from a copy of what the mastercontainer's image ships, so it needs no internet; the page is a
service of the server's memory, and once somebody leaves it, or nobody has it open for half an hour, only its lines in
the server's journal stay, and its name as the last one that had the suite.
The server keeps only its launcher; what the rest runs ships in the mastercontainer's image.

**Uninstall** (desinstalación):
What takes the suite off a server, on a page of its own that a One-time link opens: «Antes de empezar», «Qué conservar»,
«Revisar», where the person types «Desinstalar», «Desinstalar» and «Listo». It has the suite as the Repair command does,
closes it to the staff, has AIO make one last backup if the person left it chosen, releases the centre's name, sets aside
the Kept data and only then removes the suite's things, each by its whole name, the Entrance last, and looks at the server again for the
report. The last backup has no time limit, but the person may stop one that hangs, and it counts only when that very run
of AIO's backup container ended well. When it does not, or when the
name service does not release the name, the uninstall is paused, with the suite closed, until the person tries again,
cancels or goes on without it; without the release, the Dirección stays claimed until APS Conecta frees it. A stop before the name is released, or before the first removal when it is not, puts
everything back; from then on what fails is named in the report and the rest goes on, but nothing is removed unless the
Kept data is safe. The staff's files, with their database, and the backups are kept unless the person deletes either, in
«Qué conservar» and then by typing «Eliminar» in «Revisar», once for each; it is an ordinary deletion, not a secure wipe,
and backups on another computer are deleted there. Old backups inside a folder that goes whole, such as
`/opt/aps-conecta`, get the same answer if this server's key opens them; those it does not open stay there, and so does
what an earlier uninstall kept, and «Revisar» and the report name each. Each disk that the suite mounted stays connected
if it holds Kept data; otherwise its mount and its line in `/etc/fstab` go, and it is not formatted. Once started it goes on with the page
closed, and the same command gives another link to where it is. After a power cut nothing goes on by itself, and nothing
of the suite starts with the server: the one command or the Repair command gives a link, whatever was asked of it, and
opening it goes on from the step where it was, with the answers already given. Its memory for that, with a copy of its
code, is in `/var/lib/aps-uninstall` until the page ends, and so is the Repair command's launcher.
It needs nothing of the suite to answer: one that is broken, half installed or without its mastercontainer goes the same
way, with no last backup. While the night, an update, a restore, an install step, the Repair command or a return to the
release before runs, it refuses and names it; a mark that one of them left behind does not count.
What the one command added goes too, as the Installed record says: Docker, if no other container, volume, network or image
is in it, and each package that nothing else needs; the page's own go last, once it ended. ADR 0009 records why.
_Avoid_: reset, clean-up.

**Kept data** (lo conservado):
What the Uninstall leaves for the centre in `aps-conecta/conservado-<date>-<centre>`, at the root of the disk that holds
it, or in `/srv` when that is the system's; on a disk where that `aps-conecta` is one of the suite's own folders, as one
mounted at `/opt` or `/var/lib`, it is in `aps-conecta-conservado` beside it. It holds the staff's files, a copy of the
database, the backups, their key in a file only root reads, LEEME.txt, which says what each thing is, and the report,
informe.txt. Of a database that gives no copy, the last export that AIO made is kept, by its date, and the database's
own folder. It is moved there, never copied, and files and backups on different disks get a folder on each. Backups on
another computer stay there, and only their key is kept here. When there are no files, database or backups to keep on
this server, the folder is in root's home, and when everything is deleted it is `desinstalacion-<date>-<centre>` there,
with the report alone. No installation writes there: a new one on the server only reads its backups, when the operator
restores one.
_Avoid_: backup, for only what is in `copias` is one.

**Installed record** (registro de lo instalado):
What the one command added to the server, and the wizard for an NVIDIA card (ADR 0009), and whether Docker was there, for
whoever removes the suite. It is
`/var/lib/aps-conecta/installed`, which only root reads, with one `<name>=<state>` per line. `docker=added`: the one
command installed Docker, from Docker's own packages; `docker=present`: Docker was there. `python3=added`,
`openssl=added` and `qrencode=added` name each other command it added, and `<package>=added` each package that apt brought
with any of them, by its own simulation; what was there has no line. Each line is
written just before its package is installed, and taken back if that fails; an Upgrade and a rerun keep it. A new install
that fails or is cut before it prints its link removes what it added and then the record; what it could not remove keeps
its line.

**Stored ports** (puertos de la suite):
The ports of this server that the suite uses besides 443 and 80. The installer chooses them before it starts the first
container and writes them in `/var/lib/aps-conecta/ports`, with one `<name>=<port>` per line, and whoever needs one reads
it there. `page` is that of the wizard and of the uninstall's page, usually 8081; `aio`, that of AIO's page, usually 8080;
and `calls`, that of the calls, for TCP and UDP, usually 3478. When another program has a usual one, for TCP or for UDP, it
is the next free one. A rerun, an Upgrade and a restart keep them.

**Entrance** (Puerta de entrada):
The container through which the suite shares 443 and 80 with whatever other program of the server holds them (ADR 0010).
It reads the name each visitor asks for, without decrypting: the suite's goes to our Caddy, or from 80 to its secure
address, and anything else to the other program, which sees the visitor's own address and answers whom the server's
firewall lets through. Whoever cannot be handed back to that program by their own network card, as by a VPN, goes to it
untouched, and gets the suite by its name only on a port that nobody holds. It holds both ports only while it answers,
so without it the other program has them as before. AIO
starts it, keeps it up and updates it like the suite's other containers, but never stops it: a new version takes both
ports from the one that runs, which ends with its last open connection, or after twelve hours, and one that does not serve
within a minute goes, and the one before gets its place back. The Uninstall takes it away last: new visitors go straight
to the other program, and what that program has open through it has an hour to end. The installer tries it, with a stand-in for the suite, before it downloads the suite, and refuses a server where it
does not work or where the other program's answers change. «Administración de la suite» names who else has the ports, as
the server said at the install and in the last night, and tells each administrator once when the Entrance let them go for
more than five seconds or crashed, never of a planned stop, change or restart of the server; where a web server takes the
suite away from whoever comes by a VPN or a direct PPP line, that page and the Repair command say so. No text for a
person names what it is made of.

**Safety copy** (copia hecha antes de volver):
What the Repair command saves of the suite's data as a failed Upgrade left it, just before it goes back, beside the
nights' backups and under a name of its own (`…-before-going-back`), so neither AIO nor the wizard offers it. The server
keeps the last one, and the Repair command shows it with the date it went back.
_Avoid_: backup, for the nights' alone are good to go back to.

**Provisionador**:
The single web wizard that runs the install, opened through the one-time link. It first asks «Instalación nueva» or
«Restaurar una copia».

**One-time link**:
The link the bootstrap prints. Its secret opens a Provisionador session until the wizard closes. The link that opens the
uninstall's page is one too, whether the bootstrap or `sudo aps-conecta desinstalar` prints it.

**Suite port**:
The one adapter through which the Provisionador talks to AIO, the name service and Nextcloud's command
line, reads the server's cores, memory and disks, and mounts the files disk for good. It has a real implementation and
a fake one for tests.

**Name service** (servicio de nombres):
APS's Cloudflare Worker at `gestion-nombres.apsconecta.workers.dev`. Installs never hold APS's Cloudflare
token, only their name's credential: a DEIS code claims its dirección once and gets a credential that changes
only that name's address record and, through acme-dns, its certificate's challenge record, and can release
that name. PR runs use a separate CI deployment, `gestion-nombres-ci.apsconecta.workers.dev`.

**Dirección**:
The establishment's name, `<slug>.gestion.apsconecta.cl`, one per DEIS code. The slug is the short name,
lowercase with accents and «ñ» folded and hyphens, plus the comuna when two short names fold the same.
It points to the server's inside address, which the address container publishes through the name service every 10 minutes.
«Vista general» warns an administrator when that container is missing or its last publish failed.

**Install step**:
One idempotent unit of the install, with the steps it depends on.

**End-of-install check**:
The differences, step by step, between what each install step declared and what holds now: the running suite, and
for people also what «Equipos» declares now. «Listo» needs it clean.

**Passwords file** (archivo de contraseñas):
The root-only file on the server with each person's first password, the administrator's, AIO's passphrase and the
encryption password of AIO's backup, which a restore asks for. «Listo» hands it over, at a first install once the
Recovery sheet was downloaded; then the wizard closes.

**Recovery sheet** (hoja de recuperación):
One printable page with the suite's address, where the Backup destination is, the key that opens the copies and the port
that the calls use, and no account or other secret. «Listo» is finished at a first install only once it was downloaded.

**Copies view** (vista de las copias):
What the wizard opens on «Restaurar una copia», before the server has its Dirección: another server's Backup
destination, on a connected disk or in a folder, read-only under a layer that takes what Borg writes, or on another
computer over SSH, which takes AIO's key and is refused once it identifies itself differently. The wizard reads the
dates, the sizes and the establishment there and has AIO test the copies and restore the one the operator picks. It
refuses copies in use and, before anything on the server changes, a copy whose Nextcloud the release's Suite app does not
run on. On a disk or in a folder it breaks no lock; on another computer, Borg there removes a lock only
when the process of that computer that held it has ended. The backups in Kept data on this server are offered with their
centre and date, open with the key beside them, and may come back onto the disk that holds them. When the look or the
restore ends, or the Provisionador starts again after one cut short, nothing of it stays: no mount, no container, no key.

**Restored server** (servidor restaurado):
A server whose wizard restored a copy before the install. AIO's own restore, repeated where AIO needs it twice, brings
back the files, the accounts and the settings, onto the disk the operator picked for the staff's files; the centre comes
from the copy, and its Dirección moves to this server. The teams come from the copy too, from the Suite answers. The install then reconciles what came back, and
gives no account a new password. The restore waits for the operator's word that the old server is off, for two
servers must not write to the same copies. A restore that is cut leaves the copy as it was, and the wizard repeats it
onto the same disk. A copy that a newer Suite release made is refused before anything changes, with the release to
install first: the copy's Suite app carries its release's version. So is a copy from before that app, whose release came
before the Entrance.

**Accounts review** (revisión de cuentas):
What a server waits for after any restore but the Repair command's way back to last night's copy, for a copy brings back
the accounts and passwords of its day. From the suite's first answer only an administrator enters, whatever the way in:
a browser, a client, an app password, an open session, a public link or an app's public page. Everyone else gets the
waiting page, and a client the answer of a server in maintenance, so it keeps what it has. In «Administración de la
suite» an administrator marks the accounts of who has left, each with when it was last used in the copy, and one button
disables them, opens the suite to everyone and leaves a line in the Historial. The restore leaves its mark in the data
folder before it replaces anything; no copy holds it, and only the review or the Repair command's `cuentas` removes it.

**Component** (componente):
An optional AIO container the suite runs, switched on with AIO's own switch: Talk, Euro-Office, Imaginary, ClamAV and
full-text search, and Talk recording on a server that passes the recording threshold. Every other optional container
stays off. An administrator turns Talk, Euro-Office, ClamAV and full-text search on or off in «Administración de la
suite»: the choice waits in AIO for the next ventana nocturna, and an upgrade keeps it. A Component that is off loses no
data: its volumes, its app's settings and what staff wrote come back with it. «Vista general» warns an administrator when full-text search is on by AIO's switch and one of its apps is off or
its engine does not answer.

**IA**:
The suite's AI, an optional install step, off by default, that the operator turns on or off on «Revisar» while the wizard is
open: one choice carries every piece. Our «ollama» community container beside Nextcloud, on the server's dedicated GPU,
of any brand, when it has one that Ollama can use, serves the Model, and Nextcloud's OpenAI-compatible connector points at
it, so Nextcloud's apps have a text-generation provider. The «IA» app, which reviews documents and writes Bulletins with
the Model, installs with the same choice. Once the Model is loaded, the
install log says where Ollama runs it: the graphics card, part of it there, or the processor. No data leaves the server.

**Model list** (lista de modelos):
the language models a Suite release may serve, each with its tag, digest, download size, memory need — from its
published requirements — where it runs (CPU and GPU, or GPU only) and its connector settings: Gemma 4 E2B, Gemma 4 E4B,
Qwen 3.5 9B and Gemma 4 12B. Each release pins every Model by its tag and digest, and the pins gate asks Ollama's
registry that every tag still serves its pin. «Revisar» offers the Models the fit rule allows — speech and the reader budgeted first,
E2B and E4B alone on a CPU-only server, integrated graphics counting as one, and on a dedicated GPU also the larger ones
its memory holds — each with its download size, and preselects E4B where an NVIDIA card holds it and E2B elsewhere: with a
GPU, every one but E2B, and but E4B on NVIDIA's, says that APS Conecta has not tested it on a graphics card. It
marks an AMD or Intel GPU «sin probar», and says what an NVIDIA one lacks when Docker does not reach it. The Operator can pick another fitting one, and the disk check counts the chosen Model's
download with the engine images. On a Restored server «Revisar» marks the copy's Model while this server can run it, and E2B
otherwise; what the operator picks there takes its place. Once «Instalar» was pressed, «Revisar» marks the Model in use instead, wherever it was
chosen, and shows it also when it is none of those.

**Model** (modelo):
the language model the admin chose from the Model list — on «IA»'s admin page after «Listo», and before it the
operator's pick on «Revisar», or the restored copy's; the preselected one while there is neither. The
engine serves it under a tag the suite builds from the Model's pin on the server, with the CPUs the suite may run on as its
thread count. An upgrade keeps the Model the connector holds while the server can run it, also once the Model
list no longer carries it. Only when the server cannot, or the engine no longer holds one that left the list, does
E2B take its place, which the administrators are told: the old Model answers until the new one is downloaded and
answers, and is deleted then. One fitted to the GPU alone also gives way when Ollama does not use the GPU, or it does
not answer: to the Model in use when the processor can run it, also one off the Model list, and otherwise to E2B. At each
boot the server applies the same rule to the Model in use: when only a graphics card it lost could hold it, E2B takes its
place, once downloaded and answering, and the administrators get one notification. A card that is new to the server, or
comes back, goes to the engine and the Speech model at that same boot, and the Model in use stays: when the card holds a
larger one that «Revisar» would mark, the administrators get one notification, and an admin picks it on «IA»'s page.

**«IA» contract** (contrato de «IA»):
what the Suite app's step (`0021-ia`) writes into «IA»'s app config, for «IA»'s access rules, its admin page and Off-hours
runs. It writes every key at each run but the two starting lists, `ia_groups` and `protected_folders`, which it writes
once and before the rest, the first time it finds «IA» on without them: at the install, during the first update that
brings them or when «IA» is turned on later. From then on they are the centre's, an empty list too.

- `engine_url` (string): the engine's base address, `http://nextcloud-aio-ollama:11434/`; Ollama's API is under `api/`.
- `reader_url` (string): the reader's base address, `http://nextcloud-aio-reader:8000/`.
- `embeddings` (array): where «IA» asks for vectors, an object with `url` (the engine's base address) and `model` (the
  embedding model's Ollama tag), both or neither: empty where the embedding model does not run, and «IA» then searches
  by words alone.
- `embeddings_device` (string): `cpu` where the embedding model runs on the processor, for the server has no graphics
  card whose memory holds it whole beside the Model, and «IA» asks the engine for vectors there (`num_gpu` 0); empty
  where the card holds both, or where the embedding model does not run, and the engine then decides.
- `models` (array): the Models that fit this server, in Model list order, each an object with `model` (the Ollama
  tag), `name` (the label), `download_gb` (number, the download size in GB) and `settings` (the connector settings of
  the Model's own, by `integration_openai` key: `llm_extra_params`, a JSON string; no key when the Model needs none, and
  a switch to it then clears the connector's).
- `gpu_vendor` (string): the vendor of the dedicated graphics card the engine is given, `nvidia`, `amd` or `intel`;
  empty with none, which integrated graphics and an NVIDIA card without its driver or its Container Toolkit count as.
  Whether Ollama uses the card is not in it.
- `preselected_model` (string): the tag of the Model that takes the place of one the server cannot run, E2B: one of
  `models`.
- `off_list_model` (string): the tag of the Model in use when the Model list no longer carries it, which asks the admin
  for another; empty while it does. A switch on «IA»'s page leaves it until the next run: the notice stands only while
  the connector still holds that tag.
- `backup_time` (string): the time of AIO's nightly backup, `HH:MM` UTC, as AIO holds it: written at
  every run and each time an administrator moves the ventana nocturna.
- `ia_groups` (array): the ids of the groups that use «IA» beside the administrators. It starts as `cat-jefaturas` and
  `role-secretario-direccion`.
- `protected_folders` (array): the mount points of the team folders «IA» does not read by itself. It starts as
  `Unidades/Dirección` and `Unidades/Subdirección`.

The connector's `default_completion_model_id` holds the Model in use: its tag, or its tag with `-aps`, the one the suite
builds with this server's CPUs as its thread count.

**Embedding model** (modelo de vectores):
bge-m3, which turns text into the vectors «Buscar en documentos» in «IA» searches by meaning with. The release pins it
in the same file as the Model list, and the pins gate checks it, but it is no Model: it writes nothing and «Revisar»
never offers it. The engine keeps it loaded beside the Model: on the graphics card Ollama uses where its 2 GiB fit whole
after the Model in use, and otherwise on the processor where they fit in the server's memory after the suite, speech, the
reader and the Model in use, which takes none there while the card holds it. Elsewhere, or when its
download fails, the step skips it, the install log says so and «IA» searches by words alone. The disk check counts its
download where it may run.

**Speech model** (modelo de voz):
Parakeet Ultra (8-bit), NVIDIA's Parakeet TDT 0.6B v3 as Moondream trained it further, the suite's one speech-to-text
model, served by our own image (`aps/images/speech`), which each Suite release builds for amd64 and arm64 and pins by
digest. It runs on the server's dedicated GPU, of any brand, where its 2 GiB fit whole after the Model and the embedding
model (ADR 0006) and while it passes a check at start, and otherwise on the processor (ADR 0004). «IA» runs it as our «speech» community container beside Ollama, on a server with 14 GiB of memory or
more; below that the step skips it and the install summary says why.

**Reader** (lector):
our own image (`aps/images/reader`) that turns one file into passages, each with its text and its place in the file, for
«Buscar en documentos» in «IA», with OCR in Spanish for scans. It runs as two containers of the same image: the
supervisor, on the suite's network, and the parser, which alone opens the file and has no network. It keeps no file.
«IA» runs them as our «reader» community container, with 1 GiB of memory between both, which the fit rule counts for
every Model but the one in use.

**Place search** (buscador de lugares):
The container that finds streets, places and addresses of all of Chile while a person types, for Territorio (ADR 0011):
Photon in our own image (`aps/images/places`), which each Suite release builds and pins by digest. It comes with every
server and nobody chooses it. Only the suite's network reaches it, and it keeps no log of what is searched. It downloads
its data by itself, about 630 MB, and renews them each week; until the first ones come it answers that it is not ready,
which is no fault. The suite starts, updates and backs up without it, and each start tries it again. Its data are not in
the backup. The Suite app gives Territorio its address once (`0023-place-search`).

**Files disk** (disco de archivos):
The disk the staff's files live on, chosen on «Almacenamiento» until «Instalar»: by default the one with the most free
space that may hold them. The system disk may hold them with room for the suite's and the install's own files', and for
a first backup's too when the backup has nowhere else to go; it keeps them in AIO's own volume. Another disk needs ext4,
xfs or btrfs and room for the install's own files, a USB disk never may, and the install mounts it for good and has AIO
keep the files in its aps-conecta/archivos folder. On a Restored server it is the disk the copy was restored onto.

**Backup disk** (disco de copias):
A disk other than the system disk that the operator chose on «Almacenamiento» as the backup destination: the backup goes
in its aps-conecta/copias folder, and the install mounts it for good, as it mounts the files disk. A USB disk may be
one. After «Listo» the Repair command prepares another one: it offers only disks nothing uses, never the system disk, the
Files disk or the current Backup disk, uses a compatible format (ext4, xfs or btrfs) as it is, and erases any other disk
only after it showed what the disk holds and the person typed its name. It mounts the disk the same way and moves the
Backup destination there; the old copies stay where they are. Only the Repair command ever formats a disk.

**Backup destination** (destino de las copias):
The one place AIO's nightly backup goes, which the operator chooses on «Almacenamiento» until the install's «Listo»: the
backup folder, the aps-conecta/copias folder of another disk, USB included, which the install mounts for good, or a
repository on another computer over SSH, the establishment's own or a Borg hosting service's, which takes AIO's key. On
a server where no other disk may hold it, one drive being one disk, the backup folder, chosen already when the system
disk has room for it. The install tests it before handing it to AIO, a test file written in a folder or the other
computer reached with Borg, and warns when it sits on the files disk's drive. AIO's nightly backup sends nothing to a
computer that identifies itself differently from the one that test reached. A Restored server's may be the one its copy
came from, and its copies go on there. After «Listo», an upgrade included, AIO holds it and an administrator changes it
in «Administración de la suite», which shows it with the last backup's result and time: to the backup folder, to a
Backup disk the server mounts already or to another computer over SSH, each tested before AIO takes it. The Repair
command moves it to a new disk. The old copies stay where they are, and go on there when the destination comes back.

**Backup folder** (carpeta de copias de seguridad):
`/var/backups/aps-conecta` on the server: the backup destination on the system disk.

**Team** (equipo):
A sector, program or unidad of the establishment: a shared folder where every staff member works, and its jefatura's
cargo account. A sector or a unidad also has a Team group.

**Sector** (sector):
A territorial Team, drawn on the territory map.

**Programa** (programa):
A transversal Team: staff from any sector or unidad work in it (Programa Infantil coordinates children's care). It has
only its jefatura account, no member list and no Team group.

**Unidad** (unidad):
A physical unit inside the CESFAM, such as an office, declared on «Equipos»: the standard SOME, Farmacia, Dental, OIRS
and Estadística-REM, or any other the operator adds (Vacunatorio, Laboratorio…). Like any team it has its shared folder
under «Unidades», and its jefatura is a cargo account: `jefe.<unidad>`, «Jefe/a de <Unidad>», but SOME's (`jefe.some`)
and Farmacia's (`jefe.farmacia`), which keep their own cargos. Dirección and Subdirección are fixed private unidades
the operator never declares, and Recursos Humanos keeps arriving with its optional app.

**Team group** (grupo de equipo):
The group of a sector or a unidad: id `team-<slug>`, never `role-`, named as the Team. Its members are the people
«Sector o unidad» places in it and its jefe cargo account, which alone administers it.

**Sector o unidad**:
The planilla's column that places a person in one declared sector or unidad, or in none when blank, as it must be for
the directorate's cargos: a Team group's jefatura can set its members' passwords.

**REM folder** (carpeta «REM»):
Estadística's team folder, made when the operator ticks Estadística on «Revisar»: every staff member reads it; the
jefaturas, the Encargado/a de Estadística (REM) and the administrators read, write and delete in it without sharing it;
and Estadística keeps its groups from then on. It is no Team's folder. The Suite app also delegates Estadística's
settings to the jefaturas and the Encargado/a, once, on a new server and on one that updates, and only adds: another
group's delegation and grant stay.

**Person** (persona):
A staff member loaded from the people spreadsheet.

**People spreadsheet** (planilla):
The workbook the operator downloads on «Equipos», fills in and uploads, saved as Excel or CSV: one person per row with
usuario, nombre, apellidos, correo, cargo, «Sector o unidad» and primer administrador, the cargo chosen from the
establishment's list. It starts with the grey rows, and its download waits until «Equipos» is saved.

**Grey row** (fila gris):
The planilla's locked row for a cargo account: its username, its cargo and, for a sector's or a unidad's jefatura,
«Sector o unidad». An upload skips it by its content, in Excel and in CSV; it need not be there.

**Cargo**:
A person's job, chosen from the establishment's list. It places the person in one category: Jefaturas, Clínicos,
Técnicos or Administrativos. Farmacia's are two: «Jefe/a de Farmacia (Director/a Técnico/a)», in Jefaturas, held by
the cargo account `jefe.farmacia`, and «Químico/a Farmacéutico/a», in Clínicos, which any number of people may hold.

**Cargo account** (cuenta de cargo):
A standing account for a position: director, subdirector, the jefaturas. Cargo accounts alone hold these positions'
cargos, one holder per post: the planilla offers them to no person and its upload refuses them. The director's and subdirector's administer
«Todo el personal»: each can set a temporary password for a staff member and create, disable or delete staff accounts,
never an administrator's. A sector's or unidad's jefatura does so through its Team group, for that group's members; a
program's administers no group.
The group «Cargos» holds exactly the cargo accounts.

**Service account** (cuenta de servicio):
An account no person holds: the owner of «Efemérides Salud» (`efemerides-salud`), and «IA»'s own (`ia-lectura`) and its
Recordings account (`ia-grabaciones`), where «IA» made them. The group «Cuentas de servicio» holds exactly the service
accounts the server has. Neither it nor «Cargos» grants a folder, an app or a role.

**Efemérides Salud**:
The calendar of health days, each repeating every year with its source (`aps/provisionador/efemerides.csv`). A service
account owns it, the group Jefaturas edits it, and «Inicio» reads its next days at its public read-only link, so the
Jefaturas alone have it in their Calendario until a person adds it to theirs, read only, with «Agregar a mi calendario»
in «Inicio». The install writes the days once: an upgrade keeps what the Jefaturas changed or erased.

**Jefe/a de Unidad**:
The cargo of every declared unidad's jefatura but SOME's and Farmacia's, held by its cargo account (`jefe.dental`,
«Jefe/a de Dental»), in Jefaturas.

**Jefe/a de Programa**:
The cargo of every declared program's jefatura, held by its cargo account (`jefe.cardiovascular`, «Jefe/a de Programa
Cardiovascular»), in Jefaturas. A program has no group and no member list: only its jefatura account. When a sector or
unidad already holds the username, it is `jefe.programa-<program>` (`jefe.programa-dental`). A program
whose `jefe.programa-<program>` a sector or unidad also holds is refused on «Equipos».

**Retire** (retirar):
Disable a person's account and remove it from every group the install manages, keeping their files and shares.

**Temporary password** (contraseña temporal):
The password a jefatura or an administrator sets, in person, for someone who lost theirs. The person replaces it at
once with one only they know.

**Own app**:
An app whose code lives in an APS-Conecta repo.

**Fork app**:
An upstream app kept as an APS-Conecta fork, with our changes as commits.

**Store app**:
An unmodified upstream app from the Nextcloud app store. The Suite app updates it every night, once AIO's night started
the suite again and unless AIO's automatic updates are paused, with the apps the Components bring, and never an own or
fork app. One that fails stays at its version, and «Vista general» names it until the next night, or says that the store
did not answer.

**Default app**:
An app installed on every establishment, without a question. One that a Suite release adds installs in the night that
brings the release, once: the Suite app turns on no app the server had before.

**Optional app** (aplicación opcional):
An app offered in the Provisionador, off by default.

**App release**:
A GitHub Release of an own or fork app with four assets: `<id>.tar.gz`, `info.xml`, `SHA256SUMS` and
`SHA256SUMS.minisig`, signed with the app key.

**App key** (clave de aplicaciones):
The key that signs every App release. Its public half ships in each Suite release, and the install verifies each own
and fork app against it before unpacking it.

**Pin file** (`aps/pins.json`):
The only list of the apps the suite adds, and of the forks that replace a component's app, with the App release tag of
each own and fork app; the other components' apps come with AIO's switches, «IA»'s app, marked `ai`, with its step, and
its connector with the Suite app's or, turned on later, that step. The release build proves each pinned release against
the app key and bakes it into our Nextcloud image, with the list itself: the Suite app reads there the Default apps a
release added. Upstream's image digests stay in AIO's container list.

**Brand token file** (ficha de tokens de marca):
The one committed source of the palette and the font pairing, by role. No other file carries a brand colour; the theme
maps its roles onto Nextcloud's variables, and no app reads it.

**Brand manual** (manual de marca):
The brand's rules, meaning the palette and where each colour may be used, the type and the logo, as the docs page
«Marca» states them.
_Avoid_: brandbook, kit

**Variable map** (mapa de variables):
Which brand role each Nextcloud theming variable takes. The theme sets it, and apps take the brand only through those
variables.
