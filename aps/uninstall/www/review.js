// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later
// «Revisar»: what will happen, and the word that lets the uninstall start.
import { $, api, element } from './page.js'

/**
 * Fills in the step.
 *
 * @param {object} page What every step can do.
 * @param {Function} page.failed Says that a request failed.
 * @param {Function} page.show Shows another step.
 */
export default async function review({ failed, show }) {
	const refuse = (text) => {
		$('refused').textContent = text
		$('refused').hidden = !text
	}
	// as aps/uninstall/review.py reads it, which has the last word
	const typed = () => $('word').value.trim().toLowerCase() === 'desinstalar'
	$('back').addEventListener('click', () => show('keep'))
	$('word').addEventListener('input', () => {
		$('uninstall').disabled = !typed()
	})
	$('form').addEventListener('submit', async (event) => {
		event.preventDefault()
		if (!typed()) {
			return
		}
		$('uninstall').disabled = true
		try {
			await api('POST', '/api/uninstall', { word: $('word').value })
			show('progress')
		} catch (e) {
			if (!e.answer) {
				return failed(e)
			}
			refuse(e.message)
		}
	})
	try {
		const { rows, refused } = await api('GET', '/api/review')
		$('summary').replaceChildren(...rows.flatMap((row) => [element('dt', row.label), element('dd', row.value)]))
		$('form').hidden = Boolean(refused)
		refuse(refused && `No se puede desinstalar todavía: ${refused} No se cambió nada.`)
	} catch (e) {
		failed(e)
	}
}
