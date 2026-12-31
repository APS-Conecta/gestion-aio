# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the one command added to the server besides the suite, Docker first of all, through the page's HTTP API (seam 4),
over test_removal.py's fake server; and what takes the page's own packages once it ended (seam 3)."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "provisionador")]
import added
import machine
import names
import run
import test_delete
import test_removal
from stages import look_again, remove_added
from test_removal import FOLDER

STEP = "Quitar lo que agregó la instalación"
DOCKER = "Docker <support@docker.com>"
# What the one command brought, each with what it needs; netbase came with Docker, and Python needs it too.
BROUGHT = {
    "docker-ce": ["docker-ce-cli", "containerd.io", "iptables"],
    "docker-ce-cli": [],
    "containerd.io": [],
    "iptables": ["libxtables12", "netbase"],
    "libxtables12": [],
    "netbase": [],
    "python3": ["netbase"],
    "openssl": [],
    "qrencode": ["libqrencode4"],
    "libqrencode4": [],
}
WITH_PAGE = {"python3", "netbase", "openssl", "qrencode", "libqrencode4"}
GOES = "Se quita: lo instaló la suite y ningún otro programa lo usa."
OTHERS = "Otros programas que agregó la instalación"


class Added(test_removal.Removal):
    """A server where the one command brought Docker, and where nothing else uses it."""

    def setUp(self):
        super().setUp()
        for kind, name in (
            ("containers", "inventario"),
            ("volumes", "inventario_datos"),
            ("networks", "inventario"),
            ("images", "registro/inventario:1"),
            ("images", "ollama/ollama:latest"),
        ):
            del self.held[kind][name]
        self.save()
        self.packages["members"] = []
        self.packages["spaces"] = ["moby", "moby_history", "plugins.moby"]
        for name, needs in BROUGHT.items():
            self.package(name, *needs, asked=name in names.DOCKER_PACKAGES)
        for name in ("python3", "openssl", "qrencode"):
            self.packages["packages"][name]["asked"] = True
        self.package("bash", asked=True)
        self.record("docker", *BROUGHT)
        self.source = "Signed-By: " + str(names.DOCKER_KEY)
        for path, text in (
            ("apt/sources.list.d/docker.sources", self.source),
            ("apt/sources.list.d/otra.list", "deb https://otra.example x main"),
            ("apt/keyrings/docker.asc", "clave"),
            ("etc/docker/daemon.json", "{}"),
            ("containerd/meta.db", ""),
            ("opt/containerd/bin/runc", ""),
        ):
            (self.dir / path).parent.mkdir(parents=True, exist_ok=True)
            self.write(path, text)
        self.with_docker = (
            *names.DOCKER_FOLDERS,
            *names.CONTAINERD_FOLDERS,
            names.DOCKER_SOURCE,
            names.DOCKER_KEY,
        )

    def package(self, name, *needs, asked=False):
        maker = DOCKER if name in names.DOCKER_PACKAGES else "Alguien <a@example.org>"
        about = {"needs": needs, "maker": maker, "asked": asked}
        self.packages["packages"][name] = about
        self.save_packages()

    def record(self, *added_names):
        lines = "".join(f"{name}=added\n" for name in added_names)
        self.write("lib/aps-conecta/installed", lines)

    def there(self):
        held = json.loads((self.dir / "packages.json").read_text(encoding="utf-8"))
        return set(held["packages"])

    def last(self):
        """What packages.sh is left to purge, and the reports it is told of."""
        file = names.HALF_WAY / "last"
        lines = file.read_text(encoding="utf-8").splitlines() if file.exists() else []
        return (
            {line for line in lines if line[0] != "/"},
            {line for line in lines if line[0] == "/"},
        )

    def review(self):
        """What «Revisar» says of Docker and of the other packages."""
        rows = self.person().get("/api/review")[1]["rows"]
        said = {row["label"]: row["value"] for row in rows}
        return said["Docker"], said.get(OTHERS)

    def removed(self):
        """Uninstalls; the report. Whatever the record does not name is there yet."""
        others = {*self.packages["packages"]} - {*BROUGHT}
        shown = self.remove()
        self.assertLessEqual(others, self.there())
        self.steps = {step["label"]: step["state"] for step in shown["steps"]}
        return self.report()["file"]

    def assert_docker_stays(self, why, later=""):
        """«Revisar» says why beforehand, or something `later` changes that, and the report says it too."""
        self.assertEqual(self.review()[0], later or why)
        self.assertIn(f"- Docker: {why}\n", self.removed())
        self.assertIn("docker-ce", self.there())
        for path in self.with_docker:
            self.assertTrue(path.exists(), path)
        self.assertFalse([c for c in self.calls() if c.startswith("groupdel")])

    def assert_whole_but_for(self, kept):
        """Nothing failed: each of these things, with why, is told among what goes on in the server, and there alone."""
        self.assertEqual(self.steps[STEP], "green")
        report = self.report()
        self.assertTrue(report["clean"])
        rows = {
            section["title"]: {row["label"]: row["value"] for row in section["rows"]}
            for section in report["sections"]
        }
        gone = rows["Lo que se quitó"]
        self.assertEqual(gone["La suite, sus aplicaciones y sus servicios"], "Quitados")
        self.assertEqual(gone["Lo que no se pudo quitar"], "Nada")
        self.assertLessEqual(
            kept.items(), rows["Lo que sigue en este servidor"].items()
        )
        self.assertNotIn("No se quitó", report["file"])


class EverythingGoes(Added, test_delete.Asked):
    def test_with_the_files_and_the_backups_deleted_docker_goes_too_and_the_report_is_told_of(
        self,
    ):
        self.delete(*test_delete.BOTH)
        report = self.report()
        self.assertTrue(report["clean"])
        self.assertIn("- Docker: Quitado\n", report["file"])
        self.assertIn("Las copias de seguridad: Eliminadas", report["file"])
        for path in self.with_docker:
            self.assertFalse(path.exists(), path)
        self.assertEqual(self.last(), (WITH_PAGE, {str(self.home() / "informe.txt")}))


class DockerGoes(Added):
    KEY_USED = "Otra lista de paquetes de este servidor la usa, así que se dejó."

    def test_old_backups_and_what_was_kept_in_dockers_folder_are_not_lost(self):
        docker = names.DOCKER_FOLDERS[0]
        earlier = docker / "aps-conecta/conservado-2026-01-02-otro"
        (earlier / "archivos").mkdir(parents=True)
        self.repository(docker / "aps-conecta/copias", "[repository]")
        # an image's own, which goes with the image
        self.held["driver"] = "btrfs"
        self.repository(docker / "btrfs/subvolumes/capa", "[repository]")
        # one that Docker keeps, for it goes only once it is empty
        volume = "nextcloud_aio_backupdir"
        self.repository(docker / f"volumes/{volume}/_data", "[repository]")
        self.held["volumes"][volume] = None
        self.save()
        rows = {
            row["label"]: row["value"]
            for row in self.person().get("/api/review")[1]["rows"]
        }
        self.assertIn(f"{docker}/aps-conecta/copias/borg", rows["Copias de seguridad"])
        self.assertNotRegex(rows["Copias de seguridad"], "btrfs|volumes")
        shutil.rmtree(docker / f"volumes/{volume}/_data/borg")
        shutil.rmtree(docker / "btrfs")
        report = self.removed()
        kept = self.dir / "srv" / FOLDER / "copias-2/borg/config"
        self.assertEqual(kept.read_text(), "[repository]")
        self.assertTrue((earlier / "archivos").exists())
        self.assertEqual([path.name for path in docker.iterdir()], ["aps-conecta"])
        self.assertIn("- Docker: Quitado\n", report)
        self.assertIn(f"- La carpeta {docker}: Se queda, porque guarda", report)
        self.assertTrue(self.report()["clean"])

    def test_docker_goes_with_all_it_brought_and_the_page_keeps_what_it_runs_on(self):
        said, others = self.review()
        self.assertEqual(said, GOES)
        self.assertEqual(
            others,
            "Al final se quitan los que nadie más necesita: openssl, python3, qrencode.",
        )
        report = self.removed()
        self.assertEqual(self.steps[STEP], "green")
        self.assertTrue(self.report()["clean"])
        self.assertEqual(self.there(), {"bash", *WITH_PAGE})
        for path in self.with_docker:
            self.assertFalse(path.exists(), path)
        self.assertTrue((names.APT / "sources.list.d/otra.list").exists())
        self.assertIn("groupdel docker", self.calls())
        for line in (
            "- Docker: Quitado\n  Al reiniciar el servidor",
            f"- {OTHERS}: Quitados: iptables, libxtables12",
            "Se quita al cerrarse la página: el comando «aps-conecta», la copia de esta página, libqrencode4, netbase, openssl, python3, qrencode.",
        ):
            self.assertIn(line, report)
        reports = {
            str(folder / test_removal.FOLDER / "informe.txt")
            for folder in (self.disk, self.dir / "srv")
        }
        self.assertEqual(self.last(), (WITH_PAGE, reports))

    def test_a_look_asks_only_once_whether_docker_goes(self):
        person = self.person()
        for page in ("keep", "review"):
            with self.subTest(page):
                before = len(self.calls())
                self.assertEqual(person.get(f"/api/{page}")[0], 200)
                asked = [c for c in self.calls()[before:] if c.startswith("ctr ")]
                self.assertEqual(len(asked), 1)

    def test_docker_is_asked_nothing_once_it_is_gone(self):
        self.removed()
        calls = self.calls()
        purge = next(i for i, c in enumerate(calls) if " -s " not in c and "purge" in c)
        self.assertFalse([c for c in calls[purge:] if c.startswith("docker")])

    def test_a_volume_without_a_name_that_the_suite_has_goes_with_it(self):
        volume = "ab" * 32
        self.held["volumes"][volume] = None
        self.held["anonymous"][volume] = ["nextcloud-aio-nextcloud"]
        self.save()
        self.assertEqual(self.review()[0], GOES)
        self.held["anonymous"][volume] = []
        self.save()
        self.assertIn(volume, self.review()[0])

    def test_containerd_that_was_there_before_docker_stays_with_its_folders(self):
        self.record("docker", *{*BROUGHT} - {"containerd.io"})
        self.packages["spaces"].append("k8s.io")
        self.save_packages()
        report = self.removed()
        self.assertIn("- Docker: Quitado\n", report)
        self.assertIn("containerd.io", self.there())
        for path in (*names.CONTAINERD_FOLDERS, names.DOCKER_SOURCE, names.DOCKER_KEY):
            self.assertTrue(path.exists(), path)
        for path in names.DOCKER_FOLDERS:
            self.assertFalse(path.exists(), path)
        self.assert_whole_but_for(
            {
                f"El archivo {names.DOCKER_SOURCE}": "Hay otros paquetes de Docker en este servidor, así que se dejó.",
                f"El archivo {names.DOCKER_KEY}": self.KEY_USED,
            }
        )

    def test_a_record_without_the_packages_removes_only_what_it_names(self):
        self.record("docker", "qrencode")
        self.assertEqual(self.review()[0], GOES)
        self.removed()
        gone = {"docker-ce", "docker-ce-cli"}
        self.assertEqual(self.there(), {"bash", *BROUGHT} - gone)
        self.assertEqual(self.last()[0], {"qrencode"})

    def test_a_key_that_another_list_uses_and_a_group_with_members_stay(self):
        self.write(
            "apt/sources.list.d/otra.list", f"deb [signed-by={names.DOCKER_KEY}]"
        )
        self.packages["members"] = ["ana"]
        self.save_packages()
        self.removed()
        self.assertFalse(names.DOCKER_SOURCE.exists())
        self.assertTrue(names.DOCKER_KEY.exists())
        self.assertNotIn("groupdel docker", self.calls())
        self.assert_whole_but_for(
            {
                f"El archivo {names.DOCKER_KEY}": self.KEY_USED,
                "El grupo docker": "Alguien le agregó cuentas, así que se dejó.",
            }
        )

    def test_the_step_run_again_does_what_is_left(self):
        real, tried = machine.remove_folder, []

        def remove(path):
            tried.append(path)
            if tried == [str(names.DOCKER_FOLDERS[0])]:
                raise machine.Stays(machine.MOUNTED)
            real(path)

        order = [step for step in run.ORDER if step is not look_again]
        with (
            mock.patch.object(run, "ORDER", (*order, remove_added, look_again)),
            mock.patch.object(machine, "remove_folder", remove),
        ):
            self.removed()
        self.assertEqual(tried.count(str(names.DOCKER_FOLDERS[0])), 2)
        self.assertTrue(self.report()["clean"])
        self.assertEqual(self.last()[0], WITH_PAGE)


class DockerStays(Added):
    def test_it_was_there(self):
        self.write("lib/aps-conecta/installed", "docker=present\nqrencode=added\n")
        self.assert_docker_stays("Se queda: ya estaba en este servidor.")
        self.assertEqual(self.there(), {"bash", *BROUGHT})
        self.assertEqual(self.last()[0], {"qrencode"})

    def test_nobody_wrote_down_who_brought_it(self):
        (self.dir / "lib/aps-conecta/installed").unlink()
        self.assertEqual(self.review()[1], None)
        self.assert_docker_stays("Se queda: no hay un registro de quién lo instaló.")
        self.assertEqual(self.there(), {"bash", *BROUGHT})
        self.assertEqual(self.last()[0], set())

    def test_somebody_put_another_in_its_place(self):
        del self.packages["packages"]["docker-ce"]
        self.package("docker.io", "docker-ce-cli")
        self.review()
        report = self.removed()
        self.assertIn("- Docker: Se queda: ya no es el que instaló la suite.", report)
        self.assertTrue(names.DOCKER_FOLDERS[0].exists())
        self.assertIn("docker-ce-cli", self.there())

    def stays_with(self, kind, name, held, called):
        self.held[kind][name] = held
        self.save()
        self.assert_docker_stays(f"Se queda, porque tiene algo más: {called} {name}.")
        self.assertIn(name, self.docker()[kind])

    def test_another_container(self):
        image = f"{test_removal.OURS}caddy"
        self.stays_with("containers", "inventario", [image, "exited"], "el contenedor")

    def test_another_volume(self):
        self.stays_with("volumes", "inventario_datos", None, "el volumen")

    def test_another_network(self):
        self.stays_with("networks", "inventario", 1, "la red")

    def test_another_image(self):
        image = ["b1" * 32, "sha256:09"]
        self.stays_with("images", "registro/inventario:1", image, "la imagen")

    def test_containerd_has_something_that_docker_does_not_list(self):
        self.packages["spaces"].append("k8s.io")
        self.save_packages()
        self.assert_docker_stays(
            "Se queda, porque tiene algo más: «k8s.io», en containerd."
        )

    def test_containerd_does_not_answer(self):
        self.packages["silent"] = ["ctr"]
        self.save_packages()
        self.assert_docker_stays(
            "Se queda: no se pudo saber si otro programa lo usa. containerd no responde."
        )

    ELSEWHERE = "Se queda: alguien puso sus datos en otra carpeta o en otro disco."

    def test_its_data_is_in_another_folder(self):
        self.held["root"] = "/datos/docker"
        self.save()
        self.assert_docker_stays(self.ELSEWHERE)

    def test_its_data_is_on_a_disk_of_its_own(self):
        self.mount("/", self.disk, names.DOCKER_FOLDERS[0])
        self.assert_docker_stays(self.ELSEWHERE)

    def test_another_program_needs_it(self):
        self.package("kubeadm", "containerd.io", asked=True)
        self.assert_docker_stays("Se queda: lo necesitan otros programas: kubeadm.")

    def test_something_that_came_while_apt_was_asked(self):
        real, asked = added.plan, []

        def plan(*given):
            if not asked:
                held = self.docker()
                held["volumes"]["nuevo"] = None
                self.write("docker.json", json.dumps(held))
            asked.append(given)
            return real(*given)

        why = "Se queda, porque tiene algo más: el volumen nuevo."
        with mock.patch.object(added, "plan", plan):
            self.assert_docker_stays(why, later=GOES)
        self.assertIn("nuevo", self.docker()["volumes"])

    def suites_own_stays(self, stuck, called):
        self.held["stuck"] = [stuck]
        self.save()
        why = f"Se queda, porque tiene algo más: {called} {stuck}."
        self.assert_docker_stays(why, later=GOES)

    def test_a_volume_of_the_suite_that_does_not_go(self):
        self.suites_own_stays("nextcloud_aio_nextcloud", "el volumen")

    def test_an_image_of_the_suite_that_does_not_go(self):
        self.suites_own_stays(f"{test_removal.OURS}nextcloud@sha256:02", "la imagen")

    def test_a_volume_of_an_application_that_the_suite_never_installs(self):
        folder = self.dir / "docker/volumes/nextcloud_aio_gitea/_data"
        folder.mkdir(parents=True)
        (folder / "repo").write_text("código")
        self.stays_with("volumes", "nextcloud_aio_gitea", None, "el volumen")

    def test_apt_that_cannot_remove_it(self):
        self.packages["stuck"] = ["containerd.io"]
        self.save_packages()
        self.assert_docker_stays("Se queda: apt no pudo quitarlo.", later=GOES)
        report = self.report()
        self.assertFalse(report["clean"])
        self.assertIn(f"{added.PACKAGES}: No se quitó\n  apt no pudo", report["file"])
        self.assertEqual(self.steps[STEP], "failed")

    def test_apt_that_does_not_answer(self):
        self.packages["silent"] = ["dpkg-query"]
        self.save_packages()
        why = "Se queda: no se pudo saber si otro programa lo usa. apt no responde."
        self.assertEqual(self.review()[0], why)
        report = self.removed()
        self.assertIn(f"- Docker: {why}", report)
        self.assertIn(f"{added.PACKAGES}: No se quitó\n  apt no responde.", report)

    def test_what_is_kept_is_not_safe(self):
        real, moved = os.rename, []

        def rename(source, target):
            moved.append(target)
            if len(moved) == 2:
                raise OSError(28, "No space left on device")
            return real(source, target)

        with mock.patch.object(os, "rename", rename):
            report = self.removed()
        self.assert_nothing_removed()
        self.assertIn(f"{added.PACKAGES}: No se quitó\n  {machine.UNSAFE}", report)
        self.assertEqual(self.last(), (set(), set()))


class PackagesStay(Added):
    def test_one_that_another_program_needs_and_nothing_else(self):
        self.package("ufw", "iptables", asked=True)
        report = self.removed()
        self.assertIn("- Docker: Quitado\n", report)
        self.assertEqual(
            self.there(), {"bash", "ufw", "iptables", "libxtables12", *WITH_PAGE}
        )
        self.assertIn(
            f"- {OTHERS}: Se quedan: iptables (lo necesita ufw); libxtables12 (lo necesita ufw); "
            "netbase (lo necesita ufw).\n",
            report,
        )
        self.assertEqual(self.last()[0], WITH_PAGE - {"netbase"})

    def test_one_that_somebody_asked_apt_for_since(self):
        self.packages["packages"]["iptables"]["asked"] = True
        self.save_packages()
        report = self.removed()
        self.assertIn("- Docker: Quitado\n", report)
        self.assertIn("iptables", self.there())
        self.assertIn("iptables (alguien lo pidió)", report)


class Card(Added):
    """The wizard added what an NVIDIA card lacked (provisionador/nvidia.py), on a server that had Docker."""

    DRIVER = "nvidia-headless-no-dkms-595-server-open"
    TOOLKIT = "nvidia-container-toolkit"

    def setUp(self):
        super().setUp()
        self.card = {
            self.DRIVER: ["nvidia-firmware-595-server-595.120.02"],
            self.TOOLKIT: ["libnvidia-container1"],
        }
        for name, needs in self.card.items():
            self.package(name, *needs, asked=True)
        # the updates of the driver and the kernel, since: of the same branch, by another name
        self.package("nvidia-firmware-595-server-595.120.02")
        self.package(
            "linux-modules-nvidia-595-server-open-6.8.0-170-generic", self.DRIVER
        )
        self.package("linux-modules-nvidia-470-6.8.0-170-generic")
        self.package("libnvidia-container1")
        self.package("dkms")
        self.write(
            "lib/aps-conecta/installed",
            f"docker=present\n{self.DRIVER}=card\n{self.TOOLKIT}=card\nlibnvidia-container1=added\n"
            "nvidia-firmware-595-server-595.112.13=added\nnvidia-source=added\nnvidia-runtime=added\n",
        )
        self.settings = self.dir / "etc/docker/daemon.json"
        self.lists = [
            self.dir / "apt" / path.relative_to("/etc/apt")
            for path in names.CARD_FILES["nvidia-source"]
        ]
        patch = mock.patch.multiple(
            names,
            DOCKER_SETTINGS=self.settings,
            CARD_FILES={"nvidia-source": self.lists},
        )
        patch.start()
        self.addCleanup(patch.stop)
        settings = {"log-driver": "local", "runtimes": {"nvidia": {}, "otro": {}}}
        self.write("etc/docker/daemon.json", json.dumps(settings))
        for file in self.lists:
            file.parent.mkdir(parents=True, exist_ok=True)
            file.touch()

    def has_the_card(self, name, asks):
        """A container of another program, with what Docker says of its runtime and its devices."""
        self.held["containers"][name] = ["registro/inventario:1", "running"]
        self.held["card"] = {name: asks}
        self.save()

    def test_all_of_it_goes_and_what_was_there_stays(self):
        self.has_the_card("inventario", "runc []")  # it does not
        report = self.remove() and self.report()["file"]
        gone = {name for name in self.there() if "nvidia" in name}
        self.assertEqual(gone, {"linux-modules-nvidia-470-6.8.0-170-generic"})
        self.assertIn("dkms", self.there())
        self.assertFalse([file for file in self.lists if file.exists()])
        self.assert_the_runtime_goes()
        self.assertIn(self.TOOLKIT, report)
        self.assertNotIn("No se quitó", report)

    def assert_it_stays_with(self, asks):
        self.has_the_card("inventario", asks)
        report = self.remove() and self.report()["file"]
        self.assertLessEqual({*self.card, "libnvidia-container1"}, self.there())
        self.assertIn(f"{self.TOOLKIT} (lo necesita inventario)", report)
        self.assertTrue(all(file.exists() for file in self.lists))
        self.assertIn("nvidia", self.settings.read_text("utf-8"))
        self.assertNotIn("No se quitó", report)

    def test_it_stays_while_another_programs_container_has_the_card(self):
        # what Docker 29.10.2 says of `docker run --gpus all`
        self.assert_it_stays_with("runc [{ -1 [] [[gpu]] map[]}]")

    def test_it_stays_while_one_asks_for_nvidias_driver(self):
        self.assert_it_stays_with("runc [{nvidia -1 [] [[gpu]] map[]}]")

    def test_it_stays_while_one_runs_with_the_cards_runtime(self):
        self.assert_it_stays_with("nvidia []")

    def assert_the_runtime_goes(self):
        self.assertEqual(
            json.loads(self.settings.read_text("utf-8")),
            {"log-driver": "local", "runtimes": {"otro": {}}},
        )
        self.assertIn("systemctl reload docker", self.calls())

    def assert_the_runtime_stays(self):
        self.has_the_card("inventario", "runc [{ -1 [] [[gpu]] map[]}]")
        before = self.settings.read_text("utf-8")
        report = self.remove() and self.report()["file"]
        self.assertEqual(self.settings.read_text("utf-8"), before)
        self.assertNotIn("systemctl reload docker", self.calls())
        self.assertIn(
            "- La tarjeta NVIDIA en la configuración de Docker: Otros programas la usan, así que se dejó: inventario.\n",
            report,
        )
        self.assertNotIn("No se quitó", report)

    def runtime_alone(self, *others):
        """The record of a server that had the toolkit, and what else the wizard added to it."""
        lines = "\n".join(("docker=present", *others, "nvidia-runtime=added", ""))
        self.write("lib/aps-conecta/installed", lines)

    def test_a_runtime_added_to_a_toolkit_that_was_there_goes(self):
        self.runtime_alone()
        self.removed()
        self.assert_the_runtime_goes()

    def test_a_runtime_added_to_a_toolkit_that_was_there_stays_for_another_program(
        self,
    ):
        self.runtime_alone()
        self.assert_the_runtime_stays()

    def test_a_runtime_added_with_the_driver_alone_goes_with_it(self):
        self.runtime_alone(f"{self.DRIVER}=card")
        self.remove()
        self.assertNotIn(self.DRIVER, self.there())
        self.assertIn(self.TOOLKIT, self.there())
        self.assert_the_runtime_goes()

    def test_a_runtime_added_with_the_driver_alone_stays_for_another_program(self):
        self.runtime_alone(f"{self.DRIVER}=card")
        self.assert_the_runtime_stays()
        self.assertIn(f"{self.DRIVER} (lo necesita inventario)", self.report()["file"])

    def test_a_runtime_stays_with_a_toolkit_that_somebody_put_after_the_purge(self):
        """The step runs again after a cut: what is there by then is somebody else's."""
        real = remove_added.run

        def run_again(work):
            real(work)
            self.packages = json.loads((self.dir / "packages.json").read_text())
            self.package(self.TOOLKIT, asked=True)
            self.write("etc/docker/daemon.json", '{"runtimes": {"nvidia": {}}}')
            real(work)

        with mock.patch.object(remove_added, "run", run_again):
            self.remove()
        self.assertIn(self.TOOLKIT, self.there())
        self.assertIn("nvidia", self.settings.read_text("utf-8"))


class Last(unittest.TestCase):
    """packages.sh last, once the page's process ended."""

    def last(
        self,
        simulated,
        listed="python3\n@HERE@/informe de Ana.txt\n",
        state="running",
        purge=0,
        cut=False,
    ):
        """What it said in the report, and whether apt purged. The command and the uninstall's memory go in any case."""
        with tempfile.TemporaryDirectory() as tmp:
            here = Path(tmp)
            (here / "bin").mkdir()
            for name, does in (
                ("systemctl", f"echo {state}"),
                ("dpkg", f"echo configured >> {tmp}/configured"),
                (
                    "apt-get",
                    f'case "$*" in *" -s "*) printf "{simulated}" ;; *) touch {tmp}/purged; exit {purge} ;; esac',
                ),
            ):
                (here / "bin" / name).write_text(f"#!/bin/bash\n{does}\n")
                (here / "bin" / name).chmod(0o755)
            report = here / "informe de Ana.txt"
            report.write_text("Listo\n", encoding="utf-8")
            half_way, launcher = here / "half-way", here / "aps-conecta"
            (here / "updates").mkdir()
            if cut:
                (here / "updates/0001").touch()
            half_way.mkdir()
            launcher.touch()
            if listed is not None:
                (half_way / "last").write_text(listed.replace("@HERE@", tmp))
            script = (HERE / "packages.sh").read_text(encoding="utf-8")
            for old, new in (
                ("HALF_WAY=/var/lib/aps-uninstall\n", f"HALF_WAY={half_way}\n"),
                (f"LAUNCHER={names.LAUNCHER}\n", f"LAUNCHER={launcher}\n"),
                ("UNFINISHED=/var/lib/dpkg/updates ", f"UNFINISHED={here}/updates "),
            ):
                self.assertEqual(script.count(old), 1, old)
                script = script.replace(old, new)
            (half_way / "packages.sh").write_text(script, encoding="utf-8")
            r = subprocess.run(
                ["bash", half_way / "packages.sh", "last"],
                check=False,
                env={"PATH": f"{tmp}/bin:{os.environ['PATH']}"},
                capture_output=True,
            )
            self.assertEqual(r.returncode, 0, r.stderr)
            stays = listed is None
            self.assertEqual((half_way.exists(), launcher.exists()), (stays, stays))
            self.assertFalse((here / "half-way.gone").exists())
            self.assertEqual((here / "configured").exists(), cut)
            return report.read_text(encoding="utf-8"), (here / "purged").exists()

    STAYED = "Listo\n\nAl cerrarse la página no se pudieron quitar: python3. Se quedan en este servidor.\n"
    GOES = r"Purg python3 [3.14]\n"

    def test_they_go(self):
        self.assertEqual(self.last(self.GOES), ("Listo\n", True))

    def test_without_packages_the_command_and_the_memory_go(self):
        listed = "@HERE@/informe de Ana.txt\n"
        self.assertEqual(self.last("", listed=listed), ("Listo\n", False))

    def test_apt_goes_on_after_a_cut_that_left_dpkg_half_way(self):
        self.assertEqual(self.last(self.GOES, cut=True), ("Listo\n", True))

    def test_a_report_on_a_disk_that_is_away_keeps_nothing_else_from_going(self):
        listed = "python3\n@HERE@/away/informe.txt\n"
        said = self.last(self.GOES, listed=listed, purge=100)
        self.assertEqual(said, ("Listo\n", True))

    def test_they_stay_when_apt_would_touch_another(self):
        for line in ("Purg nuevo [1]", "Remv nuevo [1]", "Inst nuevo (1)"):
            with self.subTest(line=line):
                said = self.last(rf"{self.GOES}{line}\n")
                self.assertEqual(said, (self.STAYED, False))

    def test_they_stay_when_apt_fails_or_the_server_is_shutting_down(self):
        self.assertEqual(self.last(self.GOES, purge=100), (self.STAYED, True))
        self.assertEqual(self.last(self.GOES, state="stopping"), (self.STAYED, False))

    def test_a_page_that_ended_before_the_uninstall_did_takes_nothing(self):
        self.assertEqual(self.last("", listed=None), ("Listo\n", False))


class Names(unittest.TestCase):
    def test_what_comes_with_docker_is_what_the_one_command_makes(self):
        install = (HERE.parent / "bootstrap/install.sh").read_text(encoding="utf-8")
        self.assertIn(f"> {names.DOCKER_SOURCE}\n", install)
        self.assertIn(f"-o {names.DOCKER_KEY} ", install)
        self.assertIn(
            f"apt_install docker {' '.join(names.DOCKER_PACKAGES)}\n", install
        )
        tools = "for c in python3 openssl qrencode; do command -v"
        self.assertIn(tools, install)
        self.assertEqual(added.PAGE, {"python3", "openssl", "qrencode"})


if __name__ == "__main__":
    unittest.main()
