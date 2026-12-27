// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later
// «Listo»: the report, as the server wrote it beside what is kept.
import { fact } from './before.js'
import { $, api, element } from './page.js'

/**
 * Fills in the step.
 *
 * @param {object} page What every step can do.
 * @param {Function} page.failed Says that a request failed.
 */
export default async function done({ failed }) {
	try {
		const { clean, saved, kept, sections, file } = await api('GET', '/api/report')
		$('clean').hidden = !clean
		$('partly').hidden = clean
		$('saved').hidden = !saved
		$('file').textContent = saved
		for (const said of document.querySelectorAll('.kept')) {
			said.hidden = !kept
		}
		$('report').replaceChildren(...sections.flatMap(section))
		$('download').href = URL.createObjectURL(new Blob([file], { type: 'text/plain;charset=utf-8' }))
	} catch (e) {
		failed(e)
	}
}

/**
 * A part of the report: its title, what it says and its rows.
 *
 * @param {object} part As aps/uninstall/notes.py makes it.
 */
function section(part) {
	const nodes = [element('h2', part.title)]
	if (part.text) {
		nodes.push(element('p', part.text))
	}
	if (part.rows.length) {
		const rows = element('ul', '')
		rows.className = 'progress'
		rows.append(...part.rows.map(fact))
		nodes.push(rows)
	}
	return nodes
}
