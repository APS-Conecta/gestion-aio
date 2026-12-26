// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later
import axios from '@nextcloud/axios'
import { generateOcsUrl } from '@nextcloud/router'

/**
 * What the Suite app's OCS API answers.
 *
 * @param {string} method GET, POST or PUT
 * @param {string} path the route after api/v1/
 * @param {object} [data] what a POST or PUT sends
 */
export async function ask(method, path, data) {
	const answer = await axios.request({ method, url: generateOcsUrl(`/apps/aps_suite/api/v1/${path}`), data })
	return answer.data.ocs.data
}
