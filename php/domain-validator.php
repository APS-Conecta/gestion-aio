<?php
declare(strict_types=1);

$domain = '';
if (isset($_GET['domain']) && is_string($_GET['domain'])) {
    $domain = $_GET['domain'];
}

// APS: the suite's own certificate and its key, which its Caddy front renews, so AIO's page on port 8080 opens under the
// suite's name, where HSTS refuses a self-signed one. 204 leaves any other name to the internal issuer.
if (parse_url($_SERVER['REQUEST_URI'] ?? '', PHP_URL_PATH) === '/certificate') {
    $name = $_GET['server_name'] ?? '';
    $isName = is_string($name) && preg_match('/^[a-z0-9][a-z0-9.-]*$/D', $name) === 1;
    $found = $isName ? (glob("/mnt/suite-caddy/caddy/certificates/*/$name/$name.crt") ?: []) : [];
    usort($found, static fn (string $a, string $b): int => filemtime($b) <=> filemtime($a));
    $key = $found === [] ? false : @file_get_contents(substr($found[0], 0, -4) . '.key');
    if ($key === false) {
        http_response_code(204);
    } else {
        echo file_get_contents($found[0]) . $key;
    }
    return;
}

// The internal caddy instance on port 8080 accepts any hostname as it only issues self-signed
// certificates. It needs this endpoint to silence caddy's unprotected on-demand TLS warning.
if (($_SERVER['REQUEST_URI'] ?? '') === '/internal' || str_starts_with($_SERVER['REQUEST_URI'] ?? '', '/internal?')) {
    http_response_code(200);
} elseif (!str_contains($domain, '.')) {
    http_response_code(400);
} elseif (str_contains($domain, '/')) { 
    http_response_code(400);
} elseif (str_contains($domain, ':')) { 
    http_response_code(400);
} elseif (filter_var($domain, FILTER_VALIDATE_DOMAIN, FILTER_FLAG_HOSTNAME) === false) { 
    http_response_code(400);
} elseif (filter_var($domain, FILTER_VALIDATE_IP)) { 
    http_response_code(400);
} else {
    // Commented because logging is disabled as otherwise all attempts will be logged which spams the logs
    // error_log($domain . ' was accepted as valid domain.');
    http_response_code(200);
}
