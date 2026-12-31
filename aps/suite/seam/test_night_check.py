# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Seam 2: the check after the night of «Administración de la suite» (test_seam.py's throwaway Nextcloud), told by AIO's
stand-in that a night ended and read as an administrator reads it, in their notifications."""

import json
import subprocess
import unittest

import test_seam as seam

JOB = "OCA\\ApsSuite\\BackgroundJob\\CheckNight"
CALENDAR, OFFICE, CHOSEN = "agenda", "eurooffice", "propia"
OFFICE_CONTAINER = "nextcloud-aio-eurooffice"
NIGHT = 1_798_000_000  # when the first night ended, by AIO's clock
RUN = {
    "nextcloud-aio-apache": True,
    "nextcloud-aio-clamav": True,
    OFFICE_CONTAINER: True,
}
UPDATE = "No se pudo descargar la actualización"
STORE_APPS = "/tmp/aps-store-apps-updated"  # in the container: UpdateStoreApps's night
CSS = f"{seam.THEMES}/apsconecta/core/css/server.css"
INFO = "appinfo/info.xml"


def away(file):
    return f"mv {file} {file}.away", f"mv {file}.away {file}"


def as_occ(command):
    return f"su -s /bin/sh www-data -c 'php occ {command}'"


def set_to(setting, wrong, right):
    return tuple(
        as_occ(f'config:app:set {setting} --value="{value}"')
        for value in (wrong, right)
    )


class NightCheckSeam(seam.ThemedSeam):
    def setUp(self):
        """A server after its first healthy night, with a store app and two of ours, one of them chosen by the centre."""
        super().setUp()
        self.shell(
            f"chown www-data custom_apps && rm -rf custom_apps/{CALENDAR} custom_apps/{OFFICE} custom_apps/{CHOSEN}"
            f" {seam.OUR_APPS_FOLDER} /tmp/aps-*"
        )
        pins = [
            {"id": CALENDAR, "name": "Calendario", "source": "store"},
            {"id": OFFICE, "name": "Euro-Office", "source": "fork"},
            {"id": CHOSEN, "name": "Propia", "source": "own", "optional": True},
            {"id": "otra", "name": "Otra", "source": "own", "optional": True},
            {"id": "ia", "name": "IA", "source": "own", "ai": True},
        ]
        (self.app / seam.APP / seam.PIN_FILE).write_text(json.dumps(pins))
        for app in (CALENDAR, OFFICE, CHOSEN):
            self.place_code(app, "custom_apps")
            self.occ("app:enable", app)
        for app in (OFFICE, CHOSEN, "otra"):
            self.place_code(app, seam.OUR_APPS_FOLDER)
        self.brand_step()
        self.nights = 0
        self.assertEqual([], self.morning(), "a healthy night leaves no notification")

    def cron(self, **env):
        """A run of AIO's cron."""
        self.run_job(JOB, **env)

    def morning(self, update="current", containers=RUN, another=True, **env):
        """What an administrator's notifications say once cron ran after `another` night that AIO says ended."""
        self.nights += another
        answer = {
            **seam.SETTINGS,
            "containers": containers,
            "night": {"ended": NIGHT + self.nights * 86400, "update": update},
        }
        with seam.aio_stand_in(self.aio_address, self.aio_token, [], answer):
            self.cron(**env)
        return self.told()

    def told(self, user="admin", *request):
        """(subject, message) of each of the person's notifications."""
        status, notices = self.ocs(
            user, "/apps/notifications/api/v2/notifications", *request
        )
        self.assertIn(status, (200, 204))
        return [(each["subject"], each["message"]) for each in notices or []]

    def assert_one(self, says, told):
        self.assertEqual(1, len(told), told)
        self.assertIn(says, " ".join(told[0]))

    def test_each_failed_check_gives_one_notification_until_it_passes(self):
        """Each fault alone, two nights long, over a server that is well before and after it."""
        for says, (breaks, repairs) in (
            ("no respondió", away("status.php")),
            ("inicio de sesión", away(CSS)),
            ("inicio de sesión no se abre", away("core/templates/login.php")),
            (
                "«Nextcloud»",
                set_to("theming name", "Nextcloud", "APS Conecta Gestión"),
            ),
            (
                "ajustes",
                set_to("files_antivirus av_infected_action", "only_log", "delete"),
            ),
            (
                "«Calendario» está apagada",
                (as_occ(f"app:disable {CALENDAR}"), as_occ(f"app:enable {CALENDAR}")),
            ),
            ("«Calendario» está apagada", away(f"custom_apps/{CALENDAR}/{INFO}")),
            (
                "«Propia» no quedó en la versión",
                tuple(
                    f"sed -i s/{old}/{new}/ {seam.OUR_APPS_FOLDER}/{CHOSEN}/{INFO}"
                    for old, new in (("1.0.0", "1.0.1"), ("1.0.1", "1.0.0"))
                ),
            ),
        ):
            with self.subTest(breaks):
                self.shell(breaks)
                self.assert_one(says, self.morning())
                self.assert_one(says, self.morning())
                self.shell(repairs)
                self.assertEqual([], self.morning())

    def test_a_failed_step_is_told_until_it_runs_well(self):
        self.step("9999-prueba", "throw new RuntimeException('no hay red')")
        self.occ("aps_suite:steps", check=False)
        self.assert_one("ajustes", self.morning())
        self.doCleanups()  # a newer release, whose step is well
        self.occ("aps_suite:steps")
        self.assertEqual([], self.morning())

    def test_a_component_that_does_not_run_is_told_once_and_one_not_chosen_is_not(self):
        self.occ("app:disable", OFFICE)  # as AIO's start does without its container
        down = {**RUN, OFFICE_CONTAINER: False}
        self.assert_one("Euro-Office", self.morning(containers=down))
        self.assertEqual([], self.morning(containers={"nextcloud-aio-apache": True}))
        self.assert_one("«Euro-Office» está apagada", self.morning())

    def test_a_place_search_that_does_not_run_is_told_by_its_name(self):
        down = {**RUN, "nextcloud-aio-places": False}
        self.assert_one("el buscador de lugares", self.morning(containers=down))

    def test_the_containers_docker_does_not_tell_of_are_not_said_to_run(self):
        self.assert_one("No se pudo revisar", self.morning(containers=None))

    def test_a_check_that_breaks_is_told_and_the_others_go_on(self):
        pins = self.app / seam.APP / seam.PIN_FILE
        apps = pins.read_text()
        pins.write_text("{")
        said = " ".join(subject for subject, _ in self.morning("behind"))
        self.assertIn("una de las revisiones falló", said)
        self.assertIn(UPDATE, said)
        pins.write_text(apps)
        self.assertEqual([], self.morning())

    def test_an_app_an_administrator_turned_off_is_healthy_until_it_is_on_again(self):
        path = f"/cloud/apps/{CALENDAR}"
        self.assertEqual(200, self.ocs("admin", path, "--request", "DELETE")[0])
        self.assertIsNone(self.version(CALENDAR))
        self.assertEqual([], self.morning())
        self.assertEqual(200, self.ocs("admin", path, "--request", "POST")[0])
        self.occ("app:disable", CALENDAR)  # as an update that was cut leaves it
        self.assert_one("«Calendario» está apagada", self.morning())

    def test_an_app_off_since_before_the_first_check_is_healthy(self):
        self.occ("app:disable", CALENDAR)
        self.occ("config:app:delete", seam.APP, "night_checked")
        self.assertEqual([], self.morning())
        self.assertEqual([], self.morning())

    def test_an_update_the_server_did_not_download_is_told(self):
        for left in ("behind", "unread"):
            with self.subTest(left):
                self.assertEqual([UPDATE], [subject for subject, _ in self.morning(left)])  # fmt: skip
        # updates paused, or held back by the server itself
        self.assertEqual([], self.morning(None))

    def test_a_night_is_checked_once_and_after_its_store_apps(self):
        yes = {"UPDATE_NEXTCLOUD_APPS": "yes"}
        self.assertEqual([], self.morning("behind", **yes), "they have not begun")
        holder = self.shell(
            f"touch {STORE_APPS} && chown www-data {STORE_APPS}; exec 9< {STORE_APPS}; flock 9;"
            " sleep 300 > /dev/null 2>&1 & echo $!"
        ).strip()
        self.assertEqual([], self.morning("behind", another=False, **yes), "they run")
        self.shell(f"kill {holder}")
        self.assert_one(UPDATE, self.morning("behind", another=False, **yes))
        self.assertEqual([], self.told("admin", "--request", "DELETE"))
        self.assertEqual([], self.morning("behind", another=False, **yes))

    def test_a_night_whose_checks_were_cut_is_checked_by_the_next_run(self):
        """A stylesheet that does not fit in the run's memory: an error PHP does not let the job catch."""
        breaks, repairs = away(CSS)
        self.shell(f"{breaks} && truncate -s 200M {CSS}")
        with self.assertRaises(subprocess.CalledProcessError):
            self.morning("behind", PHP_MEMORY_LIMIT="128M")
        self.shell(repairs)
        self.assertEqual([], self.told(), "cut before any notification")
        self.assert_one(UPDATE, self.morning("behind", another=False))

    def test_a_server_without_an_answer_from_aio_for_a_day_says_so(self):
        breaks, repairs = away(CSS)
        self.shell(breaks)
        self.cron()
        self.assertEqual([], self.told(), "AIO may be starting")
        self.shell("touch -d '23 hours ago' /tmp/aps-aio-answered")
        self.cron()
        self.assertEqual([], self.told(), "not a day yet")
        self.shell("touch -d '25 hours ago' /tmp/aps-aio-answered")
        self.cron()
        said = [subject for subject, _ in self.told()]
        self.assertEqual(2, len(said), "the other checks go on")
        self.assertIn("AIO no responde", " ".join(said))
        self.assertIn("inicio de sesión", " ".join(said))
        self.shell(repairs)
        self.assertEqual([], self.morning())

    def test_only_administrators_are_told(self):
        staff = self.staff()
        self.assert_one(UPDATE, self.morning("behind"))
        self.assertEqual([], self.told(staff))


if __name__ == "__main__":
    unittest.main()
