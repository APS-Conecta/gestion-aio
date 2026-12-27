# The suite's Caddy answers on 443 inside Docker as before, and on a socket for the Entrance, whose PROXY header alone it
# believes: Caddy takes the header from a Unix socket, and `skip` leaves the TCP listener without it. Talk is not here.
/^https:\/\/{\$NC_DOMAIN}:443 {$/a\
    bind 0.0.0.0 unix//entrance/suite.sock|0222
s/^\( *\)# proxy-protocol-placeholder$/\1proxy_protocol {\n\1    timeout 5s\n\1    fallback_policy skip\n\1}/
s/# layer4-placeholder/# nextcloud-aio-talk has a port of its own/
s/# tls-placeholder/tls/
