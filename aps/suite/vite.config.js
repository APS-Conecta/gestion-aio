// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later
import { createAppConfig } from '@nextcloud/vite-config'

// The place's page, js/aps_suite-main.mjs, which lib/Settings/Admin.php loads, with its styles inside.
export default createAppConfig({ main: 'src/main.js' }, { inlineCSS: true })
