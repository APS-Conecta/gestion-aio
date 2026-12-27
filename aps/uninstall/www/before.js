// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later
// «Antes de empezar»: how this server is, asked once the page is there, and again when the person says so.
import { $, api, element } from './page.js'

/**
 * Fills in the step.
 *
 * @param {object} page What every step can do.
 * @param {Function} page.leave Closes the page with nothing uninstalled.
 * @param {Function} page.failed Says that a request failed.
 */
export default function before({ leave, failed }) {
	const look = async () => {
		$('again').disabled = true
		$('facts').replaceChildren(element('li', 'Revisando este servidor…'))
		try {
			const { broken, rows } = await api('GET', '/api/before')
			$('facts').replaceChildren(...rows.map(fact))
			$('working').hidden = broken
			for (const id of ['broken', 'repair', 'again']) {
				$(id).hidden = !broken
			}
		} catch (e) {
			failed(e)
		}
		$('again').disabled = false
	}
	$('again').addEventListener('click', look)
	$('leave').addEventListener('click', leave)
	look()
}

/**
 * A fact's row.
 *
 * @param {object} row As aps/uninstall/before.py makes it.
 */
function fact(row) {
	const line = element('li', '')
	line.dataset.state = row.look
	line.append(element('span', row.label), element('span', row.value))
	if (row.note) {
		line.append(element('p', row.note))
	}
	return line
}
