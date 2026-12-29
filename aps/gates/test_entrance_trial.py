#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the installer's trial of the Entrance decides (aps/bootstrap/entrance_trial.py), from what a stand-in for the server
tells it: no kernel's rule is written here and no Entrance runs. The small machines of aps/acceptance/entrance try it with
both."""

import contextlib
import io
import ipaddress
import os
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

APS = Path(__file__).resolve().parents[1]
FOLDERS = [
    str(APS / folder) for folder in ("bootstrap", "images/entrance", "provisionador")
]
sys.path[:0] = FOLDERS
import entrance_trial as trial

SERVER, VISITOR = "192.168.77.10", "192.168.77.3"
NGINX = (b"its certificate", b"HTTP/1.1 200 OK\r\n")
CHANGED = (b"its certificate", b"HTTP/1.1 502 Bad Gateway\r\n")
EMPTY = (None, b"")  # a connection of the Entrance's, whose other side never answers


class Server:
    """Its cards and routes, who holds 443 and 80, and how its kernel and its firewall take the Entrance."""

    def __init__(self, card="ens3", link_type="ether", address=f"{SERVER}/24"):
        self.address, length = address.split("/")
        self.card = {"ifname": card, "link_type": link_type}
        self.told = {
            "link": [{"ifname": "lo", "link_type": "loopback"}, self.card],
            "address": [
                {},
                {
                    "ifname": card,
                    "addr_info": [{"local": self.address, "prefixlen": int(length)}],
                },
            ],
            "route": [
                {"dst": "default", "gateway": "192.168.77.1", "dev": card},
                {
                    "dst": str(ipaddress.ip_network(address, strict=False)),
                    "dev": card,
                },
            ],
            "neigh": [{"dst": "192.168.77.2", "dev": card}],
        }
        # what the server itself and a visitor get by port: before the Entrance, and then at each look
        self.answers = {"itself": [{}], "visitor": [{}]}
        self.refuses = None  # the command that the kernel refuses
        self.reached, self.ends, self.arrives = True, False, True
        self.brought = [VISITOR]
        self.done, self.events = [], []

    def listed(self, *command):
        return next(self.told[word] for word in command if word in self.told)

    def run(self, *command, text=None):
        self.done.append(" ".join(command))
        refused = command[0] == self.refuses and command[-1] == "-"
        return subprocess.CompletedProcess(command, int(refused), "", "no")

    def reaches(self):
        return self.reached

    def addresses(self, which="from"):
        come = which == "from" or self.arrives
        return {4: self.brought if come else [], 6: []}

    def ask(self, address, connect):
        asked = self.answers["itself" if connect is self.itself else "visitor"]
        return asked.pop(0) if len(asked) > 1 else asked[0]

    itself = staticmethod(socket.create_connection)

    def popen(self, *_, **__):
        self.events.append("the Entrance starts")
        return mock.Mock(
            poll=lambda: 1 if self.ends else None,
            terminate=lambda: self.events.append("the Entrance ends"),
        )

    def clear(self):
        self.events.append("cleared")


def hosted(address, gateway="203.0.113.9", neighbours=()):
    server = Server(address=address)
    server.told["route"][0]["gateway"] = gateway
    server.told["neigh"] = [{"dst": one, "dev": "ens3"} for one in neighbours]
    return server


class Trial(unittest.TestCase):
    def of(self, server, wait=5):
        """How the trial ends on that server and what it prints; whatever happens, the last thing it does is to clear."""
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        out = io.StringIO()
        code = 0
        on = mock.patch.object
        with (
            on(trial.entrance, "listed", server.listed),
            on(trial.entrance, "run", server.run),
            on(trial.entrance, "ok", return_value=False),
            on(trial.entrance, "clear", server.clear),
            on(trial.entrance, "clear_firewall"),
            on(trial.entrance, "addresses", server.addresses),
            on(trial.others, "answers", server.ask),
            on(trial, "inside_address", lambda: server.address),
            on(trial.entrance, "counted", lambda: (2, int(server.arrives))),
            on(trial, "reached", lambda *_: server.reaches()),
            on(trial, "SOCKET", folder / "suite.sock"),
            on(trial, "WAIT", wait),
            on(trial, "REACH", wait),
            on(trial.subprocess, "Popen", server.popen),
            on(trial.signal, "signal"),
            on(sys, "argv", ["entrance_trial.py"]),
            on(sys, "stderr", io.StringIO()),
            contextlib.redirect_stdout(out),
        ):
            try:
                trial.main()
            except SystemExit as end:
                code = end.code
        self.assertEqual((server.events.pop(0), server.events[-1]), ("cleared",) * 2)
        if "the Entrance starts" in server.events:
            self.assertEqual(server.events[-2], "the Entrance ends")
        return code, out.getvalue().strip()

    def test_it_works_and_names_the_ports_of_the_other_program_alone(self):
        for held, told in (({}, ""), ({443: NGINX}, "443"), ({80: NGINX}, "80")):
            with self.subTest(held=held):
                server = Server()
                server.answers = {"itself": [held], "visitor": [held]}
                self.assertEqual(self.of(server), (0, told))
        server = Server()
        both = {443: NGINX, 80: NGINX}
        server.answers = {"itself": [both], "visitor": [both]}
        self.assertEqual(self.of(server), (0, "80 443"))

    def test_a_firewall_that_hides_the_other_program_from_the_visitor_is_no_reason(
        self,
    ):
        """Closed before the Entrance and an empty connection beside it are the same to who asks."""
        server = Server()
        hidden = [{}, {443: EMPTY, 80: (None, None)}]
        server.answers = {"itself": [{443: NGINX, 80: NGINX}], "visitor": hidden}
        self.assertEqual(self.of(server), (0, "80 443"))

    def test_another_answer_of_the_other_program_is_a_refusal_that_names_its_port(self):
        was = {443: NGINX, 80: NGINX}
        for whose in ("itself", "visitor"):
            for now, port in (
                ({443: CHANGED, 80: NGINX}, "443"),
                ({443: NGINX}, "80"),
                ({}, "80 y el 443"),
            ):
                for begins in (1, 2):  # beside the Entrance, and once it is gone
                    with self.subTest(whose=whose, now=now, begins=begins):
                        server = Server()
                        server.answers = {"itself": [was], "visitor": [was]}
                        server.answers[whose] = [*[was] * begins, now]
                        why = "durante la prueba, el programa que usa el puerto "
                        why += f"{port} dejó de responder igual que antes"
                        self.assertEqual(self.of(server), (1, why))

    def test_a_program_that_the_firewall_hid_and_the_visitor_reads_is_a_refusal(self):
        server = Server()
        server.answers = {
            "itself": [{443: NGINX}],
            "visitor": [{}, {443: NGINX}],
        }
        code, told = self.of(server)
        self.assertEqual(code, 1)
        self.assertIn("443", told)

    def test_two_questions_that_fail_by_themselves_are_no_reason_and_three_are(self):
        was = {443: NGINX}
        for failed, code in ((2, 0), (3, 1)):
            with self.subTest(failed=failed):
                server = Server()
                asked = [was, *[{}] * failed, was]
                server.answers = {"itself": [was], "visitor": asked}
                self.assertEqual(self.of(server)[0], code)

    def test_a_visitor_whom_the_firewall_drops_is_the_refusal_of_the_firewall(self):
        server = Server()
        server.reached = server.arrives = False
        code, told = self.of(server)
        self.assertEqual((code, told), (1, trial.FIREWALL))
        self.assertIn("firewall", told)

    def test_on_a_hosted_server_with_both_ports_free_a_visitor_finds_the_firewall_too(
        self,
    ):
        server = hosted("203.0.113.10/30")
        server.reached = server.arrives = False
        server.brought = ["203.0.113.1"]
        self.assertEqual(self.of(server), (1, trial.FIREWALL))
        self.assertIn("tc -batch -", server.done)

    def test_one_who_arrives_and_gets_no_answer_is_not_blamed_on_the_firewall(self):
        server = Server()
        server.reached = False
        code, told = self.of(server, wait=0)
        self.assertEqual((code, told), (1, trial.UNREACHED))
        self.assertNotIn("firewall", told)

    def test_on_a_busy_server_other_visitors_find_the_firewall_before_ours_does(self):
        """The Entrance lets go as soon as nobody of those it brought arrived, and ours is not brought any more. While
        there is time, it may take the ports back: whom it brought may have been banned."""
        for arrives, looks, end in (
            (False, 1, (1, trial.FIREWALL)),
            (True, 1, (1, trial.UNREACHED)),
            (False, 2, (0, "")),
        ):
            with self.subTest(arrives=arrives, looks=looks):
                server = Server()
                server.brought, server.arrives = ["192.168.77.2"], arrives
                tries = iter([False] * looks)
                server.reaches = lambda tries=tries, then=looks > 1: next(tries, then)
                self.assertEqual(self.of(server, wait=looks - 1), end)

    def test_a_kernel_that_refuses_the_rules_or_the_way_in_is_a_refusal(self):
        for refuses in ("nft", "tc"):
            with self.subTest(refuses=refuses):
                server = Server()
                server.refuses = refuses
                self.assertEqual(self.of(server), (1, trial.NO_KERNEL))
                self.assertEqual(server.events, ["cleared"])
        server = Server()
        server.reached, server.ends = False, True  # the Entrance says so itself
        self.assertEqual(self.of(server), (1, trial.NO_KERNEL))

    def test_a_card_that_takes_no_visitor_back_is_a_refusal_beside_another_program_alone(
        self,
    ):
        server = Server("wg0", "none")
        self.assertEqual(self.of(server), (0, ""))
        self.assertFalse([c for c in server.done if c.startswith("tc")], server.done)
        server = Server("wg0", "none")
        server.answers["itself"] = [{443: NGINX}]
        code, told = self.of(server)
        self.assertEqual((code, told), (1, trial.NO_CARD.format(443)))
        self.assertNotIn("firewall", told)
        self.assertEqual(server.events, ["cleared"])

    def test_a_server_that_tells_nothing_of_its_network_is_no_success(self):
        server = Server()
        server.address = "198.51.100.1"  # an address of none of its cards
        with self.assertRaises(ValueError):
            self.of(server)
        self.assertEqual(server.events, ["cleared", "cleared"])


class Visitor(unittest.TestCase):
    def of(self, server):
        with mock.patch.object(trial.entrance, "listed", server.listed):
            return trial.visitor(server.address)

    def test_it_has_an_address_of_the_servers_network_that_nobody_is_seen_to_have(self):
        """192.168.77.1 is the gateway's and 192.168.77.2 a neighbour's."""
        self.assertEqual(self.of(Server()), ("ens3", VISITOR))

    def test_a_hosted_server_whose_address_is_a_network_of_its_own_has_neighbours_too(
        self,
    ):
        for length in (31, 32):
            with self.subTest(length=length):
                server = Server(address=f"203.0.113.9/{length}")
                self.assertEqual(self.of(server), ("ens3", "203.0.113.1"))

    def test_a_network_with_no_free_address_has_neighbours_beyond_it_too(self):
        for address, gateway, neighbours, source in (
            ("203.0.113.10/30", "203.0.113.9", (), "203.0.113.1"),
            (
                "203.0.113.10/29",
                "203.0.113.9",
                [f"203.0.113.{n}" for n in range(11, 15)],
                "203.0.113.1",
            ),
            # .3 is that network's broadcast address, from which the kernel takes nobody
            ("203.0.113.2/30", "203.0.113.1", (), "203.0.113.4"),
        ):
            with self.subTest(address=address):
                server = hosted(address, gateway, neighbours)
                self.assertEqual(self.of(server), ("ens3", source))

    def test_nor_is_it_one_who_comes_by_another_card(self):
        server = Server()
        server.told["link"].append({"ifname": "ens4", "link_type": "ether"})
        server.told["route"].append({"dst": "192.168.77.0/28", "dev": "ens4"})
        self.assertEqual(self.of(server), ("ens3", "192.168.77.16"))

    def test_there_is_none_by_a_vpn(self):
        self.assertIsNone(self.of(Server("wg0", "none")))


class Clear(unittest.TestCase):
    def test_a_chain_goes_by_the_command_that_refuses_one_with_a_rule_of_anothers(self):
        """`nft delete chain` takes the chain's rules with it."""
        done = []

        def ok(*command, **_):
            done.append(" ".join(command))
            return False

        def run(*command, **_):
            ok(*command)
            told = "policy accept" if command[0] == "nft" else ""
            return subprocess.CompletedProcess(command, 0, told, "")

        with (
            mock.patch.object(trial.entrance, "ok", ok),
            mock.patch.object(trial.entrance, "run", run),
        ):
            trial.clear()
        self.assertFalse([c for c in done if c.startswith("nft delete chain")], done)
        for command in ("iptables -w -X INPUT", "ip6tables -w -X INPUT"):
            self.assertIn(command, done)


class StandIn(unittest.TestCase):
    def test_the_visitor_reaches_it_as_themselves_and_80_sends_them_there(self):
        """Over a real socket, with the header that HAProxy writes before what the visitor sent (PROXY protocol, 2)."""
        path = f"{self.enterContext(tempfile.TemporaryDirectory())}/suite.sock"
        listener = self.enterContext(socket.socket(socket.AF_UNIX))
        listener.bind(path)
        listener.listen()
        threading.Thread(target=trial.stand_in, args=(listener,), daemon=True).start()
        ends = b"\r\n\r\n\0\r\nQUIT\n"
        header = ends + struct.pack("!BBH", 0x21, 0x11, 12)
        header += socket.inet_aton(VISITOR) + socket.inet_aton(SERVER)
        header += struct.pack("!HH", 40000, 443)
        web = {"answer": b"HTTP/1.1 301 Moved Permanently\r\n"}

        def ask(place, timeout):
            if place[1] == 80:
                here, there = socket.socketpair()
                self.addCleanup(there.close)
                there.sendall(web["answer"])
                return here
            s = socket.socket(socket.AF_UNIX)
            s.settimeout(timeout)
            s.connect(path)
            s.sendall(header)
            return s

        self.assertTrue(trial.reached(ask, SERVER, VISITOR))
        self.assertFalse(trial.reached(ask, SERVER, SERVER), "another's address")
        web["answer"] = b"HTTP/1.1 200 OK\r\n"
        self.assertFalse(trial.reached(ask, SERVER, VISITOR), "80 leads elsewhere")

    def test_it_is_asked_for_by_its_own_name(self):
        for asked in (trial.HELLO, trial.QUESTION):
            self.assertIn(trial.NAME.encode(), asked)
            self.assertNotIn(b"entrance.invalid", asked)


class Stops(unittest.TestCase):
    def test_a_second_signal_does_not_cut_what_clears_the_server(self):
        """Ctrl-C reaches the trial, and then the installer's undo stops its container."""
        script = f"""import signal, sys, time
sys.path[:0] = {FOLDERS}
import entrance_trial as trial
def waits():
    print("on trial", flush=True)
    time.sleep(60)
def clears():
    print("clearing", flush=True)
    time.sleep(1)
    print("cleared", flush=True)
trial.trial, trial.clear, sys.stderr = waits, clears, sys.stdout
trial.main()"""
        with subprocess.Popen(
            [sys.executable, "-B", "-c", script], stdout=subprocess.PIPE, text=True
        ) as running:
            before = [running.stdout.readline() for _ in range(3)]
            self.assertEqual(before[-1], "on trial\n")
            os.kill(running.pid, signal.SIGINT)
            self.assertEqual(running.stdout.readline(), "clearing\n")
            os.kill(running.pid, signal.SIGTERM)
            self.assertEqual(running.stdout.read(), "cleared\n")
        self.assertEqual(running.returncode, 1)


if __name__ == "__main__":
    unittest.main()
