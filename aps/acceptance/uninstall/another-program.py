#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Before the one command: Docker, from Docker's own packages, and another program on the machine, a container that runs
on a network of its own and keeps a file in a volume of its own, from an image made here of the machine's own `sleep` and
`cat`. That container has the usual port of AIO's page, 8443 and, for UDP alone, that of the calls; a service of the
machine has the wizard's."""

from server import PROGRAM, UNITS, machine

machine(
    "sudo install -m 0755 -d /etc/apt/keyrings "
    "&& sudo curl -fsSL --retry 5 -o /etc/apt/keyrings/docker.asc https://download.docker.com/linux/debian/gpg "
    '&& echo "deb [signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian bookworm stable" '
    "| sudo tee /etc/apt/sources.list.d/docker.list > /dev/null "
    "&& sudo apt-get -qq update && sudo DEBIAN_FRONTEND=noninteractive apt-get -qq install -y docker-ce > /dev/null"
)
libraries = "$(ldd /usr/bin/sleep /usr/bin/cat | grep -o '/lib[^ ]*' | sort -u)"
machine(
    f"tar --create --dereference --absolute-names /usr/bin/sleep /usr/bin/cat {libraries} "
    f'| sudo docker import --change \'CMD ["/usr/bin/sleep", "infinity"]\' - {PROGRAM}:1 '
    f"&& sudo docker network create {PROGRAM} && sudo docker volume create {PROGRAM} "
    f"&& echo 'lo que ya estaba' | sudo tee \"$(sudo docker volume inspect --format '{{{{.Mountpoint}}}}' {PROGRAM})/libro\" "
    f"&& sudo docker run --detach --restart always --name {PROGRAM} --network {PROGRAM} --volume {PROGRAM}:/datos "
    f"--publish 8080:9 --publish 8443:9 --publish 3478:9/udp {PROGRAM}:1"
)
machine(
    f"sudo tee {UNITS}/{PROGRAM}.service > /dev/null && sudo systemctl enable --quiet --now {PROGRAM} "
    "&& timeout 60 sh -c 'until curl -fs -o /dev/null http://127.0.0.1:8081/; do sleep 1; done'",
    """[Service]
ExecStart=/usr/bin/python3 -m http.server 8081
WorkingDirectory=/srv
Restart=always
DynamicUser=yes
[Install]
WantedBy=multi-user.target
""",
)
