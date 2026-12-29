# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The ports that the installer chooses (ports.py), over real programs of this machine and a real container that hold
the usual ones. Each test's usual ports are its own, for the real ones may be anybody's here."""

import re
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ports

TCP, UDP = socket.SOCK_STREAM, socket.SOCK_DGRAM
IPV4, IPV6 = (socket.AF_INET, "0.0.0.0"), (socket.AF_INET6, "::")
DOCKERFILE = HERE.parents[1] / "Containers/mastercontainer/Dockerfile"


class Choice(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.object(ports, "FILE", folder / "aps/ports"))

    def program(self, kind, where=IPV4, port=0):
        """A program that has that port, or one that nothing has, for that kind of traffic alone; it returns the port."""
        family, address = where
        held = self.enterContext(socket.socket(family, kind))
        if family == socket.AF_INET6:
            held.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        held.bind((address, port))
        return held.getsockname()[1]

    def program_before_a_free_port(self):
        """A program on a port whose next port is nobody's; it returns the program's port."""
        for _ in range(20):
            port = self.program(TCP)
            if ports.free(port + 1):
                return port
        self.fail("in 20 tries, no port was found whose next port is nobody's")

    def unused(self):
        with socket.socket(socket.AF_INET, TCP) as held:
            held.bind(("0.0.0.0", 0))
            return held.getsockname()[1]

    def choose(self, **usual):
        """What the installer stores with those usual ports."""
        with mock.patch.dict(ports.USUAL, usual):
            ports.choose()
        return ports.stored()

    def test_a_usual_port_that_nothing_has_is_taken(self):
        calls = self.unused()
        self.assertEqual(self.choose(calls=calls)["calls"], calls)

    def test_a_port_taken_for_one_kind_of_traffic_alone_is_taken_for_the_calls(self):
        for kind in (TCP, UDP):
            for where in (IPV4, IPV6, (socket.AF_INET, "127.0.0.1")):
                with self.subTest(kind=kind, where=where):
                    ports.FILE.unlink(missing_ok=True)
                    calls = self.program(kind, where)
                    chosen = self.choose(calls=calls)["calls"]
                    self.assertGreater(chosen, calls)
                    # each kind of traffic can have it, on both kinds of address
                    for free, there in ((TCP, IPV4), (UDP, IPV4), (TCP, IPV6)):
                        self.program(free, there, chosen)

    def container(self, protocol, port="", start=True):
        """A container that publishes a port of the server for that protocol alone; it returns the port. With `start`
        false it asks for `port`, and is there without running, as one that was stopped."""
        image = re.search(r"(?m)^FROM (caddy:\S+) AS caddy$", DOCKERFILE.read_text())[1]
        run = ("docker", *(("run", "--detach") if start else ("create",)), "--rm")
        run += ("--memory", "64m", "--cpu-shares", "64")
        run += ("--publish", f"0.0.0.0:{port}:9/{protocol}")
        said = subprocess.run(
            [*run, image, "sleep", "120"], capture_output=True, check=True, text=True
        )
        container = said.stdout.strip()
        remove = ["docker", "rm", "--force", container]
        self.addCleanup(subprocess.run, remove, stdout=subprocess.DEVNULL, check=True)
        if not start:
            return port
        shown = subprocess.run(
            ["docker", "port", container], capture_output=True, check=True, text=True
        )
        return int(shown.stdout.split(":")[-1])

    def test_a_port_that_a_container_publishes_is_taken(self):
        calls = self.container("udp")
        self.assertGreater(self.choose(calls=calls)["calls"], calls)

    def test_a_port_that_a_stopped_container_asks_for_is_taken(self):
        """Nothing holds it meanwhile, so the kernel calls it free; without it the container would not start again."""
        port = self.program_before_a_free_port() + 1
        self.assertTrue(ports.free(port))
        self.container("udp", port, start=False)
        self.assertGreater(self.choose(calls=port)["calls"], port)

    def test_docker_that_does_not_answer_stops_the_choice(self):
        """Nobody would know which ports its containers ask for."""
        gone = {"DOCKER_HOST": "unix:///nobody"}
        with mock.patch.dict(ports.os.environ, gone):
            self.assertRaises(subprocess.CalledProcessError, self.choose)
        self.assertEqual(ports.stored(), {})

    def test_the_pages_step_aside_for_a_program_and_a_container_and_never_meet(self):
        page = self.program(TCP)
        aio = self.container("tcp")
        chosen = self.choose(page=page, aio=aio, calls=self.unused())
        self.assertEqual(len({page, aio, *chosen.values()}), 5, chosen)
        self.assertEqual(
            (ports.of("page"), ports.of("aio")), (chosen["page"], chosen["aio"])
        )

    def test_a_port_that_steps_aside_leaves_the_others_theirs(self):
        aio = self.program_before_a_free_port()
        chosen = self.choose(aio=aio, page=aio + 1, calls=self.unused())
        self.assertEqual(chosen["page"], aio + 1)
        self.assertGreater(chosen["aio"], aio + 1)

    def test_a_server_that_chose_no_ports_keeps_the_pages_where_they_are(self):
        self.assertEqual((ports.of("page"), ports.of("aio")), (8081, 8080))

    def test_the_command_run_again_keeps_the_stored_port(self):
        calls = self.program(UDP)
        chosen = self.choose(calls=calls)
        self.assertEqual(self.choose(calls=self.unused()), chosen)

    def test_a_page_that_was_just_closed_leaves_its_port_free(self):
        with socket.create_server(("0.0.0.0", 0)) as page:
            port = page.getsockname()[1]
            with socket.create_connection(("127.0.0.1", port)) as browser:
                page.accept()[
                    0
                ].close()  # the server's end waits in the kernel from here on
                self.assertEqual(browser.recv(1), b"")
        self.assertEqual(self.choose(page=port)["page"], port)

    def test_a_new_port_is_never_one_that_is_stored_for_another_name(self):
        page = self.program_before_a_free_port()
        ports.FILE.parent.mkdir()
        ports.FILE.write_text(f"page={page}\naio={page + 1}\n", encoding="utf-8")
        chosen = self.choose(calls=self.unused())
        self.assertEqual(chosen["aio"], page + 1)
        self.assertGreater(chosen["page"], page + 1)

    def test_a_stored_port_that_another_program_took_since_gives_way(self):
        calls = self.choose(calls=self.unused())["calls"]
        self.program(TCP, port=calls)
        self.assertGreater(self.choose(calls=calls)["calls"], calls)


if __name__ == "__main__":
    unittest.main()
