# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Seam 2 (test_seam.py): after a restored copy only administrators enter, until one of them reviews the accounts."""

import json
import re
import secrets
import sys
from pathlib import Path

import test_seam as seam
from playwright.sync_api import expect
from test_seam import docker

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "provisionador"))
from teams import SERVICE_USERS

FOLDER = "data/aps-accounts-review"  # as the restore leaves it (aps/images/borgbackup/Dockerfile)
WAITING = "un administrador tiene que revisar las cuentas"
LAST_USED = "1700000000"  # 14 November 2023
OPENED = "abrió la suite para todos"
ROOT = "http://localhost"


class AccountsReviewSeam(seam.PlacePage):
    def setUp(self):
        super().setUp()
        self.shell(f"rm -rf {FOLDER}")
        self.occ("aps_suite:steps")

    def shell(self, script):
        return docker("exec", self.name, "sh", "-euc", script)

    def restored(self, owner="www-data"):
        """What AIO's restore of a copy leaves in the data folder."""
        self.shell(
            f"mkdir {FOLDER} && touch {FOLDER}/pending && chown -R {owner} {FOLDER}"
        )

    def anyone(self, path, *options):
        """The status and body for who signs in with nothing."""
        out = docker(
            "exec", self.name, "curl", "--silent", "--write-out", "\n%{http_code}",
            *options, f"{ROOT}{path}",
        )  # fmt: skip
        body, status = out.rsplit("\n", 1)
        return int(status), body

    def app_password(self, user):
        """An app password of the person's, as a phone holds one."""
        said = self.occ(
            "user:auth-tokens:add", "--password-from-env", user,
            env={"NC_PASS": self.passwords[user]},
        )  # fmt: skip
        return said.split()[-1]

    def bearer(self, token, path):
        return self.anyone(path, "--header", f"Authorization: Bearer {token}")[0]

    def ways_in(self, user):
        """The status of each way in with the person's password, by its address."""
        dav = ("--request", "PROPFIND", "--header", "Depth: 0")
        ways = {
            "/index.php/apps/files/": (),
            "/ocs/v2.php/cloud/user": ("--header", "OCS-APIRequest: true"),
            "/ocs/v1.php/cloud/user": ("--header", "OCS-APIRequest: true"),
            f"/remote.php/dav/files/{user}/": dav,
            "/remote.php/webdav/": dav,
            f"/remote.php/dav/calendars/{user}/": dav,
            f"/remote.php/caldav/calendars/{user}/": dav,
            f"/remote.php/carddav/addressbooks/{user}/": dav,
        }
        return {
            path: self.curl(user, ROOT + path, *how)[0] for path, how in ways.items()
        }

    def assert_in(self, user):
        for path, status in self.ways_in(user).items():
            self.assertIn(status, (200, 207), path)

    def assert_out(self, user):
        for path, status in self.ways_in(user).items():
            self.assertEqual(503, status, path)

    def test_only_an_administrator_enters_until_the_review_whatever_the_way_in(self):
        staff, link = self.staff(), "/apps/files_sharing/api/v1/shares"
        _, share = self.ocs(
            staff, link, "--data", "path=/Nextcloud intro.mp4", "--data", "shareType=3"
        )
        self.occ("app:enable", "files_sharing")
        public = (
            f"/index.php/s/{share['token']}",
            f"/public.php/dav/files/{share['token']}/",
        )
        tokens = {user: self.app_password(user) for user in (staff, "admin")}
        me = "/ocs/v2.php/cloud/user?format=json"
        self.assert_in(staff)
        for path in public:
            self.assertEqual(200, self.anyone(path, "--output", "/dev/null")[0], path)
        self.assertEqual(200, self.bearer(tokens[staff], me))

        self.restored()
        self.assert_out(staff)
        self.assert_in("admin")
        self.assertEqual(503, self.bearer(tokens[staff], me))
        self.assertEqual(200, self.bearer(tokens["admin"], me))
        for path in (
            *public,
            "/index.php/",
            "/index.php/apps/totem/pantalla",  # any page of an app, there or not
            "/index.php/apps/files/?a=/login",
            "/index.php/login/../apps/files/",
            "/index.php/login/flow",
            "/index.php/lostpassword/email",
            "/remote.php/dav/",
            "/remote.php/login",
            "/ocs/v2.php/cloud/capabilities",
            "/cron.php",
        ):
            with self.subTest(path):
                status, page = self.anyone(
                    path, "--path-as-is", "--header", "Accept: text/html"
                )
                self.assertEqual(503, status)
                self.assertIn(WAITING, page)
        # A sign-in Nextcloud itself refuses opens nothing either.
        self.occ("user:disable", staff)
        self.passwords["nobody"] = secrets.token_hex(8)
        for who in (staff, "nobody"):
            for path in public:
                self.assertEqual(503, self.curl(who, ROOT + path)[0], path)
        # What a client reads to keep its account and try later; and what the server's own watch asks.
        head = self.anyone("/remote.php/dav/", "--include")[1]
        self.assertIn("X-Nextcloud-Maintenance-Mode: 1", head)
        self.assertIn('"maintenance":false', self.anyone("/status.php")[1])
        # The check that keeps Euro-Office on reaches Nextcloud: with no such app here, its own 404.
        self.assertEqual(404, self.anyone("/index.php/apps/eurooffice/empty")[0])

    def test_an_open_session_waits_and_the_review_opens_the_suite_to_who_stays(self):
        left, stays = f"Ana Rojas {secrets.token_hex(3)}", self.staff()
        gone = self.staff("--display-name", left)
        for user in (gone, stays):
            self.assert_in(user)
            self.occ("user:setting", user, "login", "lastLogin", LAST_USED)
        self.occ("app:disable", "firstrunwizard")
        page = self.login_page()
        page.set_default_timeout(60000)
        self.sign_in(page, gone)
        self.occ("user:setting", gone, "login", "lastLogin", LAST_USED)
        self.record_audit()
        self.restored()

        page.reload()
        page.get_by_text(WAITING).wait_for()
        self.shot(page, "espera-con-sesion")
        page.get_by_role("link", name="Entrar con otra cuenta").click()
        page.wait_for_selector("#password")
        page.goto(f"http://{self.address}/")
        page.get_by_text(WAITING).wait_for()
        self.shot(page, "espera")
        # A staff member who signs in on the login page sees the wait, and does not count as a use of the account.
        page.get_by_role("link", name="Entrar como administrador").click()
        page.fill("#user", stays)
        page.fill("#password", self.passwords[stays])
        page.click("[data-login-form-submit]")
        page.get_by_text(WAITING).wait_for()
        page.get_by_role("link", name="Entrar con otra cuenta").click()
        page.wait_for_selector("#password")
        page.goto(f"http://{self.address}/")
        page.get_by_role("link", name="Entrar como administrador").click()

        with self.stand_in():
            self.sign_in(page, "admin")
            page.wait_for_url("**/settings/admin/aps_suite")
            accounts = page.get_by_role("list", name="Cuentas por revisar")
            row = accounts.get_by_role("listitem").filter(has_text=left)
            expect(row).to_contain_text("Último uso: 14 de noviembre de 2023")
            expect(accounts.get_by_role("listitem").filter(has_text=stays)).to_contain_text(
                "Último uso: 14 de noviembre de 2023"
            )  # fmt: skip
            self.shot(page, "revision")
            row.get_by_text(left).click()
            page.route("**/api/v1/accounts-review*", lambda route: route.abort())
            page.get_by_role("button", name="Desactivar 1 cuenta").click()
            page.get_by_text("No se pudo terminar la revisión.").wait_for()
            self.assert_out(stays)
            page.unroute("**/api/v1/accounts-review*")
            page.get_by_role("button", name="Desactivar 1 cuenta").click()
            page.get_by_text("La suite está abierta para todos.").wait_for()
            page.get_by_role("listitem").filter(has_text=OPENED).wait_for()
            self.shot(page, "abierta")
            self.assertEqual(0, accounts.count())
            [(who, what)] = self.history()
            page.reload()
            page.get_by_text("Historial").first.wait_for()
            self.assertEqual(0, page.get_by_text("Revisión de cuentas").count())
        self.assertEqual("admin", who)
        self.assertIn(f"Desactivó: {left}.", what)
        self.assertEqual([("admin", what)], self.audited(OPENED))
        self.assert_in(stays)
        for path, status in self.ways_in(gone).items():
            self.assertIn(status, (401, 503), path)

    def shot(self, page, name):
        """A picture of the screen in the folder SHOTS names, on a computer's and a phone's width, which it fits."""
        for width, height in ((390, 844), (1280, 900)):
            page.set_viewport_size({"width": width, "height": height})
            self.assertLessEqual(
                page.evaluate("document.documentElement.scrollWidth"), width
            )
            if seam.os.environ.get("SHOTS"):
                page.screenshot(path=f"{seam.os.environ['SHOTS']}/{name}-{width}.png")

    def review(self, user, *request):
        return self.place(user, "accounts-review", *request)

    def confirm(self, user, *uids):
        return self.review(
            user, "--header", "Content-Type: application/json",
            "--data", json.dumps({"disable": uids}),
        )[0]  # fmt: skip

    def test_the_review_lists_who_can_enter_and_takes_nobody_else(self):
        staff, off, new = self.staff(), self.staff(), self.staff()
        admin = self.staff("--group", "admin")
        self.occ("user:disable", off)
        for user in SERVICE_USERS:
            self.occ("user:add", "--password-from-env", user, env={"OC_PASS": secrets.token_hex(16)})  # fmt: skip
        self.assertEqual(404, self.review("admin")[0])
        self.assertEqual(404, self.confirm("admin"))
        self.assertEqual(403, self.review(staff)[0])
        self.assertEqual(403, self.confirm(staff))
        self.restored()
        path = f"{seam.OCS}/apps/{seam.APP}/api/v1/accounts-review"
        ocs = ("--header", "OCS-APIRequest: true")
        self.assertEqual(503, self.curl(staff, path, "--data", "", *ocs)[0])
        listed = {a["uid"]: a for a in self.review("admin")[1]}
        self.assertEqual({staff, new, admin}, set(listed))
        self.assertEqual([False, True], [listed[u]["admin"] for u in (staff, admin)])
        self.assertIsNone(listed[new]["used"])
        for unknown in ("admin", off, SERVICE_USERS[0], "nadie", ["x"]):
            self.assertEqual(400, self.confirm("admin", staff, unknown))
        self.assertIn(staff, {a["uid"] for a in self.review("admin")[1]})
        self.assert_out(staff)
        self.assertEqual(200, self.confirm("admin"))
        self.assertIn("No desactivó ninguna cuenta.", self.history()[0][1])
        self.assertEqual(404, self.confirm("admin"))
        self.assertEqual(1, len(self.history()))
        self.assert_in(staff)

    def test_the_console_opens_the_suite_and_says_so_in_the_history(self):
        staff = self.staff()
        self.occ("aps_suite:open")
        self.assertEqual([], self.history())
        self.restored()
        self.assert_out(staff)
        self.occ("aps_suite:open")
        self.assert_in(staff)
        [(who, what)] = self.history()
        self.assertEqual("El servidor", who)
        self.assertRegex(what, re.escape("desde la consola del servidor"))

    def test_an_administrator_enters_though_the_folder_of_the_mark_is_not_the_suites(
        self,
    ):
        staff = self.staff()
        self.restored(owner="root")
        self.assert_out(staff)
        self.assert_in("admin")
        self.assertEqual(500, self.confirm("admin"))
        self.assert_out(staff)
        self.assertEqual([], self.history())
