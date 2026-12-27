// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later
// «Qué conservar»: where the staff's files and the backups are, with what they take, and whether to make a last backup.
// Both are kept.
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
	$('next').addEventListener('click', async () => {
		try {
			await api('POST', '/api/keep', { last: $('last').checked })
			show('review')
		} catch (e) {
			failed(e)
		}
	})
	try {
		const { files, backups, last, refused } = await api('GET', '/api/keep')
		$('choices').hidden = Boolean(refused)
		$('refused').hidden = !refused
		$('refused').textContent = `No se puede desinstalar todavía: ${refused} No se cambió nada.`
		$('files').textContent = files
		$('backups').textContent = backups
		// null when none can be made
		$('last-choice').hidden = typeof last !== 'boolean'
		$('last').checked = last === true
		$('next').disabled = Boolean(refused)
	} catch (e) {
		failed(e)
	}
}
