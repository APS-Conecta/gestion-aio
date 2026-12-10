# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The certificate-budget refusal Caddy's log tells, exactly as the withdrawn 2026-12-09 v1.2.0 cut logged
it (run 48404519122's evidence), and the lines that never count as one (#219)."""

import unittest

import refusals

REFUSED = (
    "2026-12-09T22:00:32.468979651Z "
    '{"level":"error","ts":1796853632.4687924,"logger":"tls.obtain",'
    '"msg":"could not get certificate from issuer",'
    '"identifier":"cesfam-prueba-aps-conecta.gestion.apsconecta.cl",'
    '"issuer":"acme-v02.api.letsencrypt.org-directory","error":"HTTP 429 '
    "urn:ietf:params:acme:error:rateLimited - too many certificates (5) already issued for this exact set "
    "of identifiers in the last 168h0m0s, retry after 2026-12-10 14:33:03 UTC: see "
    'https://letsencrypt.org/docs/rate-limits/#new-certificates-per-exact-set-of-identifiers"}'
)
NOISE = """\
2026-12-09T22:00:08.121331518Z {"level":"error","ts":1796853608.1211846,"logger":"caddy.listeners.layer4","msg":"matching connection","remote":"172.18.0.2:36800","error":"EOF"}
2026-12-09T22:00:11Z caddy says something that is not JSON
2026-12-09T22:02:36.281727265Z {"level":"error","ts":1796853756.2815406,"logger":"tls.obtain","msg":"will retry","error":"[cesfam-prueba-aps-conecta.gestion.apsconecta.cl] Obtain: creating new order: attempt 1: HTTP 429 urn:ietf:params:acme:error:rateLimited - too many certificates (5) already issued for this exact set of identifiers","attempt":2,"retrying_in":120}
"""


class Refusal(unittest.TestCase):
    def test_the_budget_refusal_names_the_name_and_when_the_window_opens(self):
        self.assertEqual(
            refusals.refusal(NOISE + "\n" + REFUSED),
            (
                "cesfam-prueba-aps-conecta.gestion.apsconecta.cl",
                "2026-12-10 14:33:03 UTC",
            ),
        )

    def test_noise_never_counts_as_a_refusal(self):
        self.assertIsNone(refusals.refusal(NOISE))

    def test_no_log_never_counts(self):
        self.assertIsNone(refusals.refusal(""))


if __name__ == "__main__":
    unittest.main()
