<!--
  - SPDX-FileCopyrightText: 2026 APS Conecta
  - SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 10. The suite asks for no fixed port and shares 443 and 80 by name through its Entrance

Accepted, 2026-12-28 (spec #683, trial #684).

## Context

A centre's server may already run other programs, and one of them often holds 443 and 80. Staff need the suite at its
name with no number at the end, so both programs have to answer on the same ports. The other program is not ours: it is
never stopped, changed or restarted, it keeps seeing each visitor's own address, and it is out of reach for 3 seconds at
most when our part fails. The trial put a prototype in front of the real suite, beside a real Nginx, in virtual machines
with their own kernel.

## Decision

- **One container, the Entrance («Puerta de entrada»), on every server.** It runs on the server's own network with
  `NET_ADMIN` and `NET_RAW`, and holds no key and no access to Docker. A kernel rule redirects new connections for 443
  and 80 to private ports of HAProxy, which reads the name asked for without decrypting. The suite's name goes to our
  Caddy, and everything else to the program that holds the port, opened in the visitor's name. Callers inside the
  server, its containers among them, are the exception: their answer would never come back, so the other program sees
  the server's address.
- **The rule holds only while the Entrance answers.** 443 and 80 are in a set of the kernel for 2.5 seconds at a time.
  Every 0.3 seconds a greeting to the Entrance's own name, answered by the Entrance itself, renews them. Two failed
  greetings in a row take them out. The greeting never reaches our Caddy, so a closed suite does not let go of the
  ports.
- **It reaches our Caddy through a Unix socket in a volume that only the two share**, with the visitor's address in the
  PROXY protocol. Caddy publishes no port. It believes that header on the socket alone: on 443 inside Docker it
  goes on answering plain TLS, as the suite's containers and `suite-back.sh` ask it.
- **A new version takes over by replacing the whole table in one step.** Each instance names its set after its own
  private port. The old one finds its set gone, takes no more visitors and ends with its last open connection. Both run
  for a while, so the old container is renamed before the new one starts, never stopped first.
- **What is opened in a visitor's name has a conntrack zone of its own** for its original direction. Without it the
  kernel takes such a connection for another one of the same visitor when both get the same port, and the visitor hangs.
- **The table is written by an `nft` of 1.1.1 or older**, whatever system the image is built on. Debian 12's own `nft`
  (1.0.6) crashes on every use beside a set or a map written by 1.1.3 or newer, also after the Entrance was killed, and
  its administrator could not reload a firewall.
- **A firewall that drops the redirected visitors opens the way back.** The table counts the visitors before and after
  the server's firewalls. When two are lost and none arrives, the Entrance lets go. The installer refuses such a server.
- **Calls stay apart**, on Nextcloud's own port 3478, TCP and UDP. 443 UDP is left to whoever holds it.

## Considered Options

- `tproxy` in place of a redirect: Linux skips it for visitors that come in through a network bridge.
- A private port of the server for Caddy: one more port to find free and to hide from the network.
- A check that asks the suite: at night, with the suite closed, its name would land on the other program's page.
- `docker stop` and then the new version: between both, the suite's name reaches the other program, and what is still
  open when the stop's time ends is cut.
- Low source ports for the connections in a visitor's name, in place of the zone: a router gives its visitors those too.

## What was tried

The prototype is on the branch `trial/684-entrance`, which is never merged; 3537fc2b is its last commit, and run
52311215986 tried it whole, on GitHub's KVM runners. The real suite was installed twice, on Debian 12. The rest used a
small stand-in for the suite, with a real Nginx as the other program.

| Question | Answer |
|---|---|
| The real suite beside Nginx on 80 and 443, on Debian 12 | From the one command to «Listo», with a backup. A staff member signs in, a document opens in Euro-Office and is saved, and two browsers in a call decode each other's sound, with Talk on 3478. Nginx, asked every half second from before the install until the restart, answered right all 1708 times on each port |
| The same with Nginx on 443 UDP too | The same, 1621 times on each port, and Nginx answers over HTTP/3 before the install and beside the suite |
| Whose address each side sees | The visitor's own, from two IPv4 and two IPv6 addresses: in Nextcloud's log and its audit log, and in Nginx's. When Docker publishes the other program, it sees Docker's address over IPv6, as it does without the Entrance. A container of the server reaches it with the server's address |
| Crashed ten times on each of four systems | Nginx out of reach for 0.6 seconds at most with the container killed, 0.5 with HAProxy killed |
| Frozen ten times on each of four systems | 2.6 seconds at most with the container frozen, 2.4 with HAProxy frozen |
| A new version | A download open since before the change ends whole, no visitor of either program on 443, or of Nginx on 80, fails, and the old version ends by itself |
| 1 GiB of a staff member, middle of three, two machines | Up: 10 and 13 seconds through the Entrance, 16 and 13 without it. Down: 3 seconds both ways. The Entrance uses 2.4 seconds of processor time at most |
| 1 GiB of the other program, four machines | 1.0 to 4.7 seconds through the Entrance, 0.6 to 3.3 without it. The Entrance uses 0.7 to 3.4 seconds of processor time |
| 2000 open connections and 2000 questions of one address | None fails. Without the zone, 178 and 170 did (run 52306770714) |
| Four times more work than processors, for a minute | No greeting fails |
| Debian 12, Debian 13, Ubuntu 24.04 and AlmaLinux 9 | All of the stand-in's answers here hold on each. Both programs come back by themselves after a restart of the server or of Docker, and after `nft flush ruleset` |
| Docker 29 as the installer adds it, and 26 as Debian 13 ships it | Both |
| `ufw` that allows only SSH, `ufw` that also allows 80 and 443, and `firewalld` that allows the web | Both programs answer, also after a reload |
| The server's own `nft` beside the table | Works on the four systems. With a table written by `nft` 1.1.3, 1.1.5 or 1.1.7 it crashes on Debian 12, and with 1.0.6, 1.0.9 or 1.1.1 it works (runs 52301579850 and 52302640157) |

## What does not work

- **A firewall written by hand in nftables that drops everything else**: an accept in our table does not undo another
  table's drop. The first visitors wait until the Entrance lets go by itself. Nginx then answered all 120 questions of
  the next 12 seconds, but the suite is not reached. The prototype tries again after a minute, and the first visitors of
  each try wait too. It is a refusal of #690. A container of the server, as the first visitor, meets the same drop, so
  the installer needs no visitor from outside to find it.
- **A firewall that keeps 443 and 80 closed on purpose**: the accept rule in the server's firewall is for whoever comes
  in through the shared ports. Behind a `ufw` that allowed only SSH, the suite was reached, and so was Nginx, which the
  network could not reach before.
- **The suite's name while the Entrance is not there**: it reaches the other program. After a restart of the server that
  lasts up to 3 seconds, until Docker starts the Entrance. With HAProxy alone frozen, it lasts until the Entrance starts
  HAProxy anew, after 5 seconds without a good greeting. With the whole container frozen, it lasts until something thaws
  or restarts it: nothing in the prototype does, and the trial thawed it by hand.
- **The suite's name at 127.0.0.1**: it reaches the other program. `aps/command/aps-conecta.sh` and
  `aps/uninstall/before.py` ask there, and have to ask at the server's own address.

## Not tried

- The real suite on the other three systems, behind a firewall, or while the Entrance is crashed or frozen.
- That second try, a minute later, behind a firewall that drops the redirected visitors.
- A program that speaks first on 443, or that answers at one address of the server only.
- Servers without IPv4, with an ARM processor, with `iptables-legacy` or with Docker without root.
- Another reverse proxy than Nginx, and a program that writes its own redirects for 443.
- The change of version by AIO itself: the trial renamed the old container and started the new one by hand (#692).

## Consequences

- An open page keeps its connection for the notifications, and with it the old version of the Entrance: #692 gives the
  old one a limit.
- A stop cuts what is still open when its time ends, 8 seconds in the prototype. The uninstall (#696) has to wait longer
  for the other program's downloads.
- HAProxy accepts 10,000 connections at once in the prototype. The limit is the other program's too, so the product sets
  it from the server's memory.
- `nft` stays behind its newest version in the image until no server runs Debian 12. A check with that system's own
  `nft`, beside the Entrance's table, stays in the clean-machine run.
