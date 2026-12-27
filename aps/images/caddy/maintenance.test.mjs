// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later
// The maintenance page's own script, run over a stand-in for its page and for the front that serves it: what a person
// reads in each state. The clean-machine acceptance opens the page in a browser (checks/92-maintenance.py).

import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { setTimeout } from 'node:timers/promises'
import { runInNewContext } from 'node:vm'

const html = readFileSync(new URL('maintenance.html', import.meta.url), 'utf8')
const script = html.split('<script>')[1].split('</script>')[0]
process.env.TZ = 'America/Santiago' // the browser's
const SENTENCES = ['on-time', 'late', 'restarting']
const SERVER = Date.parse('2026-12-24T05:20:00Z') // the server's clock
const night = (state, minutesAgo) => JSON.stringify({ state, since: SERVER / 1000 - minutesAgo * 60 })

// The page opened with the front answering `body`; look(next) is its next request, null for one that fails.
async function open(body, headers = { 'x-aps-maintenance': '1' }) {
	const page = Object.fromEntries([...html.matchAll(/<(\w+) id="([\w-]+)"/g)].map(([, , id]) => [id, { hidden: true }]))
	let look
	let reloads = 0
	const answer = async () => {
		if (body === null) {
			throw new TypeError('Failed to fetch')
		}
		return new Response(body, { status: 502, headers: { date: new Date(SERVER).toUTCString(), ...headers } })
	}
	// A browser whose clock is years behind: the page never asks it.
	class Clock extends Date {
		static now() {
			throw new Error('the page read the browser\'s clock')
		}
	}
	runInNewContext(script, {
		document: { getElementById: (id) => page[id] },
		fetch: answer,
		location: { reload: () => reloads++ },
		setInterval: (run) => {
			look = run
		},
		Date: Clock,
	})
	const deadline = performance.now() + 5000
	while (reloads === 0 && Object.values(page).every((part) => part.hidden)) {
		assert.ok(performance.now() < deadline, 'the page never settled: it shows nothing and did not reload')
		await setTimeout(1)
	}
	return {
		// each part a person sees: a sentence of «En mantenimiento» only with it
		shown: () => Object.keys(page).filter((id) => !page[id].hidden && !(page.night.hidden && SENTENCES.includes(id))),
		back: () => page.back.textContent,
		reloads: () => reloads,
		look: async (next) => {
			body = next
			await look()
		},
	}
}

test('the night at work: the expected return, counted from the server\'s clock, until it is late', async () => {
	const page = await open(night('night', 44))
	assert.deepEqual(page.shown(), ['night', 'on-time'])
	assert.equal(page.back(), '02:21')
	await page.look(night('night', 45))
	assert.deepEqual(page.shown(), ['night', 'late'])
})

test('the restart, and then the suite that could not come back, however long ago', async () => {
	const page = await open(night('restarting', 1))
	assert.deepEqual(page.shown(), ['night', 'restarting'])
	await page.look(night('failed', 0))
	assert.deepEqual(page.shown(), ['failed'])
	assert.deepEqual((await open(night('failed', 60 * 24 * 3))).shown(), ['failed'])
})

test('a night that never said how it ended promises nothing six hours later', async () => {
	for (const state of ['night', 'restarting']) {
		assert.equal((await open(night(state, 359))).shown()[0], 'night')
		assert.deepEqual((await open(night(state, 360))).shown(), ['down'])
	}
})

test('no state, which the front answers with the page itself, promises nothing', async () => {
	assert.deepEqual((await open(html)).shown(), ['down'])
})

test('the uninstall: the suite was closed, whom to ask for a file, and neither an hour nor a return', async () => {
	const page = await open(JSON.stringify({ state: 'closed' }))
	assert.deepEqual(page.shown(), ['closed'])
	assert.equal(page.back(), undefined)
	const said = html.match(/<main id="closed".+?<\/main>/s)[0]
	assert.match(said, /<h1>Esta suite se cerró<\/h1>/)
	assert.match(said, /pídeselo a quien administra el servidor/)
	assert.doesNotMatch(said, /volver|disponible|minutos|<code>/i)
	await page.look(html) // the uninstall was cancelled: the front has the state no more
	assert.deepEqual(page.shown(), ['down'])
})

test('a request that fails keeps what the page says', async () => {
	const page = await open(night('failed', 1))
	await page.look(null)
	assert.deepEqual(page.shown(), ['failed'])
	assert.equal(page.reloads(), 0)
})

test('the suite\'s own answer reloads the page', async () => {
	assert.equal((await open('Not found', {})).reloads(), 1)
})

test('administrators read the command, staff whom to tell, and nobody AIO\'s address', () => {
	for (const id of ['failed', 'down']) {
		const said = html.match(new RegExp(`<main id="${id}".+?</main>`, 's'))[0]
		assert.match(said, /<code>sudo aps-conecta<\/code>/)
		assert.match(said, /avísale/)
	}
	assert.doesNotMatch(html, /8080/)
})
