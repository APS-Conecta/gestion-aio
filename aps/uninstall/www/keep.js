// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later
// «Qué conservar»: where the staff's files and the backups are, with what they take. Both are kept.
import { $, api } from './page.js'

/**
 * Fills in the step.
 *
 * @param {object} page What every step can do.
 * @param {Function} page.failed Says that a request failed.
 * @param {Function} page.show Shows another step.
 */
export default async function keep({ failed, show }) {
	$('back').addEventListener('click', () => show('before'))
	$('next').addEventListener('click', () => show('review'))
	try {
		const { files, backups, refused } = await api('GET', '/api/keep')
		$('choices').hidden = Boolean(refused)
		$('refused').hidden = !refused
		$('refused').textContent = `No se puede desinstalar todavía: ${refused} No se cambió nada.`
		$('files').textContent = files
		$('backups').textContent = backups
		$('next').disabled = Boolean(refused)
	} catch (e) {
		failed(e)
	}
}
