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
- **The server's own firewall judges every visitor of the other program.** What the Entrance opens in a visitor's name
  leaves through `lo` untracked, with a mark. There a `tc` filter for each network the server knows turns it back in
  through the network card which that visitor comes by. The kernel takes it for a new visitor of 443 or 80, and the
  firewall lets it through or stops it as without the Entrance: by port, by address, by network card, and by Docker's
  rules. Nothing reads the rules or asks about them, so there is no change to notice. The suite's name is not judged: it
  is reachable whatever the firewall says about 443 and 80. For that the Entrance keeps an accept rule in the server's
  `iptables` and `ip6tables`, for what came in through 443 and 80, in memory only, and puts it back when a reload drops
  it. It does not undo a drop in another nftables table (see «What does not work»). The filters live in memory like the
  table, and a packet that finds none is dropped, never let in through `lo`, which firewalls trust.
- **Only whoever can be handed back is redirected to the program that has the port.** The redirect and the `tc` filters are written from one list, network
  by network, narrowest first: a visitor is brought only when they come by the card that the filter of their network
  names. Everybody else goes to the other program untouched, as without the Entrance, and does not find the suite by
  a port that it has: a visitor by a VPN or another card without Ethernet frames, one by a card that has just appeared,
  and one with an IPv6 link-local address. The suite's own containers are left out too, by the fixed name of their network's
  bridge, so none reaches the other program where the firewall hides it.
- **On a port that nobody holds, those visitors get a door that knows the suite alone**: its name goes to our Caddy, from
  80 to its secure address, and anything else is closed. Nothing is ever opened in their name, for the filter of the
  default route would let it in by another card, where the firewall may open what it closes on theirs. The redirect to
  that door is the last nat chain of `prerouting`, so a port that Docker, `firewalld` or anybody else forwards is theirs
  first. A program of the server that listens at the address asked for is found for each visitor by the kernel's
  `socket` expression, so nobody has to look for one or ask it. The door works only while the ports are alive.
- **A new list of networks takes the place of the old one without a gap**: its filters are written beside the old ones,
  which then go widest network first. A new version always writes its own, so what an older one left never counts.
- **The rule holds only while the Entrance answers.** 443 and 80 are in a set of the kernel for 2.5 seconds at a time.
  Every 0.3 seconds a greeting to the Entrance's own name, answered by the Entrance itself, renews them. Two failed
  greetings in a row take them out. The greeting never reaches our Caddy, so a closed suite does not let go of the
  ports.
- **It reaches our Caddy through a Unix socket in a volume that only the two share**, with the visitor's address in the
  PROXY protocol. Caddy publishes no port. It believes that header on the socket alone: on 443 inside Docker it
  goes on answering plain TLS, as the suite's containers and `suite-back.sh` ask it.
- **It tries the other program up to three times, 2 seconds each.** In the minute after the Entrance takes the ports, a
  connection may get an address and port that the kernel still holds from before. With a single try, 13 of 2000
  questions of one address failed on Debian 12 (run 52334411925).
- **A new version takes over by replacing the whole table in one step.** Each instance names its set after its own
  private port. The old one finds its set gone, takes no more visitors and ends with its last open connection. Both run
  for a while, so the old container is renamed before the new one starts, never stopped first. AIO's start does it, in a
  night as in the way back to the release before (`entrance-change.sh`). A new one that does not serve within a minute
  goes, and the old one gets its name back.
- **The uninstall takes it away last, and waits for the other program's connections.** The Entrance lets go of 443 and
  80 at once, so new visitors go straight to the other program, and ends 8 seconds after the last connection that it
  opened to that program, or after an hour. Those of a version before that is still ending count too, for they need the
  same rules; a page of the suite that is still open does not. Nothing starts it again: while the uninstall runs, Docker
  starts none of the suite's containers by itself. A container of the Entrance's own image then takes its rules out of
  the kernel once more, for one that was killed leaves them there.
- **What is opened in a visitor's name has a conntrack zone of its own** for its original direction. Without it the
  kernel takes such a connection for another one of the same visitor when both get the same port, and the visitor hangs.
- **The table is written by an `nft` of 1.1.1 or older**, whatever system the image is built on. Debian 12's own `nft`
  (1.0.6) crashes on every use beside a set or a map written by 1.1.3 or newer, also after the Entrance was killed, and
  its administrator could not reload a firewall.
- **A firewall that drops the redirected visitors opens the way back.** The table counts the visitors before and after
  the server's firewalls. When two are lost and none arrives, the Entrance lets go, and tries again after 1 minute, then
  10, then every 60, or at once when the firewall's rules were written anew. The installer refuses such a server.
- **A visitor whom the firewall bans on every port is told from such a firewall** by how they fare at the ports
  themselves once those are let go. Stopped there too, they are not brought for 10 minutes, and the Entrance takes the
  ports back at once.
- **The mastercontainer looks after an Entrance that stands still**: it lets a paused one go on and starts an unhealthy
  one again. Docker does neither.
- **Calls stay apart**, on Nextcloud's own port 3478, TCP and UDP. 443 UDP is left to whoever holds it.

## Considered Options

- Finding out whether the firewall opens a port, with a visitor from a container and by reading the rules: one visitor
  cannot tell «some addresses» from «closed», each firewall writes its rules its own way, and a change is noticed late.
- `tproxy` in place of a redirect: Linux skips it for visitors that come in through a network bridge.
- A private port of the server for Caddy: one more port to find free and to hide from the network.
- A check that asks the suite: at night, with the suite closed, its name would land on the other program's page.
- `docker stop` and then the new version: between both, the suite's name reaches the other program, and what is still
  open when the stop's time ends is cut.
- Low source ports for the connections in a visitor's name, in place of the zone: a router gives its visitors those too.

## What was tried

The prototype is on the branch `trial/684-entrance`, which is never merged. Run 52311215986 tried it whole at 3537fc2b,
on GitHub's KVM runners. The real suite was installed twice, on Debian 12. The rest used a small stand-in for the suite,
with a real Nginx as the other program. The server's firewall as judge came after that, at 1047bd0c: run 52343696199
tried the whole stand-in with it on the four systems, and run 52348431865 the reloads and the lost filters.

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
| Four times more work than processors, for a minute | No greeting fails, and the other program answers every question. On Debian 12 and Ubuntu 24.04 up to 2.8 seconds pass without an answer, and 0.1 on the other two. An earlier form of the prototype reached 4.4 on Debian 12 (run 52334411925), and the one before the server's firewall was the judge 0.8 (run 52311215986) |
| Debian 12, Debian 13, Ubuntu 24.04 and AlmaLinux 9 | All of the stand-in's answers here hold on each. Both programs come back by themselves after a restart of the server or of Docker, and after `nft flush ruleset` |
| Docker 29 as the installer adds it, and 26 as Debian 13 ships it | Both |
| `ufw` that allows 80 and 443, and `firewalld` that allows the web | Both programs answer, also after a reload |
| A firewall that opens 443 and 80, closes them, or narrows them to one address, a network or a network card, while the Entrance runs | The other program answers whom it answers without the Entrance, and nobody else; the suite answers everybody. Asked by five visitors from two networks, over IPv4 and IPv6, on each port, with Nginx on the server and published by Docker, behind `ufw`, `firewalld` and rules by hand in nftables that name the ports. Of 102,474 answers, none refused a visitor whom the firewall lets through and none let through one whom it stops, but for `ufw`'s reload below, also while the Entrance starts, stops and changes its version. The first visitor after a change already gets the new answer. Without this, 2155 of 4459 got through behind `ufw` (run 52326176812) |
| One visitor banned in the server's `iptables`, as `fail2ban` does | The other program refuses that visitor alone |
| Nginx published by Docker, behind a `ufw` that allows only SSH | It answers over IPv4 and not over IPv6, as without the Entrance: Docker's rules pass by `ufw` |
| The `tc` filters removed five times on each of two systems | Back within 1.8 seconds, and no visitor gets a wrong answer meanwhile |
| The server's own `nft` beside the table | Works on the four systems. With a table written by `nft` 1.1.3, 1.1.5 or 1.1.7 it crashes on Debian 12, and with 1.0.6, 1.0.9 or 1.1.1 it works (runs 52301579850 and 52302640157) |

What came after the prototype was tried the same way with the product's own image (#687), on Debian 12 and Ubuntu 24.04, in runs
52358362605, 52360435067 and 52363042726. The ports that nobody holds were tried in run 52371042551 on the same two systems, in
52373844975 on Debian 13, and in 52375938902 on AlmaLinux 9, there with a link-local visitor alone. All are on the branch
`trial/687-entrance`, which is never merged and stays as this record. The permanent checks are #735's:

| Question | Answer |
|---|---|
| A container of the suite asks for the other program, with `ufw` open for SSH alone | Nothing, on 443 and 80, with the Entrance and without it. It reaches the suite by its name inside Docker |
| Nginx opened by `ufw` on a WireGuard card alone, which appears while the Entrance runs, with its routes in `main` and in a table of their own | It answers all 80 questions by that card each time, and nobody by the network |
| A visitor with an IPv6 link-local address | Nginx's own answer on 443 and 80, as without the Entrance, and with nobody on the ports the same door as a VPN's visitor |
| Nobody on 443 and 80, a visitor by WireGuard, whose card `ufw` closes for both ports | The suite answers its name, and 80 sends to its secure address. Any other name, and none, is closed at once |
| Then Nginx takes both ports five times, with `ufw` open on the ordinary card alone, while that visitor asks without pause. The same with Nginx published by Docker, with `userland-proxy` and without it, behind a rule of Docker's for that card | None of 56,830 answers on Debian 12, Debian 13 and Ubuntu 24.04 is Nginx's, and nothing comes in by the ordinary card in that visitor's name. Each time that Nginx goes, the suite answers there again, and no ordinary visitor of the suite notices any of it |
| The same with both ports open to WireGuard | From Nginx's first answer on, each of the visitor's questions gets Nginx's, the suite's name too, and also 30 connections in a row from one port, each beside one that waits to end |
| A program that listens at one address of the server alone | It has that address, and the suite answers a visitor of WireGuard at the other one |
| Rules by hand in nftables that drop everything else, written while both answer | Nginx answers all 414 questions of two visitors in 100 seconds, the slowest in 1.1 seconds. The Entrance lets go for 1 minute, then for 10. Once the rules are written anew and open, the suite answers in 0.5 seconds |
| An older version killed, which left a filter with the right card and another network | The new one writes its own, and each name reaches its program |
| The filters removed five times, with 443 closed and open | Back within 1.6 seconds, and none of 495 answers is wrong |
| A visitor banned on every port who goes on asking, before anybody else has come | The Entrance takes the ports back within a second, and none of another visitor's 100 questions fails |
| Four times more work than processors, for a minute, four times with the Entrance and four without it | Nginx's longest time without an answer is 1.6 seconds with it and 1.1 without it on Debian 12, 2.6 and 3.6 on Ubuntu 24.04. A port of Nginx that the Entrance never has, asked at the same time, differs from 443 by 0.1 seconds at most: the pauses are the machine's |

## What does not work

- **A firewall written by hand in nftables that drops everything else**: an accept in our table does not undo another
  table's drop. The first visitors wait until the Entrance lets go by itself. Nginx then answered all 120 questions of
  the next 12 seconds, but the suite is not reached. The prototype tries again after a minute, and the first visitors of
  each try wait too. The installer refuses such a server (#691). It finds it by a visitor of its own, who comes in
  through the server's network card: a container of the server meets the same drop only where the rules do not let
  Docker's bridges through.
- **A visitor whom the firewall stops** gets a connection that ends without an answer, not a closed port: after 6
  seconds behind `ufw` and rules by hand, 2 behind `firewalld`. Some of `firewalld`'s refusals (ICMP) also go out to the
  visitor.
- **While `ufw` reloads, it lets everybody through for a moment.** It does so without the Entrance too: 359 of 748
  questions against 310 of 748 with it, in five reloads on Ubuntu.
- **Containers of the server are not judged.** They reach the other program also where `ufw` or rules by hand stopped
  them before. The server itself always reached it.
- **The minute after the Entrance takes or leaves the ports, on Debian 12**, for an address with thousands of
  connections: once it let go, 6 to 19 of 4000 were not answered within 8 seconds. After it took them, one of 12,000
  failed in spite of the three tries, in each of two runs (52341651252 and 52342692876). The other three systems lost
  none.
- **The suite's name while the Entrance is not there**: it reaches the other program. After a restart of the server that
  lasts up to 3 seconds, until Docker starts the Entrance. With HAProxy alone frozen, it lasts until the Entrance starts
  HAProxy anew, after 5 seconds without a good greeting. With the whole container frozen, it lasts until the
  mastercontainer sees it: 5 seconds for a paused one, and for any other as long as three failed health checks.
- **The suite's name at 127.0.0.1**: it reaches the other program, so what asks on the server itself asks at an address
  of its network cards.
- **The suite's name by a VPN, by any card without Ethernet frames, or from an IPv6 link-local address, where another
  program has the port**: it reaches that program, or nobody when the firewall closes it. A server that started empty
  answers them, and a web server added later takes the suite away from them, and from everybody when the server has no
  other card.

## Not tried

- The real suite on the other three systems, behind a firewall, or while the Entrance is crashed or frozen.
- A program that speaks first on 443.
- The real suite with the server's firewall as judge, which only the stand-in was tried with.
- A visitor who comes by another card than the server's routes give for its address, and a firewall that drops 443
  before the Entrance's rule sees it.
- Servers without IPv4, with an ARM processor, with `iptables-legacy` or with Docker without root.
- Another reverse proxy than Nginx, and a program that writes its own redirects for 443.

## Consequences

- The installer has nothing to ask about a firewall that closes 443 or 80 or opens them to some addresses only: it goes
  on, and the other program stays as hidden as it was. Only one that drops the redirected visitors is a refusal (#691).
- What the Entrance holds in the server's memory is its nftables table, the accept rules in `iptables` and `ip6tables`,
  the routing rule and its table for the other program's answers, and the `tc` filters on `lo`. It has to look at the
  server's routes all the time and put the filters back, and the uninstall and the removal have to leave none of all
  this.
- An open page keeps its connection for the notifications, and with it the old version of the Entrance, which ends after
  twelve hours: the page connects again by itself. A download that takes longer is cut, and so is one that is open from
  before two changes in that time.
- A stop cuts what is still open when its time ends, 8 seconds. In an uninstall the other program's connections have an
  hour: a download that takes longer is cut, and a page of that program that keeps a connection open makes the uninstall
  last that hour. While it waits nobody puts back a rule of the Entrance that something else on the server removes, and
  what is open then may be cut.
- HAProxy accepts 10,000 connections at once or more, up to 100,000, as a twentieth of the server's memory holds them:
  the limit is the other program's too.
- A server whose network `nextcloud-aio` was made before the Entrance has a bridge of another name, so the suite's own
  containers would be redirected there like any other's. #694 has to refuse the update of a release without the Entrance,
  so that there is no such server.
- `nft` stays behind its newest version in the image until no server runs Debian 12. A check with that system's own
  `nft`, beside the Entrance's table, stays in the clean-machine run.
