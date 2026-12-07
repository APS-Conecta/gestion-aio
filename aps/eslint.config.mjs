// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later
import { recommendedJavascript } from '@nextcloud/eslint-config'

// Nextcloud's ESLint config as shipped (rule 13 of «Estándares de código»), over our own JavaScript under aps/.
export default [
	// Leaflet, vendored as it ships (provisionador/www/leaflet.js.license).
	{ ignores: ['provisionador/www/leaflet.js'] },
	...recommendedJavascript,
]
