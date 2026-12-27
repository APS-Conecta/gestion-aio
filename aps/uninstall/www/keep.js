// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later
// «Qué conservar»: where the staff's files and the backups are, with what they take, whether each is kept or deleted, and
// whether to make a last backup, which is offered only while the backups are kept.
import { $, api } from './page.js'

/**
 * Fills in the step.
 *
 * @param {object} page What every step can do.
 * @param {Function} page.failed Says that a request failed.
 * @param {Function} page.show Shows another step.
 */
export default async function keep({ failed, show }) {
	const deletes = () => ['files', 'backups'].filter((what) => document.querySelector(`[name="${what}"]:checked`).value === 'delete')
	let offered = false
	const chosen = () => {
		$('nothing').hidden = deletes().length < 2
		$('last-choice').hidden = !offered || deletes().includes('backups')
	}
	$('choices').addEventListener('change', chosen)
	$('back').addEventListener('click', () => show('before'))
	$('next').addEventListener('click', async () => {
		try {
			await api('POST', '/api/keep', { last: $('last').checked, delete: deletes() })
			show('review')
		} catch (e) {
			failed(e)
		}
	})
	try {
		const { files, backups, remote, last, delete: asked, refused } = await api('GET', '/api/keep')
		$('choices').hidden = Boolean(refused)
		$('refused').hidden = !refused
		$('refused').textContent = `No se puede desinstalar todavía: ${refused} No se cambió nada.`
		$('files').textContent = files
		$('backups').textContent = backups
		$('beside').hidden = remote
		$('apart').hidden = !remote
		for (const what of asked ?? []) {
			document.querySelector(`[name="${what}"][value="delete"]`).checked = true
		}
		// null when none can be made
		offered = typeof last === 'boolean'
		$('last').checked = last === true
		chosen()
		$('next').disabled = Boolean(refused)
	} catch (e) {
		failed(e)
	}
}
