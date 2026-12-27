# The suite's Caddy publishes no port and shares a volume with the Entrance; Talk keeps Nextcloud's own port.
.aio_services_v1 |= (map(
  if .container_name == "nextcloud-aio-caddy" then
    .image_tag = $caddy | del(.ports) | .depends_on += ["nextcloud-aio-entrance"]
    | .volumes += [{source: "nextcloud_aio_entrance", destination: "/entrance", writeable: true}]
    | .aio_variables |= map(if startswith("talk_port=") then "talk_port=3478" else . end)
  elif .container_name == "nextcloud-aio-address" then .image_tag = $address
  else . end)
  + [{container_name: "nextcloud-aio-entrance", display_name: "Puerta de entrada",
      image: "ghcr.io/aps-conecta/gestion-caddy", image_tag: $entrance, internal_port: "host", restart: "unless-stopped",
      cap_add: ["NET_ADMIN", "NET_RAW"], environment: ["NC_DOMAIN=%NC_DOMAIN%"],
      volumes: [{source: "nextcloud_aio_entrance", destination: "/entrance", writeable: true}]}])
