# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the Entrance decides from what the server tells it, with no kernel and no HAProxy: whom it brings and through
which card, when it lets 443 and 80 go, and what it leaves behind. The clean machine tries it with both."""

import ipaddress
import json
import math
import os
import re
import signal
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import entrance


def link(name, kind=None, link_type="ether", master=None):
    told = {"ifname": name, "link_type": link_type, "flags": ["UP", "LOWER_UP"]}
    if kind:
        told["linkinfo"] = {"info_kind": kind}
    return told | ({"master": master} if master else {})


LINKS = [
    link("lo", link_type="loopback"),
    link("ens3"),
    link("ens4"),
    link("wg0", "wireguard", "none"),
    link("docker0", "bridge"),
    link("veth1", "veth", master="docker0"),
    link("aps-suite", "bridge"),
    link("br0", "bridge"),
    link("ens5", master="br0"),
]


def ways(*routes, ipv6=()):
    told = {
        "ip": [{"dst": dst, "dev": dev} for dst, dev in routes],
        "ipv6": [{"dst": dst, "dev": dev} for dst, dev in ipv6],
    }
    return entrance.ways(LINKS, told, entrance.bridges(LINKS))


class Visitors(unittest.TestCase):
    def test_the_bridges_inside_the_server_are_dockers_and_neither_the_suites_nor_one_with_a_card(
        self,
    ):
        self.assertEqual(entrance.bridges(LINKS), ["docker0"])

    def test_a_visitor_is_brought_only_by_the_card_that_the_filter_of_their_network_names(
        self,
    ):
        found = ways(
            ("default", "ens3"), ("192.168.77.0/24", "ens4"), ("10.8.0.0/24", "wg0")
        )
        self.assertEqual(
            [rule for rule in entrance.visitors(found) if " @" not in rule],
            [
                "ip6 saddr fe80::/10 return",
                "ip saddr 10.8.0.0/24 return",
                'ip saddr 192.168.77.0/24 iifname "ens4" goto bring',
                "ip saddr 192.168.77.0/24 return",
                'meta nfproto ipv4 iifname "ens3" goto bring',
                "meta nfproto ipv4 return",
            ],
        )
        lines = entrance.filters(found, 41510).splitlines()
        self.assertEqual(
            [
                re.search(r"pref (\d+) .* src (\S+) .* dev (\S+)$", line).groups()
                for line in lines
            ],
            [("41511", "192.168.77.0/24", "ens4"), ("41512", "0.0.0.0/0", "ens3")],
        )

    def test_a_visitor_by_a_vpn_or_from_the_suites_own_network_is_left_alone(self):
        found = ways(("172.18.0.0/16", "aps-suite"), ("10.8.0.0/24", "wg0"))
        self.assertEqual([card for *_, card in found], [None, None])
        self.assertEqual(entrance.filters(found, 41510), "")

    def test_the_first_of_two_routes_to_one_network_counts_and_link_local_ones_do_not(
        self,
    ):
        found = ways(
            ("default", "ens3"),
            ("default", "ens4"),
            ipv6=[("fe80::/64", "ens3"), ("fd77::/64", "ens3")],
        )
        self.assertEqual(
            [(str(network), card) for _, network, card in found],
            [("0.0.0.0/0", "ens3"), ("fd77::/64", "ens3")],
        )

    def test_a_card_that_hands_nobody_back_is_told_and_whether_there_is_no_other(self):
        lan, wg0 = ("default", "ens3"), ("10.8.0.0/24", "wg0")
        ppp = [link("lo", link_type="loopback"), link("ppp0", link_type="ppp")]
        down = [link("ens3"), link("sit0", link_type="sit") | {"flags": ["NOARP"]}]
        plain = [one for one in LINKS if one["ifname"] != "wg0"]
        for links, found, told in (
            (LINKS, ways(lan, wg0), "some"),
            (ppp, ways(("default", "ppp0")), "all"),
            (plain, ways(lan, ("172.18.0.0/16", "aps-suite")), ""),
            (down, ways(lan), ""),
        ):
            with self.subTest(told=told, links=len(links)):
                self.assertEqual(entrance.apart(links, found), told)

    def test_only_what_the_kernel_took_a_filter_for_is_brought(self):
        found = ways(("default", "ens3"), ("192.168.77.0/24", "ens4"))
        one = blank()
        with (
            mock.patch.object(entrance, "run", return_value=mock.Mock(stderr="")),
            mock.patch.object(entrance, "ok"),
            mock.patch.object(entrance, "say"),
            mock.patch.object(
                entrance, "shown", side_effect=["", *["filter pref 41511 u32 "] * 2]
            ),
        ):
            one.turn(found)
        self.assertEqual([card for *_, card in one.ways], [None, "ens3"])

    def test_a_new_list_is_written_whole_before_any_filter_of_the_old_one_goes(self):
        done, there = [], ["filter pref 41510 u32 \nfilter pref 41511 u32 "]

        def tc(*command, text=None):
            done.append(re.sub(r" protocol.*", "", text or " ".join(command)))
            there[0] += "\nfilter pref 42510 u32 "
            return mock.Mock(stderr="", returncode=0)

        with (
            mock.patch.object(entrance, "run", tc),
            mock.patch.object(entrance, "say"),
            mock.patch.object(entrance, "shown", lambda: there[0]),
        ):
            blank().turn(ways(("default", "ens3")))
        self.assertEqual(
            [line.strip() for line in done],
            [
                "tc qdisc add dev lo clsact",
                "filter add dev lo egress pref 42510",
                "tc filter del dev lo egress pref 41511",
                "tc filter del dev lo egress pref 41510",
            ],
        )


def blank():
    """An Entrance that asked the server for nothing yet."""
    one = object.__new__(entrance.Entrance)
    one.ports = {name: 24430 + n for n, name in enumerate(entrance.PORTS)}
    one.inside, one.wanted, one.ways, one.turned = [], None, [], None
    one.stop, one.end, one.last = False, math.inf, 0
    return one


def files():
    """The kernel's rules and HAProxy's configuration as the Entrance fills them in."""
    one = blank()
    one.values = {
        **one.ports,
        "NAME": "suite.test",
        "SUITE": entrance.SUITE,
        "LEASE": 2500,
        "MAXCONN": 10,
    }
    rules = one.filled("entrance.nft", INSIDE="", VISITORS="    return")
    return rules, one.filled("haproxy.cfg")


def part(text, head):
    """The lines that stand under `head`, up to the next line that is no deeper than it."""
    found = re.search(rf"(?m)^( *){re.escape(head)}.*\n((?:\1 +.*\n)*)", text)
    return [line.strip() for line in found[2].splitlines()]


class Files(unittest.TestCase):
    def test_every_blank_of_both_files_is_filled(self):
        rules, config = files()
        for text in (config, rules):
            self.assertEqual(re.findall(r"@[A-Z_]+@", text), [])
        self.assertIn('iifname "aps-suite" accept', part(rules, "chain not_ours"))

    def test_the_greeting_asks_for_the_entrances_own_name(self):
        self.assertEqual(entrance.HELLO[0], 0x16)  # a TLS handshake
        self.assertIn(b"entrance.invalid", entrance.HELLO)


class Unheld(unittest.TestCase):
    """A visitor who can't be handed back, on a port that nobody holds: the suite by its name, and nothing else."""

    def test_what_is_opened_in_their_name_would_come_in_by_another_card(self):
        found = ways(("default", "ens3"), ("10.8.0.0/24", "wg0"))
        visitor = ipaddress.ip_address("10.8.0.5")
        taken = [
            line.split()[-1]
            for line in entrance.filters(found, 41510).splitlines()
            if visitor in ipaddress.ip_network(re.search(r"src (\S+)", line)[1])
        ]
        self.assertEqual(taken, ["ens3"])

    def test_so_their_door_opens_nothing_but_the_suite(self):
        rules, config = files()
        doors = re.search(
            r"redirect to .*443 : (\d+), 80 : (\d+)",
            " ".join(part(rules, "chain unheld")),
        )
        reached = {}
        for port in doors.groups():
            head = next(
                head
                for head in re.findall(r"(?m)^frontend .*", config)
                if f"bind 0.0.0.0:{port}" in part(config, head)
            )
            lines = part(config, head)
            self.assertIn("tcp-request content reject", lines)
            reached[head] = [line.split()[1] for line in lines if "_backend" in line]
        self.assertEqual(
            reached, {"frontend unheld": ["suite"], "frontend unheld80": ["self"]}
        )
        for backend in ("suite", "self"):
            servers = [
                line for line in part(config, f"backend {backend}") if "server" in line
            ]
            self.assertEqual([line.split()[2][:5] for line in servers], ["unix@"])

    def test_it_comes_after_whoever_forwards_the_port_and_whoever_listens_on_it(self):
        rules, _ = files()
        chain = part(rules, "chain unheld")
        self.assertEqual(
            chain[:3],
            [
                "type nat hook prerouting priority dstnat + 50;",
                "jump not_ours",
                "socket transparent { 0, 1 } accept",
            ],
        )
        self.assertIn("tcp dport @alive_24430 ", chain[3])
        self.assertEqual(part(rules, "chain arriving")[1], "jump not_ours")

    def test_their_ports_are_closed_to_whoever_asks_for_them_and_count_nobody(self):
        rules, _ = files()
        lines = part(rules, "chain private")
        for port in blank().ports.values():
            self.assertTrue(all(str(port) in line for line in lines[-2:]), port)
        self.assertNotIn("24434", " ".join(part(rules, "chain last")))


class Dropped(unittest.TestCase):
    def dropped(self, seen, now, addresses=1, later=None):
        with (
            mock.patch.object(entrance, "counted", return_value=later or now),
            mock.patch.object(
                entrance, "addresses", return_value={4: ["x"] * addresses, 6: []}
            ),
            mock.patch.object(entrance.time, "sleep"),
        ):
            return entrance.dropped(seen, now)

    def test_two_brought_and_none_arrived_since_the_start(self):
        self.assertTrue(self.dropped((0, 0), (2, 0)))
        self.assertFalse(self.dropped((0, 0), (1, 0)))

    def test_once_somebody_arrived_one_address_alone_proves_nothing(self):
        self.assertFalse(self.dropped((9, 9), (12, 9)))
        self.assertTrue(self.dropped((9, 9), (12, 9), addresses=2))

    def test_one_that_arrives_meanwhile_is_not_lost(self):
        self.assertFalse(self.dropped((0, 0), (2, 0), later=(2, 1)))

    def test_the_addresses_are_read_from_the_kernels_lists(self):
        told = {
            "from4": "elements = { 192.168.77.2 timeout 5s expires 4s900ms, 10.0.0.1 expires 4s }",
            "from6": "elements = { fd77::2 timeout 5s expires 4s }",
        }
        with mock.patch.object(
            entrance, "run", lambda *command: mock.Mock(stdout=told[command[-1]])
        ):
            self.assertEqual(
                entrance.addresses(), {4: ["192.168.77.2", "10.0.0.1"], 6: ["fd77::2"]}
            )


class Refused(unittest.TestCase):
    def test_rules_that_the_kernel_refuses_leave_no_accept_rule_of_its_own(self):
        """A new version ends here, and the one that runs keeps the ports and its own rule."""
        rule = "-A INPUT -p tcp -m multiport --dports {},1 -m comment --comment aps-entrance -j ACCEPT"
        told = "\n".join([rule.format(24430), rule.format(24436)])
        done, one = [], blank()
        one.ways, one.filled = [], lambda *_, **__: ""
        answers = {
            "nft": mock.Mock(returncode=1, stderr="syntax error"),
            "iptables": mock.Mock(stdout=told),
            "ip6tables": mock.Mock(stdout=told),
        }
        with (
            mock.patch.object(
                entrance, "run", lambda *command, **_: answers[command[0]]
            ),
            mock.patch.object(entrance, "ok", lambda *command: done.append(command)),
            self.assertRaisesRegex(SystemExit, "refused the rules: syntax error"),
        ):
            one.raise_rules()
        self.assertEqual([command[0] for command in done], ["iptables", "ip6tables"])
        self.assertTrue(all("24430,1" in command for command in done))


class Drain(unittest.TestCase):
    """How long the open connections get, over a clock of its own: a new version's page may stay open for days."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.wait, self.beat = Path(folder.name) / "wait", Path(folder.name) / "beat"

    def ended(self, seconds, last=None, told=(), others=0):
        """When it ends, with the last connection's end or as the moments tell when it was told to stop; the other
        program's last connection ends at `others`. HAProxy is killed when it has one yet."""
        now, one = [0.0], blank()
        one.proxy = mock.Mock()
        one.proxy.poll = lambda: 0 if last is not None and now[0] >= last else None

        def sleep(more):
            before, now[0] = now[0], now[0] + more
            if any(before < at <= now[0] for at in told):
                one.told()

        def ss(*command, **_):
            self.assertEqual(command[0], "ss")
            return mock.Mock(stdout="ESTAB\n" if now[0] < others else "")

        clock = mock.Mock(monotonic=lambda: now[0], sleep=sleep)
        with (
            mock.patch.object(entrance, "time", clock),
            mock.patch.multiple(entrance, WAIT=self.wait, BEAT=self.beat),
            mock.patch.object(entrance, "run", ss),
        ):
            if 0 in told:
                one.told()
            one.drain(seconds)
        one.proxy.send_signal.assert_called_once_with(signal.SIGUSR1)
        self.killed = one.proxy.kill.called
        return round(now[0])

    def test_it_ends_with_the_last_connection_or_when_the_time_is_over(self):
        self.assertEqual(self.ended(entrance.LAST, last=600), 600)
        self.assertFalse(self.killed)
        self.assertEqual(self.ended(entrance.LAST), 12 * 3600)
        self.assertTrue(self.killed)

    def test_a_stop_leaves_them_eight_seconds_whoever_they_are_of(self):
        self.assertEqual(self.ended(8, told=[0], others=600), 8)
        self.assertFalse(self.beat.exists())
        self.assertEqual(self.ended(entrance.LAST, told=[600], others=9999), 608)

    def test_the_uninstalls_stop_waits_for_the_other_programs_and_for_nobody_else(self):
        self.wait.write_text("3600")
        self.assertEqual(self.ended(8, told=[0], others=600), 608)
        self.assertTrue(self.beat.exists())  # nobody takes it for one that stands still
        self.assertEqual(
            self.ended(8, told=[0]), 8
        )  # a page of the suite's, still open
        self.assertEqual(
            self.ended(entrance.LAST, told=[300], others=600), 608
        )  # a version before

    def test_that_wait_has_its_end_which_a_second_stop_does_not_move(self):
        self.wait.write_text("3600")
        self.assertEqual(self.ended(8, told=[0], others=99999), 3608)
        self.assertEqual(self.ended(8, told=[0, 3000], others=99999), 3608)

    def test_the_rules_stay_for_the_connections_of_the_version_before(self):
        """Which has a HAProxy of its own: this one's ended."""
        self.wait.write_text("3600")
        self.assertEqual(self.ended(8, last=1, told=[0], others=600), 600)
        self.assertFalse(self.killed)


EPOCH = 1_798_000_000  # the time of the day when a test of Loop begins


class Loop(unittest.TestCase):
    """main() over a clock and a server of its own: `counts` is what the kernel's counters say as time goes by."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.now, self.calls, self.good, self.counts = 100.0, [], True, {}
        self.table, self.alive, self.until = True, True, 100
        self.said, self.cleared, self.listening = [], [], []
        one = self.one = blank()
        one.stop, one.proxy = False, mock.Mock()
        one.proxy.poll.return_value = None
        one.filled = lambda name: ""
        one.start_proxy = lambda: self.calls.append("proxy")
        one.good = lambda: self.good
        one.look = self.look
        one.firewall = lambda: False
        one.raise_rules = lambda: self.calls.append("raise")
        one.tell_rules = lambda: self.calls.append("tell")
        one.renew = lambda: self.table and self.alive
        one.taken_over = lambda: self.table and not self.alive
        one.let_go = lambda: self.calls.append("let go")
        one.drain = lambda seconds: self.calls.append(f"drain {seconds}")
        for name, value in {
            "Entrance": lambda name: one,
            "RUN": Path(folder.name),
            "BEAT": Path(folder.name) / "beat",
            "HELD": Path(folder.name) / "held",
            "STATE": Path(folder.name) / "state.json",
            "listens": lambda port: port in self.listening,
            "say": lambda *words: self.said.append((round(self.now), " ".join(words))),
            "ok": lambda *command, text=None: self.done(command, text),
            "clear": lambda: self.calls.append("clear"),
            "clear_firewall": lambda gone: self.cleared.append(gone),
            "counted": self.counted,
            "addresses": lambda which="from": {
                4: ["192.0.2.9"] if which == "came" else ["192.0.2.9", "192.0.2.66"],
                6: [],
            },
        }.items():
            patch = mock.patch.object(entrance, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        clock = mock.Mock(
            monotonic=lambda: self.now,
            sleep=self.sleep,
            time=lambda: EPOCH + self.now - 100,
        )
        patch = mock.patch.object(entrance, "time", clock)
        patch.start()
        self.addCleanup(patch.stop)
        self.enterContext(mock.patch.dict("os.environ", {"NC_DOMAIN": "suite.test"}))

    def look(self):
        self.one.wanted = self.one.ways = [
            ("ip", ipaddress.ip_network("0.0.0.0/0"), "ens3")
        ]
        return False

    def done(self, command, text):
        if text:
            self.calls.append(text)
        return self.table

    def counted(self, first="brought", then="arrived"):
        for at, told in sorted(self.counts.items(), reverse=True):
            if self.now - 100 >= at and first in told:
                return told[first], told.get(then, 0)
        return 0, 0

    def sleep(self, seconds):
        self.now += seconds
        self.passed()
        if self.now - 100 > self.until:
            self.one.stop = True

    def passed(self):
        """What changes on the server as the time goes by."""

    def told(self, words):
        return [at - 100 for at, line in self.said if words in line]

    def test_told_to_stop_it_lets_go_first_and_leaves_nothing(self):
        self.until = 3
        entrance.main()
        self.assertEqual(self.calls, ["proxy", "raise", "let go", "drain 8", "clear"])

    def test_one_that_another_took_over_leaves_the_rules_and_waits_for_its_last_connection(
        self,
    ):
        self.alive = False
        entrance.main()
        self.assertEqual(self.calls, ["proxy", "raise", "drain 43200"])

    def test_the_accept_rules_that_go_with_it_are_of_whoever_no_longer_listens(self):
        """Its own, and that of a new version that ended before it had the ports."""
        self.until = 3
        entrance.main()
        with mock.patch.object(entrance, "listens", lambda port: port == 24436):
            self.assertEqual(
                [self.cleared[-1](p) for p in (24430, 24436, 24442)],
                [True, False, True],
            )

    def test_two_failed_greetings_let_the_ports_go_and_five_seconds_start_haproxy_anew(
        self,
    ):
        self.good, self.until = True, 9

        def passed():
            self.good = self.now > 108.5

        self.passed = passed
        entrance.main()
        self.assertEqual(self.told("let 443 and 80 go")[0], 1)
        self.assertEqual(self.calls.count("proxy"), 2)
        self.assertEqual(len(self.told("holding 443 and 80")), 2)

    def test_rules_that_a_firewall_took_away_are_put_back(self):
        self.until = 3

        def passed():
            self.table = self.calls.count("raise") > 1

        self.passed = passed
        entrance.main()
        self.assertEqual(self.calls.count("raise"), 2)

    def test_a_firewall_that_drops_all_that_is_brought_is_tried_more_and_more_rarely(
        self,
    ):
        # each time that the ports are held, two more are brought; at the ports themselves they get through
        self.until = 5000

        def passed():
            came = 2 * len(self.told("holding 443 and 80"))
            self.counts = {0: {"brought": came, "tried": 9 * came, "through": 9 * came}}

        self.passed = passed
        entrance.main()
        waits = [line for _, line in self.said if "drops the visitors" in line]
        self.assertEqual(
            [re.search(r"for (\d+) min", line)[1] for line in waits],
            ["1", "10", "60", "60"],
        )
        self.assertNotIn("stopped4", str(self.calls))

    def test_visitors_whom_the_firewall_stops_everywhere_cost_the_suite_no_minute(self):
        self.until = 20
        self.counts = {1: {"brought": 3}, 3: {"brought": 3, "tried": 2}}
        entrance.main()
        self.assertEqual(self.told("drops the visitors"), [1])
        self.assertEqual(self.told("not for us"), [3])
        self.assertEqual(len(self.told("holding 443 and 80")), 2)
        self.assertIn(
            "add element inet aps_entrance stopped4 { 192.0.2.66 }", self.calls
        )

    # What the administrators hear of it: when it let the ports go, and for how many seconds

    def heard(self):
        if not entrance.STATE.exists():
            return None
        return json.loads(entrance.STATE.read_text()).get("stopped")

    def assert_heard(self, after, seconds):
        """That the ports were let go so many seconds after the test began, within a turn of the loop."""
        at, told = self.heard()
        self.assertAlmostEqual(at, EPOCH + after, delta=1)
        self.assertAlmostEqual(told, seconds, delta=1)

    def crashed(self, ago, port=24430, boot=None):
        """An instance that had the ports until so many seconds ago, and was not told to stop."""
        entrance.HELD.write_text(f"{boot or entrance.BOOT} {port}")
        os.utime(entrance.HELD, (EPOCH - ago, EPOCH - ago))

    def test_a_crash_is_heard_of_from_the_moment_it_last_had_the_ports(self):
        self.until = 3
        for ago, seconds in ((2, 2), (0.2, 1), (3600, 3600)):
            with self.subTest(ago=ago):
                self.now, self.one.stop = 100.0, False
                self.crashed(ago)
                entrance.main()
                self.assertEqual(self.heard(), [int(EPOCH - ago), seconds])

    def test_no_planned_end_is_heard_of(self):
        """A stop, a new version that takes over from one that still answers, a restart of the server and a file that a
        power cut left half written."""
        self.until = 3
        entrance.main()
        self.assertFalse(entrance.HELD.exists())
        for name, prepare in (
            ("after a stop", lambda: None),
            ("a new version", lambda: self.crashed(1, port=24436)),
            ("another boot", lambda: self.crashed(90, boot="other")),
            ("half written", lambda: entrance.HELD.write_text("")),
        ):
            with self.subTest(name):
                self.now, self.one.stop = 100.0, False
                self.listening = [24436]
                prepare()
                entrance.main()
                self.assertIsNone(self.heard())

    def test_one_that_another_took_over_leaves_the_others_note(self):
        self.alive = False
        entrance.main()
        self.assertTrue(entrance.HELD.exists())

    def test_ports_let_go_for_more_than_five_seconds_are_heard_of_and_a_moment_is_not(
        self,
    ):
        for until, told in ((104, False), (112, True)):
            with self.subTest(until=until):
                self.now, self.one.stop, self.until = 100.0, False, 20

                def passed(until=until):
                    self.good = not 101 < self.now < until

                self.passed = passed
                entrance.main()
                self.assertEqual(self.heard() is not None, told)
        self.assert_heard(1, 11)

    def test_one_that_was_frozen_knows_it_by_the_clock(self):
        """The turn of the loop itself takes 0.3 seconds more."""
        for frozen, told in ((4.6, False), (4.8, True), (60, True)):
            with self.subTest(frozen=frozen):
                self.now, self.one.stop, self.until = 100.0, False, 90
                left = [frozen]

                def passed(left=left):
                    if self.now > 110 and left:
                        self.now += left.pop()

                self.passed = passed
                entrance.main()
                self.assertEqual(self.heard() is not None, told)
        self.assert_heard(10, 60)

    def test_one_told_to_stop_while_it_fails_is_heard_of_at_its_next_start(self):
        self.until = 20
        self.passed = lambda: setattr(self, "good", self.now < 105)
        entrance.main()
        self.assertTrue(entrance.HELD.exists())

    def test_a_disk_that_takes_no_note_does_not_stop_it(self):
        self.until = 3
        with (
            mock.patch.object(entrance, "HELD", Path("/proc/none/held")),
            mock.patch.object(entrance, "STATE", Path("/proc/none/state.json")),
        ):
            entrance.keep(apart="some")
            entrance.main()
        self.assertEqual(self.calls[-1], "clear")


if __name__ == "__main__":
    unittest.main()
