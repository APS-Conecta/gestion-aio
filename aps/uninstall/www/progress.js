// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later
// «Desinstalar»: each step's progress and the log, while the server goes on by itself, and what a pause asks.
import { fact } from './before.js'
import { $, api, element } from './page.js'

const SECOND = 1000
const PATIENCE = 60 // failed questions in a row: Docker's network goes meanwhile, and the connection may with it
const STATES = { '': 'Pendiente', running: 'En curso', green: 'Completado', failed: 'No se completó' }
const TITLES = {
	running: 'Desinstalando',
	paused: 'Desinstalación en pausa',
	returning: 'Volviendo a abrir la suite',
	stopped: 'No se desinstaló nada',
}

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
	let shown = null // the question on the page, as text
	const answer = async (text) => {
		for (const button of $('answers').children) {
			button.disabled = true
		}
		try {
			await api('POST', '/api/answer', { answer: text })
		} catch (e) {
			if (!e.answer) {
				return failed(e)
			}
			// another page answered first: the next look tells what is asked, if anything still is
		}
		shown = null
	}
	$('stop').addEventListener('click', async () => {
		$('stop').disabled = true
		try {
			await api('POST', '/api/stop-backup', {})
		} catch (e) {
			if (!e.answer) {
				failed(e) // with an answer, it ended meanwhile
			}
		}
		$('stop').disabled = false
	})
	const ask = (question) => {
		const text = JSON.stringify(question)
		if (text === shown) {
			return // its buttons keep the focus
		}
		shown = text
		$('question').hidden = !question
		$('question-title').textContent = question?.title
		$('question-text').textContent = question?.text
		$('answers').replaceChildren(...(question?.answers ?? []).map((label, first) => {
			const button = element('button', label)
			button.type = 'button'
			button.className = first ? '' : 'primary'
			button.addEventListener('click', () => answer(label))
			return button
		}))
	}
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
			ask(now.question)
		}
		if (now?.status === 'done') {
			return show('done')
		}
		if (now?.status === 'stopped') {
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
	$('title').textContent = TITLES[now.status] ?? TITLES.running
	const told = now.status === 'paused' && now.final ? 'halted' : now.status
	for (const lead of ['running', 'paused', 'halted', 'returning']) {
		$(lead).hidden = told !== lead
	}
	$('copying').hidden = !now.copying
	$('record').hidden = now.status === 'paused'
	$('steps').replaceChildren(...now.steps.map(({ label, state }) => fact({
		label,
		value: STATES[state],
		look: state,
		note: now.question?.step === label ? now.question.why : '',
	})))
	$('log').replaceChildren(...now.log.map(({ time, text }) => {
		const line = element('li', ` ${text}`)
		line.prepend(element('time', time))
		return line
	}))
	$('log').scrollTop = $('log').scrollHeight
}
