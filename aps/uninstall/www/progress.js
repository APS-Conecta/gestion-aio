// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later
// «Desinstalar»: each step's progress and the log, while the server goes on by itself.
import { fact } from './before.js'
import { $, api, element } from './page.js'

const SECOND = 1000
const PATIENCE = 60 // failed questions in a row: Docker's network goes meanwhile, and the connection may with it
const STATES = { '': 'Pendiente', running: 'En curso', green: 'Completado', failed: 'No se completó' }

/**
 * Fills in the step, until the uninstall ends.
 *
 * @param {object} page What every step can do.
 * @param {Function} page.leave Closes the page with nothing uninstalled.
 * @param {Function} page.failed Says that a request failed.
 * @param {Function} page.show Shows another step.
 */
export default async function progress({ leave, failed, show }) {
	$('back').addEventListener('click', () => show('review'))
	$('leave').addEventListener('click', leave)
	let silent = 0
	for (;;) {
		let now
		try {
			now = await api('GET', '/api/progress')
			silent = 0
		} catch (e) {
			silent++
			if (e.answer || silent > PATIENCE) {
				return failed(e)
			}
		}
		if (now) {
			fill(now)
		}
		if (now?.status === 'done') {
			return show('done')
		}
		if (now?.status === 'stopped') {
			$('title').textContent = 'No se desinstaló nada'
			$('lead').hidden = true
			$('stopped').hidden = false
			$('stopped').textContent = now.why
			$('after').hidden = false
			return
		}
		await new Promise((resolve) => setTimeout(resolve, SECOND))
	}
}

/**
 * Shows the steps and the log as they are.
 *
 * @param {object} now What GET /api/progress answered.
 */
function fill(now) {
	$('steps').replaceChildren(...now.steps.map(({ label, state }) => fact({ label, value: STATES[state], look: state })))
	$('log').replaceChildren(...now.log.map(({ time, text }) => {
		const line = element('li', ` ${text}`)
		line.prepend(element('time', time))
		return line
	}))
	$('log').scrollTop = $('log').scrollHeight
}
