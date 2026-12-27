// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later
// «Revisar»: what will happen, and the words that let the uninstall start: its own and one for each deletion.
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
	const called = { files: 'los archivos', backups: 'las copias' }
	const box = (what) => $(`delete-${what}`).querySelector('input')
	let deletes = []
	// as aps/uninstall/review.py reads them, which has the last word
	const said = (input, word) => input.value.trim().toLowerCase() === word
	const typed = () => said($('word'), 'desinstalar') && deletes.every((what) => said(box(what), 'eliminar'))
	$('back').addEventListener('click', () => show('keep'))
	$('form').addEventListener('input', () => {
		$('uninstall').disabled = !typed()
	})
	$('form').addEventListener('submit', async (event) => {
		event.preventDefault()
		if (!typed()) {
			return
		}
		$('uninstall').disabled = true
		try {
			await api('POST', '/api/uninstall', {
				word: $('word').value,
				delete: Object.fromEntries(deletes.map((what) => [what, box(what).value])),
			})
			show('progress')
		} catch (e) {
			if (!e.answer) {
				return failed(e)
			}
			refuse(e.message)
		}
	})
	try {
		const { rows, refused, delete: asked } = await api('GET', '/api/review')
		deletes = asked
		if (deletes.length) {
			$('lead').textContent = `Pediste eliminar ${deletes.map((what) => called[what]).join(' y ')}. Después de presionar «Desinstalar» no hay vuelta atrás.`
		}
		$('deletes').hidden = !deletes.length
		for (const what of deletes) {
			$(`delete-${what}`).hidden = false
		}
		$('summary').replaceChildren(...rows.flatMap((row) => {
			const value = element('dd', row.value)
			value.dataset.state = row.look
			return [element('dt', row.label), value]
		}))
		$('form').hidden = Boolean(refused)
		refuse(refused && `No se puede desinstalar todavía: ${refused} No se cambió nada.`)
	} catch (e) {
		failed(e)
	}
}
