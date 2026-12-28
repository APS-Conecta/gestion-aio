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
 * @param {Function} page.show Shows another step.
 */
export default function before({ leave, failed, show }) {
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
			$('next').textContent = broken ? 'Seguir sin última copia' : 'Continuar'
			$('next').classList.toggle('primary', !broken)
			$('again').classList.toggle('primary', broken)
			$('again').disabled = false
		} catch (e) {
			failed(e)
		}
	}
	$('again').addEventListener('click', look)
	$('leave').addEventListener('click', leave)
	$('next').addEventListener('click', () => show('keep'))
	look()
}

/**
 * A fact's row, on this step and on «Listo».
 *
 * @param {object} row As aps/uninstall/before.py makes it.
 */
export function fact(row) {
	const line = element('li', '')
	line.dataset.state = row.look
	line.append(element('span', row.label), element('span', row.value))
	if (row.note) {
		line.append(element('p', row.note))
	}
	return line
}
