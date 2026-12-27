// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later
// The uninstall's page: it exchanges the link's secret for a session and shows the step, whose text is /<step>.html and
// whose code is /<step>.js.
import { $, api, element, openLink, showHeader } from './page.js'

const MINUTE = 60_000 // the page ends once nobody asks for half an hour (aps/uninstall/uninstall.py, IDLE)
const GONE = 'No se pudo comunicar con el servidor: la página se cerró o falló la conexión. '
const AGAIN = 'Para volver, ejecuta de nuevo el comando en el servidor.'
const NOTHING = 'No se desinstaló nada. '
const GOES_ON = 'Si la desinstalación ya empezó, sigue sola o espera tu respuesta. '
const REPORTED = 'El informe quedó en el servidor, en la carpeta de lo que conservaste o, si no conservaste nada, en la de root.'
let asking = null
let current = 'before'

/**
 * The page's last words, in place of the step.
 *
 * @param {string} title The heading.
 * @param {string} text What it says.
 */
function end(title, text) {
	clearInterval(asking)
	$('step').replaceChildren(element('h1', title), element('p', text))
}

/**
 * Says that a request failed; one without an answer means that the page is no longer there.
 *
 * @param {Error} error As `api` throws it.
 */
function failed(error) {
	const told = { progress: GOES_ON + AGAIN, done: REPORTED }[current] ?? NOTHING + AGAIN
	end('La página no responde', error.answer ? error.message : GONE + told)
}

/** Closes the page with nothing uninstalled. */
async function leave() {
	try {
		await api('POST', '/api/leave', {})
	} catch (e) {
		return failed(e)
	}
	end('No se desinstaló nada', 'La página se cerró en el servidor y ya puedes cerrar esta ventana. Para volver, ejecuta '
	+ 'de nuevo el comando.')
}

/**
 * Shows a step.
 *
 * @param {string} step Its name, that of its files.
 */
async function show(step) {
	current = step
	const [text, { default: fill }] = await Promise.all([
		fetch(`/${step}.html`).then((answer) => answer.text()),
		import(`/${step}.js`),
	])
	for (const item of document.querySelectorAll('[data-step]')) {
		item.removeAttribute('aria-current')
	}
	const item = document.querySelector(`[data-step="${step}"]`)
	item.setAttribute('aria-current', 'step')
	item.scrollIntoView({ block: 'nearest', inline: 'center' }) // a phone shows two steps at a time
	$('step').innerHTML = text
	$('step').scrollTop = 0
	// a step the person left says nothing more
	fill({ leave, show, failed: (error) => current === step && failed(error) })
}

try {
	await openLink()
	const state = await api('GET', '/api/state')
	showHeader(state)
	asking = setInterval(() => api('GET', '/api/state').catch(failed), MINUTE)
	await show(state.step)
} catch (e) {
	end('Abre el enlace del comando', e.answer ? e.message : GONE + GOES_ON + AGAIN)
}
