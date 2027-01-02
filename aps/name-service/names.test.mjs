// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later
// Seam 4: the name service's HTTP API against in-memory fakes of Cloudflare's DNS API and of its storage.
// Fixture codes only: the DEIS-code gate proves no real register code is named here.

import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { chmodSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { createServer } from 'node:http'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'
import { fakeCloudflare, fakeStorage } from './fakes.mjs'
import { nameService } from './names.mjs'

const TOKEN = 'cloudflare-token-fixture'
const ZONE = 'apsconecta.cl'
const ORIGIN = 'https://gestion-nombres.apsconecta.workers.dev'
const SLUGS = { 999001: 'cesfam-los-castanos', 999002: 'cecosf-estrecho' }
const CASTANOS = 'cesfam-los-castanos.gestion.apsconecta.cl'
const ESTRECHO = 'cecosf-estrecho.gestion.apsconecta.cl'
const CHALLENGE = (n) => String(n).padEnd(43, 'x')
const { vars: PRODUCTION } = JSON.parse(readFileSync(new URL('wrangler.jsonc', import.meta.url), 'utf8').replace(/^\/\/.*$/gm, ''))
const LIMITS = { perIpPerDay: PRODUCTION.CLAIMS_PER_IP_PER_DAY, perWeek: PRODUCTION.CLAIMS_PER_WEEK }
const DAY = 86_400_000
const MANY = Object.fromEntries(Array.from({ length: 90 }, (_, i) => [String(999100 + i), `centro-${i}`]))

function deployment({ suffix = 'gestion.apsconecta.cl', table = SLUGS, tests = {}, cuts = {}, testsOpen = false } = {}) {
	const cloudflare = fakeCloudflare({ token: TOKEN, zone: ZONE })
	const storage = fakeStorage()
	const clock = { ms: 0 }
	const start = (slugs) => nameService({ storage, fetch: cloudflare.fetch, token: TOKEN, zone: ZONE, suffix, slugs, tests, cuts, testsOpen, claimLimits: LIMITS, now: () => clock.ms })
	let serve = start(table)
	const post = async (path, body, headers = {}) => {
		const response = await serve(new Request(ORIGIN + path, {
			method: 'POST',
			headers: { 'Content-Type': 'application/json', ...headers },
			body: typeof body === 'string' ? body : JSON.stringify(body),
		}))
		return { status: response.status, body: await response.json() }
	}
	const as = (credential) => ({ 'X-Api-User': credential.username, 'X-Api-Key': credential.password })
	return {
		cloudflare,
		storage,
		post,
		clock,
		as,
		/** A redeploy, with the slug table of a later register if given. */
		restart(slugs = table) { serve = start(slugs) },
		serve: (request) => serve(request),
		claim: (code, ip = '198.51.100.1') => post('/claim', { code }, { 'CF-Connecting-IP': ip }),
		release: (code, token = TOKEN) => post('/release', { code }, { Authorization: `Bearer ${token}` }),
		/** A release with a credential, in the headers /address and /update take, instead of APS's token. */
		releaseAs: (credential, code = credential.username) => post('/release', { code }, as(credential)),
		/** The CI queue's turn, taken or given back with APS's token. */
		queue: (holder, minutes, token = TOKEN, service) => post('/queue', { holder, minutes, ...(service === undefined ? {} : { service }) }, { Authorization: `Bearer ${token}` }),
		unqueue: (holder, token = TOKEN) => post('/unqueue', { holder }, { Authorization: `Bearer ${token}` }),
	}
}

test("a cut establishment's code claims its name only with APS's token, on every deployment", async () => {
	const aps = { 'CF-Connecting-IP': '198.51.100.1', Authorization: `Bearer ${TOKEN}` }
	const client = { 'CF-Connecting-IP': '198.51.100.1' }
	const CUT = { 999019: 'cesfam-prueba-instalacion' }
	for (const open of [false, true]) {
		const names = deployment({ cuts: CUT, testsOpen: open })
		const refused = await names.post('/claim', { code: '999019' }, client)
		assert.equal(refused.status, 401, 'the cut rows never open, whatever the deployment')
		const { status, body } = await names.post('/claim', { code: '999019' }, aps)
		assert.equal(status, 201, body.error)
		assert.deepEqual([body.name, body.username], ['cesfam-prueba-instalacion.gestion.apsconecta.cl', '999019'])
		const again = await names.post('/claim', { code: '999019' }, aps)
		assert.equal(again.status, 409, 'a cut row holds its name, open or not, never replaced')
		assert.equal((await names.release('999019')).status, 200)
	}
})

test("a claim answers the code's name and a credential for it", async () => {
	const names = deployment()
	const { status, body } = await names.claim('999001')
	assert.equal(status, 201)
	assert.match(body.password, /^[A-Za-z0-9_-]{43}$/)
	assert.deepEqual({ ...body, password: '' }, {
		name: CASTANOS,
		username: '999001',
		password: '',
		subdomain: 'cesfam-los-castanos',
		server_url: ORIGIN,
	})
})

test('a second claim for the code is refused, after a restart too, and the first credential keeps working', async () => {
	const names = deployment()
	const first = (await names.claim('999001')).body
	names.restart()
	const { status, body } = await names.claim('999001')
	assert.equal(status, 409)
	assert.match(body.error, new RegExp(`${CASTANOS} is already claimed.*APS Conecta can release it`))
	assert.equal((await names.post('/address', { address: '192.168.1.10' }, names.as(first))).status, 200)
})

test("a claimed name stays the code's when a later register renames it or gives its slug to another code", async () => {
	const names = deployment()
	const castanos = (await names.claim('999001')).body
	names.restart({ 999001: 'cesfam-los-castanos-santiago', 999002: 'cesfam-los-castanos' })
	const { status, body } = await names.claim('999002')
	assert.equal(status, 409)
	assert.match(body.error, new RegExp(`${CASTANOS} is already claimed`))
	assert.equal((await names.claim('999001')).status, 409)
	assert.deepEqual((await names.post('/address', { address: '10.0.0.9' }, names.as(castanos))).body, { name: CASTANOS, type: 'A', address: '10.0.0.9' })
	await names.post('/update', { subdomain: castanos.subdomain, txt: CHALLENGE(1) }, names.as(castanos))
	assert.deepEqual(names.cloudflare.records(), [`A ${CASTANOS} 10.0.0.9`, `TXT _acme-challenge.${CASTANOS} ${CHALLENGE(1)}`])
	assert.deepEqual((await names.release('999001')).body, { name: CASTANOS })
	assert.deepEqual(names.cloudflare.records(), [])
})

test('an address claims at most three names a day; the fourth answers 429 and claims nothing', async () => {
	const names = deployment({ table: MANY })
	for (const code of ['999100', '999101', '999102']) {
		assert.equal((await names.claim(code, '203.0.113.5')).status, 201)
	}
	const { status, body } = await names.claim('999103', '203.0.113.5')
	assert.equal(status, 429)
	assert.match(body.error, /3 names today/)
	assert.equal((await names.claim('999103', '203.0.113.6')).status, 201, 'another address')
	names.restart()
	assert.equal((await names.claim('999104', '203.0.113.5')).status, 429, 'after a restart too')
	names.clock.ms += DAY
	assert.equal((await names.claim('999104', '203.0.113.5')).status, 201)
})

test('all addresses together claim at most 80 names a rolling week, and a release gives none back', async () => {
	const names = deployment({ table: MANY })
	for (let i = 0; i < 80; i++) {
		assert.equal((await names.claim(String(999100 + i), `10.0.${i}.1`)).status, 201)
	}
	assert.equal((await names.release('999100')).status, 200)
	names.restart()
	const { status, body } = await names.claim('999180', '10.1.0.1')
	assert.equal(status, 429)
	assert.match(body.error, /80 names this week/)
	names.clock.ms += 7 * DAY
	assert.equal((await names.claim('999180', '10.1.0.1')).status, 201)
})

test('concurrent claims for one code hand out one credential', async () => {
	const names = deployment()
	const answers = await Promise.all([names.claim('999001'), names.claim('999001'), names.claim('999001')])
	assert.deepEqual(answers.map((a) => a.status).sort(), [201, 409, 409])
})

test('a code outside the register, or a claim that is not one code, is refused', async () => {
	const names = deployment()
	for (const code of ['999999', '__proto__', 'constructor', '', 999001, null]) {
		const { status, body } = await names.claim(code)
		assert.equal(status, typeof code === 'string' ? 404 : 400, String(code))
		assert.ok(body.error, String(code))
	}
	assert.equal((await names.post('/claim', { code: '999001', name: 'otro' })).status, 400)
	assert.equal(names.storage.data.size, 0)
})

test("a test establishment's code claims its name only with APS's token; a listed code needs none", async () => {
	const names = deployment({ tests: { 999009: 'cesfam-prueba' } })
	const client = { 'CF-Connecting-IP': '198.51.100.1' }
	for (const headers of [client, { ...client, Authorization: 'Bearer not-the-token' }]) {
		const { status, body } = await names.post('/claim', { code: '999009' }, headers)
		assert.ok(status >= 400 && status < 500 && body.error, JSON.stringify(headers))
	}
	assert.equal(names.storage.data.size, 0)
	const aps = { ...client, Authorization: `Bearer ${TOKEN}` }
	const { status, body } = await names.post('/claim', { code: '999009' }, aps)
	assert.equal(status, 201, body.error)
	assert.deepEqual([body.name, body.username], ['cesfam-prueba.gestion.apsconecta.cl', '999009'])
	assert.equal((await names.claim('999001')).body.name, CASTANOS)
	assert.equal((await names.post('/claim', { code: '999002' }, aps)).body.name, ESTRECHO)
})

test('an open deployment claims a test row without the token, and its own re-claim frees and replaces the hold', async () => {
	const names = deployment({ tests: { 999009: 'cesfam-prueba' }, testsOpen: true })
	const client = { 'CF-Connecting-IP': '198.51.100.1' }
	const first = (await names.post('/claim', { code: '999009' }, client)).body
	assert.equal(first.name, 'cesfam-prueba.gestion.apsconecta.cl')
	await names.post('/address', { address: '192.168.1.10' }, names.as(first))
	await names.post('/update', { subdomain: first.subdomain, txt: CHALLENGE(1) }, names.as(first))
	const second = (await names.post('/claim', { code: '999009' }, { ...client, 'CF-Connecting-IP': '198.51.100.2' })).body
	assert.notEqual(second.password, first.password)
	assert.deepEqual(names.cloudflare.records(), [], 'the replaced hold leaves no records')
	assert.equal((await names.post('/address', { address: '10.0.0.9' }, names.as(second))).status, 200)
	assert.equal((await names.post('/address', { address: '10.0.0.8' }, names.as(first))).status, 401, 'the replaced credential is dead')
})

test("an open deployment never replaces a listed code's hold; a closed one keeps the token gate and the hold", async () => {
	const open = deployment({ tests: { 999009: 'cesfam-prueba' }, testsOpen: true })
	assert.equal((await open.claim('999001')).status, 201)
	assert.equal((await open.claim('999001')).status, 409, 'a listed code holds once, open or not')
	const closed = deployment({ tests: { 999009: 'cesfam-prueba' } })
	const client = { 'CF-Connecting-IP': '198.51.100.1' }
	assert.equal((await closed.post('/claim', { code: '999009' }, client)).status, 401)
	const aps = { ...client, Authorization: `Bearer ${TOKEN}` }
	assert.equal((await closed.post('/claim', { code: '999009' }, aps)).status, 201)
	assert.equal((await closed.post('/claim', { code: '999009' }, aps)).status, 409, 'a closed deployment keeps the hold')
})

test('storage keeps only a hash of the credential', async () => {
	const names = deployment()
	const { password } = (await names.claim('999001')).body
	assert.ok(!JSON.stringify([...names.storage.data]).includes(password))
})

test('the address update accepts any valid address: IPv4 goes in the A record, IPv6 in the AAAA', async () => {
	const names = deployment()
	const castanos = names.as((await names.claim('999001')).body)
	for (const [address, type, record] of [['192.168.1.10', 'A', '192.168.1.10'], ['203.0.113.7', 'A', '203.0.113.7'], ['fd00::A:10', 'AAAA', 'fd00::a:10'], ['192.168.1.20', 'A', '192.168.1.20']]) {
		const { status, body } = await names.post('/address', { address }, castanos)
		assert.equal(status, 200, address)
		assert.deepEqual(body, { name: CASTANOS, type, address: record })
		assert.deepEqual(names.cloudflare.records(), [`${type} ${CASTANOS} ${record}`], 'the name follows the latest address only')
	}
})

test('an unchanged address makes no Cloudflare call', async () => {
	const names = deployment()
	const castanos = names.as((await names.claim('999001')).body)
	await names.post('/address', { address: '10.0.0.5' }, castanos)
	const calls = names.cloudflare.calls
	assert.equal((await names.post('/address', { address: '10.0.0.5' }, castanos)).status, 200)
	assert.equal(names.cloudflare.calls, calls)
})

test('anything but an IPv4 or IPv6 address, or another record type or name, is refused and changes nothing', async () => {
	const names = deployment()
	const castanos = names.as((await names.claim('999001')).body)
	for (const address of ['999.1.1.1', '1.2.3', '01.2.3.4', '1.2.3.4 ', '::g', 'fe80::1%eth0', '::1]@evil.example/[', '::ffff:192.168.1.10', '::FFFF:c0a8:10a', 'cesfam.example.com', '', 3232235786, null]) {
		const { status, body } = await names.post('/address', { address }, castanos)
		assert.equal(status, 400, String(address))
		assert.ok(body.error, String(address))
	}
	for (const extra of [{ type: 'CNAME' }, { type: 'MX' }, { name: ESTRECHO }]) {
		assert.equal((await names.post('/address', { address: '10.0.0.5', ...extra }, castanos)).status, 400)
	}
	assert.deepEqual(names.cloudflare.records(), [])
})

test('a credential changes only its own name; a wrong or missing one changes nothing', async () => {
	const names = deployment()
	const castanos = (await names.claim('999001')).body
	const estrecho = (await names.claim('999002')).body
	await names.post('/address', { address: '10.0.0.2' }, names.as(estrecho))
	const before = names.cloudflare.records()
	for (const headers of [{}, names.as({ ...castanos, password: estrecho.password }), names.as({ ...estrecho, password: castanos.password }), names.as({ ...castanos, username: '999003' })]) {
		const { status } = await names.post('/address', { address: '10.0.0.66' }, headers)
		assert.equal(status, 401)
	}
	const { status } = await names.post('/update', { subdomain: estrecho.subdomain, txt: CHALLENGE(1) }, names.as(castanos))
	assert.equal(status, 403)
	assert.deepEqual(names.cloudflare.records(), before)
})

test("POST /update keeps the two latest challenge values in the name's _acme-challenge record, as acme-dns does", async () => {
	const names = deployment()
	const castanos = (await names.claim('999001')).body
	for (const n of [1, 2, 3]) {
		const { status, body } = await names.post('/update', { subdomain: castanos.subdomain, txt: CHALLENGE(n) }, names.as(castanos))
		assert.equal(status, 200)
		assert.deepEqual(body, { txt: CHALLENGE(n) })
	}
	assert.deepEqual(names.cloudflare.records(), [`TXT _acme-challenge.${CASTANOS} ${CHALLENGE(2)}`, `TXT _acme-challenge.${CASTANOS} ${CHALLENGE(3)}`])
})

test('concurrent updates still leave the two latest values', async () => {
	const names = deployment()
	const castanos = (await names.claim('999001')).body
	await Promise.all([1, 2, 3].map((n) => names.post('/update', { subdomain: castanos.subdomain, txt: CHALLENGE(n) }, names.as(castanos))))
	assert.deepEqual(names.cloudflare.records(), [`TXT _acme-challenge.${CASTANOS} ${CHALLENGE(2)}`, `TXT _acme-challenge.${CASTANOS} ${CHALLENGE(3)}`])
})

test('an update that is not an ACME challenge value is refused', async () => {
	const names = deployment()
	const castanos = (await names.claim('999001')).body
	for (const body of [{ subdomain: castanos.subdomain, txt: 'v=spf1 -all' }, { subdomain: castanos.subdomain, txt: 'x'.repeat(44) }, { subdomain: castanos.subdomain, txt: [CHALLENGE(1)] }, { subdomain: castanos.subdomain, txt: CHALLENGE(1), type: 'CNAME' }, { subdomain: castanos.subdomain }]) {
		assert.equal((await names.post('/update', body, names.as(castanos))).status, 400, JSON.stringify(body))
	}
	assert.deepEqual(names.cloudflare.records(), [])
})

test('a code changes its records at most five times a minute; more answer 429 and change nothing', async () => {
	const names = deployment()
	const castanos = (await names.claim('999001')).body
	const estrecho = names.as((await names.claim('999002')).body)
	const update = (n) => names.post('/update', { subdomain: castanos.subdomain, txt: CHALLENGE(n) }, names.as(castanos))
	for (const n of [1, 2, 3, 4]) {
		assert.equal((await update(n)).status, 200)
	}
	assert.equal((await names.post('/address', { address: '10.0.0.9' }, names.as(castanos))).status, 200)
	assert.equal((await names.post('/address', { address: '10.0.0.9' }, names.as(castanos))).status, 200, 'unchanged')
	const before = names.cloudflare.records()
	const { status, body } = await update(5)
	assert.equal(status, 429)
	assert.match(body.error, new RegExp(CASTANOS))
	assert.equal((await names.post('/address', { address: '10.0.0.10' }, names.as(castanos))).status, 429)
	assert.equal((await names.releaseAs(castanos)).status, 429, 'a release')
	assert.deepEqual(names.cloudflare.records(), before)
	assert.equal((await names.post('/address', { address: '10.0.0.2' }, estrecho)).status, 200, 'another code')
	names.clock.ms += 60_000
	assert.equal((await update(5)).status, 200)
})

for (const [by, release] of [["APS's token", (names) => names.release('999001')], ["the name's own credential", (names, castanos) => names.releaseAs(castanos)]]) {
	test(`a release with ${by} frees the code's name and its records; the old credential dies and the code can claim again`, async () => {
		const names = deployment()
		const castanos = (await names.claim('999001')).body
		const estrecho = (await names.claim('999002')).body
		for (const [credential, address] of [[castanos, '10.0.0.9'], [estrecho, 'fd00::9']]) {
			await names.post('/address', { address }, names.as(credential))
			await names.post('/update', { subdomain: credential.subdomain, txt: CHALLENGE(1) }, names.as(credential))
		}
		const { status, body } = await release(names, castanos)
		assert.equal(status, 200)
		assert.deepEqual(body, { name: CASTANOS })
		assert.deepEqual(names.cloudflare.records(), [`AAAA ${ESTRECHO} fd00::9`, `TXT _acme-challenge.${ESTRECHO} ${CHALLENGE(1)}`])
		assert.equal((await names.post('/address', { address: '10.0.0.9' }, names.as(castanos))).status, 401)
		assert.equal((await names.claim('999001')).status, 201)
	})
}

test("a credential releases only its own name; another name's, a wrong key, none or a body that is not one code frees nothing", async () => {
	const names = deployment()
	const castanos = (await names.claim('999001')).body
	const estrecho = (await names.claim('999002')).body
	for (const credential of [castanos, estrecho]) {
		await names.post('/address', { address: '10.0.0.2' }, names.as(credential))
	}
	const before = names.cloudflare.records()
	const { status, body } = await names.releaseAs(castanos, '999002')
	assert.equal(status, 403)
	assert.match(body.error, new RegExp(`this credential releases only ${CASTANOS}`))
	for (const credential of [{ ...estrecho, password: castanos.password }, { ...estrecho, password: '' }, { ...estrecho, username: '999003' }]) {
		assert.deepEqual(
			await names.releaseAs(credential, '999002'),
			{ status: 401, body: { error: 'unknown credential' } },
			'the refusal /address and /update give, whether the code holds a name or not',
		)
	}
	assert.equal((await names.post('/release', { code: '999002' })).status, 401, 'no credential')
	for (const release of [{}, { code: 999001 }, { code: '999001', name: CASTANOS }]) {
		assert.equal((await names.post('/release', release, names.as(castanos))).status, 400, JSON.stringify(release))
	}
	assert.deepEqual(names.cloudflare.records(), before)
	for (const code of ['999001', '999002']) {
		assert.equal((await names.claim(code)).status, 409, `${code} still holds its name`)
	}
	assert.deepEqual((await names.release('999002')).body, { name: ESTRECHO }, "APS's token still releases it")
})

test("a credential release waits for the code's changes in flight, so none of them outlives it", async () => {
	const names = deployment()
	const castanos = (await names.claim('999001')).body
	await Promise.all([names.post('/address', { address: '10.0.0.9' }, names.as(castanos)), names.post('/update', { subdomain: castanos.subdomain, txt: CHALLENGE(1) }, names.as(castanos)), names.releaseAs(castanos)])
	assert.deepEqual(names.cloudflare.records(), [])
	assert.equal((await names.claim('999001')).status, 201)
})

test("a release needs APS's token and a claimed code", async () => {
	const names = deployment()
	await names.claim('999001')
	for (const token of ['', 'wrong', `${TOKEN}x`]) {
		assert.equal((await names.release('999001', token)).status, 401)
	}
	assert.equal((await names.post('/release', { code: '999001' })).status, 401)
	const { status, body } = await names.release('999002')
	assert.equal(status, 404)
	assert.match(body.error, /999002 holds no name/)
	assert.equal((await names.claim('999001')).status, 409)
})

test("the CI deployment's names live under ci.gestion.apsconecta.cl, apart from production's", async () => {
	const names = deployment({ suffix: 'ci.gestion.apsconecta.cl' })
	const castanos = (await names.claim('999001')).body
	assert.equal(castanos.name, 'cesfam-los-castanos.ci.gestion.apsconecta.cl')
	await names.post('/address', { address: '10.0.0.9' }, names.as(castanos))
	await names.post('/update', { subdomain: castanos.subdomain, txt: CHALLENGE(1) }, names.as(castanos))
	assert.deepEqual(names.cloudflare.records(), [
		'A cesfam-los-castanos.ci.gestion.apsconecta.cl 10.0.0.9',
		`TXT _acme-challenge.cesfam-los-castanos.ci.gestion.apsconecta.cl ${CHALLENGE(1)}`,
	])
})

test('a Cloudflare outage answers 502 and keeps the stored state, so a retry applies the change', async () => {
	const names = deployment()
	const castanos = names.as((await names.claim('999001')).body)
	names.cloudflare.fail(true)
	const { status, body } = await names.post('/address', { address: '10.0.0.9' }, castanos)
	assert.equal(status, 502)
	assert.match(body.error, /Cloudflare answered 503/)
	names.cloudflare.fail(false)
	assert.equal((await names.post('/address', { address: '10.0.0.9' }, castanos)).status, 200)
	assert.deepEqual(names.cloudflare.records(), [`A ${CASTANOS} 10.0.0.9`])
})

test('unknown paths, other methods and bodies that are not JSON are refused', async () => {
	const names = deployment()
	assert.equal((await names.post('/register', {})).status, 404)
	assert.equal((await names.post('/claim', '{not json')).status, 400)
	const get = await names.serve(new Request(`${ORIGIN}/claim`))
	assert.equal(get.status, 405)
})

test("the CI queue's turn is taken with APS's token and a holder that names no service keeps it until it gives it back", async () => {
	const names = deployment()
	assert.equal((await names.queue('certificate-46728.1', 30, 'a-wrong-token')).status, 401)
	assert.equal((await names.unqueue('certificate-46728.1', 'a-wrong-token')).status, 401)
	assert.equal((await names.post('/queue', { holder: 'certificate-46728.1', minutes: 30 })).status, 401)
	let { status, body } = await names.queue('certificate-46728.1', 30)
	assert.equal(status, 200)
	assert.deepEqual(body, { holder: 'certificate-46728.1', until: 30 * 60_000 })
	;({ status, body } = await names.queue('acceptance-46732.1', 30))
	assert.equal(status, 409)
	assert.deepEqual(body, { holder: 'certificate-46728.1', until: 30 * 60_000 })
	assert.equal((await names.queue('certificate-46728.1', 30)).status, 200, 'the holder takes it again')
	assert.equal((await names.unqueue('acceptance-46732.1')).status, 404, 'another holder cannot give it back')
	assert.equal((await names.queue('acceptance-46732.1', 30)).status, 409, 'and the holder keeps it')
	assert.equal((await names.unqueue('certificate-46728.1')).status, 200)
	assert.equal((await names.queue('acceptance-46732.1', 30)).status, 200)
	assert.deepEqual(names.cloudflare.records(), [], 'the queue touches no DNS')
})

test("the CI queue's turn survives a redeploy, and one nobody gives back expires with its minutes", async () => {
	const names = deployment()
	await names.queue('certificate-46728.1', 30)
	names.restart()
	let { status, body } = await names.queue('acceptance-46732.1', 30)
	assert.equal(status, 409, 'a redeploy keeps the turn')
	assert.deepEqual(body, { holder: 'certificate-46728.1', until: 30 * 60_000 })
	names.clock.ms += 30 * 60_000
	;({ status, body } = await names.queue('acceptance-46732.1', 20))
	assert.equal(status, 200, 'the expired turn is taken over')
	assert.deepEqual(body, { holder: 'acceptance-46732.1', until: 30 * 60_000 + 20 * 60_000 })
	assert.equal((await names.unqueue('certificate-46728.1')).status, 404, 'the dead holder cannot give the new one\'s turn back')
	assert.equal((await names.queue('certificate-46728.1', 30)).status, 409, 'the new holder keeps it')
})

test('a turn is {"holder": "<name>", "minutes": <n>} and giving it back is {"holder": "<name>"}', async () => {
	const names = deployment()
	const as = { Authorization: `Bearer ${TOKEN}` }
	for (const body of [
		{},
		{ holder: 'a-run' },
		{ holder: 'a-run', minutes: 30, extra: 1 },
		{ holder: 'a-run', minutes: '30' },
		{ holder: 'a-run', minutes: 0 },
		{ holder: 'a-run', minutes: 1441 },
		{ holder: '', minutes: 30 },
		{ holder: 7, minutes: 30 },
		{ holder: 'a-run', minutes: 30, service: '' },
		{ holder: 'a-run', minutes: 30, service: true },
	]) {
		const { status, body: answer } = await names.post('/queue', body, as)
		assert.equal(status, 400, JSON.stringify(body))
		assert.match(answer.error, /a turn is/)
	}
	for (const body of [{}, { holder: 'a-run', extra: 1 }, { holder: '' }, { holder: 7 }]) {
		const { status, body: answer } = await names.post('/unqueue', body, as)
		assert.equal(status, 400, JSON.stringify(body))
		assert.match(answer.error, /giving a turn back is/)
	}
	assert.equal((await names.post('/queue', { holder: 'a-run', minutes: 1440 }, as)).status, 200, 'a whole day is the longest turn')
})

test('twelve CI turns are held at once, and one more waits for the first to end', async () => {
	const names = deployment()
	const holders = ['a-1.1', 'b-2.1', ...Array.from({ length: 10 }, (_, n) => `c-${n + 3}.1`)]
	for (const holder of holders) {
		assert.equal((await names.queue(holder, 30, TOKEN, 'main')).status, 200, `${holder} holds a turn beside the others`)
	}
	const { status, body } = await names.queue('f-13.1', 30, TOKEN, 'main')
	assert.equal(status, 409, 'the thirteenth waits')
	assert.deepEqual(body, { holder: 'a-1.1', until: 30 * 60_000 }, 'for the turn that ends first')
	assert.equal((await names.unqueue('b-2.1')).status, 200)
	assert.equal((await names.queue('f-13.1', 30, TOKEN, 'main')).status, 200, 'a turn given back is the waiter\'s')
	assert.equal((await names.queue('a-1.1', 30, TOKEN, 'main')).status, 200, 'a holder renews its own turn when all are held')
})

test('a CI job that deploys another service waits until no turn is held, and none joins it', async () => {
	for (const service of [undefined, 'changed']) {
		const names = deployment()
		await names.queue('a-1.1', 30, TOKEN, 'main')
		await names.queue('b-2.1', 30, TOKEN, 'main')
		assert.equal((await names.queue('c-3.1', 30, TOKEN, service)).status, 409, 'turns are held')
		await names.unqueue('a-1.1')
		assert.equal((await names.queue('c-3.1', 30, TOKEN, service)).status, 409, 'one turn is still held')
		await names.unqueue('b-2.1')
		assert.equal((await names.queue('c-3.1', 30, TOKEN, service)).status, 200, 'none is held')
		assert.equal((await names.queue('d-4.1', 30, TOKEN, 'main')).status, 409, 'none joins it')
		assert.equal((await names.queue('e-5.1', 30)).status, 409, 'nor one that names no service')
		assert.equal((await names.unqueue('c-3.1')).status, 200)
		assert.equal((await names.queue('d-4.1', 30, TOKEN, 'main')).status, 200)
	}
})

test('a server from before the shared turns reads the storage the new one leaves and refuses a second holder', async () => {
	const names = deployment()
	await names.queue('a-1.1', 30, TOKEN, 'main')
	await names.queue('b-2.1', 40, TOKEN, 'main')
	// main's reader: one {holder, until}, a second holder refused while it holds
	const held = await names.storage.get('queue')
	assert.ok(held && held.holder !== 'c-3.1' && held.until > names.clock.ms, 'an old server refuses a second holder')
	assert.deepEqual(held, { holder: 'b-2.1', until: 40 * 60_000 }, 'naming the turn that ends last')
	await names.unqueue('a-1.1')
	await names.unqueue('b-2.1')
	assert.equal(await names.storage.get('queue'), undefined, 'none held leaves no queue')
})

test('a turn an old server wrote is held alone: a request that names its service waits', async () => {
	const names = deployment()
	await names.storage.put({ queue: { holder: 'old-1.1', until: names.clock.ms + 30 * 60_000 } })
	const { status, body } = await names.queue('a-1.1', 30, TOKEN, 'main')
	assert.equal(status, 409)
	assert.equal(body.holder, 'old-1.1')
	assert.equal((await names.unqueue('old-1.1')).status, 200)
	assert.equal((await names.queue('a-1.1', 30, TOKEN, 'main')).status, 200)
})

test('a turn given back on an old server, which knows `queue` alone, blocks nobody', async () => {
	const names = deployment()
	const minutes = (n) => names.clock.ms + n * 60_000
	const turn = { holder: 'new-1.1', until: minutes(200) }
	await names.storage.put({ turns: [turn] })
	assert.equal((await names.queue('a-1.1', 30, TOKEN, 'main')).status, 200, 'the old server deleted `queue`')

	await names.storage.put({ turns: [turn], queue: { holder: 'old-2.1', until: minutes(60) } })
	assert.equal((await names.queue('a-1.1', 30, TOKEN, 'main')).body.holder, 'old-2.1', 'the old server gave the turn on')
	assert.equal((await names.unqueue('old-2.1')).status, 200)
	assert.equal((await names.queue('a-1.1', 30, TOKEN, 'main')).status, 200)
})

test('waiters get the CI queue\'s turn in the order they asked, whoever asks first once it is given back', async () => {
	const names = deployment()
	await names.queue('a-1.1', 30, TOKEN, 'main')
	assert.equal((await names.queue('b-2.1', 30, TOKEN, 'changed')).body.holder, 'a-1.1')
	assert.equal((await names.queue('c-3.1', 30)).status, 409, 'one that names no service waits in its place too')
	const { status, body } = await names.queue('d-4.1', 30, TOKEN, 'main')
	assert.equal(status, 409, 'one that could share the turn held does not pass the two before it')
	assert.equal(body.holder, 'a-1.1')
	assert.equal((await names.queue('a-1.1', 30, TOKEN, 'main')).status, 200, 'the holder renews its turn past the waiters')

	names.restart()
	await names.unqueue('a-1.1')
	assert.deepEqual(await names.queue('d-4.1', 30, TOKEN, 'main'), { status: 409, body: { holder: 'b-2.1', until: 10 * 60_000 } }, 'the first waiter is named')
	assert.equal((await names.queue('c-3.1', 30)).status, 409)
	assert.equal((await names.queue('b-2.1', 30, TOKEN, 'changed')).status, 200)
	await names.unqueue('b-2.1')
	assert.equal((await names.queue('d-4.1', 30, TOKEN, 'main')).body.holder, 'c-3.1')
	assert.equal((await names.queue('c-3.1', 30)).status, 200)
	await names.unqueue('c-3.1')
	assert.equal((await names.queue('d-4.1', 30, TOKEN, 'main')).status, 200)
	assert.equal((await names.queue('e-5.1', 30, TOKEN, 'main')).status, 200, 'none waits: the turn is shared')
})

test('a waiter keeps its place while it asks and loses it ten minutes after it last did', async () => {
	const names = deployment()
	const minute = 60_000
	await names.queue('a-1.1', 60, TOKEN, 'main')
	await names.queue('b-2.1', 30, TOKEN, 'changed')
	await names.queue('c-3.1', 30, TOKEN, 'main')
	names.clock.ms += 9 * minute
	await names.queue('b-2.1', 30, TOKEN, 'changed')
	await names.queue('c-3.1', 30, TOKEN, 'main')
	await names.unqueue('a-1.1')
	names.clock.ms += 10 * minute - 1
	assert.equal((await names.queue('c-3.1', 30, TOKEN, 'main')).body.holder, 'b-2.1', 'it asked less than ten minutes ago')
	names.clock.ms += 1
	assert.equal((await names.queue('c-3.1', 30, TOKEN, 'main')).status, 200, 'a run that ended while it waited blocks nobody')
	assert.equal((await names.queue('b-2.1', 30, TOKEN, 'changed')).status, 409, 'and asks anew behind the turn')
})

test('a turn nobody gives back expires with its minutes, and the first waiter gets it', async () => {
	const names = deployment()
	await names.queue('dead-1.1', 5, TOKEN, 'main')
	await names.queue('b-2.1', 30, TOKEN, 'changed')
	await names.queue('c-3.1', 30, TOKEN, 'other')
	names.clock.ms += 5 * 60_000 - 1
	assert.equal((await names.queue('b-2.1', 30, TOKEN, 'changed')).body.holder, 'dead-1.1')
	names.clock.ms += 1
	assert.equal((await names.queue('c-3.1', 30, TOKEN, 'other')).body.holder, 'b-2.1')
	assert.equal((await names.queue('b-2.1', 30, TOKEN, 'changed')).status, 200)
})

test('a CI job gets its turn while the service on the deployment changes between the one that keeps places and the one before it', async () => {
	const names = deployment()
	const minute = 60_000
	await names.queue('a-1.1', 30, TOKEN, 'main')
	// The job of an older branch takes its one long turn; a newer one takes a short turn, then the long one.
	assert.equal((await names.queue('older-2.1', 200, TOKEN, 'before')).status, 409)
	assert.equal((await names.queue('newer-3.1', 30, TOKEN, 'main')).status, 409)
	await names.unqueue('a-1.1')
	assert.equal((await names.queue('older-2.1', 200, TOKEN, 'before')).status, 200, 'the older job gets its turn in its place')

	// It deploys the service of its branch, which writes `turns` and `queue` and leaves `waiting` as it was: there it
	// gives its turn back, and the newer job gets the next one.
	const given = { holder: 'newer-3.1', until: names.clock.ms + 30 * minute }
	await names.storage.put({ turns: [{ ...given, service: 'main' }], queue: given })
	assert.equal((await names.queue('last-4.1', 30, TOKEN, 'before')).body.holder, 'newer-3.1', 'the turn it got there is held here')
	assert.equal((await names.queue('newer-3.1', 200, TOKEN, 'main')).status, 200, 'and is renewed here')
	assert.equal((await names.unqueue('newer-3.1')).status, 200)
	assert.equal((await names.queue('last-4.1', 30, TOKEN, 'before')).status, 200)

	// A turn taken and given back on the service before leaves a place behind: it lapses.
	assert.equal((await names.queue('gone-5.1', 30, TOKEN, 'main')).status, 409)
	assert.equal((await names.queue('next-6.1', 30, TOKEN, 'main')).status, 409)
	await names.storage.delete(['turns', 'queue'])
	names.clock.ms += 9 * minute
	assert.equal((await names.queue('next-6.1', 30, TOKEN, 'main')).body.holder, 'gone-5.1')
	names.clock.ms += minute
	assert.equal((await names.queue('next-6.1', 30, TOKEN, 'main')).status, 200)
})

// aps/name-service/queue.sh against this service and a stand-in GitHub.
const REPO = new URL('../../', import.meta.url)
/**
 * A job's name as its workflow gives it, which is how GitHub lists it.
 *
 * @param workflow
 * @param job
 */
function jobName(workflow, job) {
	return readFileSync(new URL(`.github/workflows/${workflow}.yml`, REPO), 'utf8')
		.match(new RegExp(`^  ${job}:\\n    name: (.*)$`, 'm'))[1]
}

const VM = jobName('aps-acceptance', 'clean-machine')
const CERTIFICATE = jobName('aps-release', 'certificate')
const ACCEPTANCE = `${jobName('aps-release', 'acceptance').replace(/\$\{\{.*/, '')} / ${VM}` // the share with the same name, or all
const OF_THE = jobName('aps-release', 'acceptance').match(/format\('(.*?)'/)[1]
const SHARES = JSON.parse(readFileSync(new URL('.github/workflows/aps-release.yml', REPO), 'utf8').match(/share: .*?'(\["acceptance".*?\])'/)[1]).slice(1)
SHARES.push(readFileSync(new URL('.github/workflows/aps-release.yml', REPO), 'utf8').match(/\n {6}share: ([\w-]+)\n/)[1]) // the machine of a job of its own
const shareName = (share) => `Clean-machine acceptance${OF_THE.replace('{0}', share)} / ${VM}`
const RESTORE = `${jobName('aps-release', 'acceptance-restore')} / ${VM}`
const OLDER = `${jobName('aps-release', 'acceptance-restore-older')} / ${VM}`
const [UBUNTU, KEPT, UNINSTALL] = [...jobName('aps-release', 'acceptance-uninstall').matchAll(/'(\w+ .*?)'/g)].map(([, how]) => `Clean-machine uninstall ${how} / ${VM}`)
/**
 * @param run
 * @param attempt
 */
function jobsPath(run, attempt) {
	return `/repos/APS-Conecta/gestion-aio/actions/runs/${run}/attempts/${attempt}/jobs?per_page=100`
}
const says = (...jobs) => ({ status: 200, body: JSON.stringify({ jobs: jobs.map(([name, status]) => ({ name, status })) }) })
const LOST = says([ACCEPTANCE, 'in_progress'], [RESTORE, 'completed'])
const TOOLS = {
	curl: 'PATH="$REAL_PATH"; exec curl "${@/https:\\/\\/gestion-nombres-ci.apsconecta.workers.dev/$LOCAL}"',
	gh: '[ "$1" = api ] && exec curl -sS --fail-with-body "$LOCAL/github/$2"',
	sleep: 'kill "$PPID"', // the waiter would wait a minute: its request ends here
}

/**
 * The queue of `names` as queue.sh reaches it, with GitHub's answer per path from `github`, asynchronous or not.
 *
 * @param t
 * @param names
 * @param github
 */
async function runner(t, names, github) {
	const asked = []
	const given = []
	const server = createServer(async (request, response) => {
		if (request.url.startsWith('/github/')) {
			const path = request.url.slice('/github'.length)
			asked.push(path)
			const { status, body } = await github(path) ?? { status: 404, body: '{"message":"Not Found"}' }
			response.writeHead(status).end(body)
			return
		}
		const body = Buffer.concat(await request.toArray()).toString()
		const answer = await names.post(request.url, body, { Authorization: request.headers.authorization })
		if (request.url === '/unqueue') {
			given.push([JSON.parse(body).holder, answer.status])
		}
		response.writeHead(answer.status).end(JSON.stringify(answer.body))
	})
	await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve))
	const tools = mkdtempSync(join(tmpdir(), 'queue-'))
	t.after(() => {
		server.close()
		rmSync(tools, { recursive: true })
	})
	for (const [tool, body] of Object.entries(TOOLS)) {
		writeFileSync(join(tools, tool), `#!/usr/bin/env bash\n${body}\n`)
		chmodSync(join(tools, tool), 0o755)
	}
	/**
	 * What one request for a turn ends in: 'turn', or 'waits' when the job would ask again a minute later.
	 *
	 * @param name
	 * @param run
	 */
	const take = (name, run) => new Promise((resolve, reject) => {
		const { PATH } = process.env
		const LOCAL = `http://127.0.0.1:${server.address().port}`
		const child = spawn('aps/name-service/queue.sh', ['take', name, '30'], {
			cwd: REPO,
			timeout: 20_000,
			killSignal: 'SIGKILL', // one that never waits asks forever
			env: { PATH: `${tools}:${PATH}`, REAL_PATH: PATH, LOCAL, CLOUDFLARE_API_TOKEN: TOKEN, GITHUB_REPOSITORY: 'APS-Conecta/gestion-aio', GITHUB_RUN_ID: String(run), GITHUB_RUN_ATTEMPT: '1' },
		})
		let output = ''
		for (const stream of [child.stdout, child.stderr]) {
			stream.on('data', (data) => {
				output += data
			})
		}
		child.on('error', reject)
		child.on('close', (code, signal) => code === 0 || signal === 'SIGTERM' ? resolve(code === 0 ? 'turn' : 'waits') : reject(new Error(output)))
	})
	return { take, asked, given }
}

test('a waiter gives back the turn of a job that GitHub says has ended, and gets its own at once', async (t) => {
	for (const [name, answer] of [
		['certificate', says([ACCEPTANCE, 'in_progress'], [CERTIFICATE, 'completed'])],
		['acceptance', says([RESTORE, 'in_progress'], [ACCEPTANCE, 'completed'])],
		...SHARES.map((share) => [share, says([ACCEPTANCE, 'in_progress'], [shareName(share), 'completed'])]),
		['restore', LOST],
		['restore-older', says([RESTORE, 'in_progress'], [OLDER, 'completed'])],
		['uninstall', says([UBUNTU, 'in_progress'], [UNINSTALL, 'completed'])],
		['uninstall-ubuntu', says([UNINSTALL, 'in_progress'], [UBUNTU, 'completed'])],
		['uninstall-restore', says([UNINSTALL, 'in_progress'], [KEPT, 'completed'])],
		['restore', says([VM, 'completed'])], // a run dispatched on its own
		['restore', says([ACCEPTANCE, 'completed'], [RESTORE, 'completed'])], // the whole attempt ended
	]) {
		const names = deployment()
		await names.queue(`${name}-51-2`, 200, TOKEN, 'before')
		const { take, asked, given } = await runner(t, names, (path) => path === jobsPath(51, 2) ? answer : undefined)
		assert.equal(await take('certificate', 60), 'turn', `${name}: ${answer.body}`)
		assert.deepEqual(asked, [jobsPath(51, 2)])
		assert.deepEqual(given, [[`${name}-51-2`, 200]])
	}
})

test('a waiter leaves the turn alone while its job runs or GitHub does not say that it ended', async (t) => {
	const ended = says([CERTIFICATE, 'completed'], [ACCEPTANCE, 'completed'], [RESTORE, 'completed'], [VM, 'completed'])
	for (const [holder, answer] of [
		['restore-51-2', says([ACCEPTANCE, 'completed'], [CERTIFICATE, 'completed'], [RESTORE, 'in_progress'])],
		['restore-51-2', says([ACCEPTANCE, 'completed'], [RESTORE, 'queued'])],
		['restore-51-2', says([OLDER, 'completed'], [RESTORE, 'in_progress'])],
		['restore-51-2', says([ACCEPTANCE, 'completed'], [CERTIFICATE, 'completed'])], // nothing about the job
		['restore-51-2', { status: 200, body: '{"jobs":[]}' }],
		['restore-51-2', { status: 200, body: '' }],
		['restore-51-2', { status: 200, body: '<html>' }],
		['restore-51-2', { ...ended, status: 403 }],
		['restore-51-2', { ...ended, status: 502 }],
		['restore-51-2', undefined], // attempt 1 of the run ended, and of this one GitHub knows nothing
		['certificate-51.2', ended],
		['restore-51', ended],
		['other-51-2', ended],
		['a restore-51-2', ended],
	]) {
		const names = deployment()
		await names.queue(holder, 200, TOKEN, 'before')
		const { take, asked, given } = await runner(t, names, (path) => path === jobsPath(51, 1) ? ended : answer)
		assert.equal(await take('certificate', 60), 'waits', `${holder}: ${answer?.body}`)
		assert.deepEqual(asked, holder === 'restore-51-2' ? [jobsPath(51, 2)] : [], 'GitHub is asked about a name that can be read')
		assert.deepEqual(given, [], 'no turn is given back')
		assert.equal((await names.queue('later-70-1', 30)).body.holder, holder, 'and it is still held')
	}
})

test('the turn a waiter gives back goes to the one that has waited longest', async (t) => {
	const names = deployment()
	await names.queue('restore-51-2', 200, TOKEN, 'before')
	await names.queue('acceptance-60-1', 30, TOKEN, 'main')
	const { take, given } = await runner(t, names, (path) => ({ [jobsPath(51, 2)]: LOST, [jobsPath(60, 1)]: says([VM, 'queued']) })[path])
	assert.equal(await take('certificate', 61), 'waits', 'the one that gave it back asked later')
	assert.deepEqual(given, [['restore-51-2', 200]])
	assert.equal(await take('acceptance', 60), 'turn')
})

test('a waiter behind the place of a job that has ended waits for the place to lapse', async (t) => {
	const names = deployment()
	await names.queue('a-1.1', 30, TOKEN, 'main')
	await names.queue('restore-51-2', 200, TOKEN, 'before')
	await names.unqueue('a-1.1')
	const { take, given } = await runner(t, names, () => LOST)
	assert.equal(await take('certificate', 60), 'waits')
	assert.deepEqual(given, [['restore-51-2', 404]], 'it holds no turn to give back')
})

test('of two waiters that see the same ended job at once, one gives its turn back and the first in line gets it', async (t) => {
	const names = deployment()
	await names.queue('restore-51-2', 200, TOKEN, 'before')
	await names.queue('acceptance-60-1', 30, TOKEN, 'main')
	let both
	const seen = new Promise((resolve) => {
		both = resolve
	})
	let waiters = 0
	const { take, given } = await runner(t, names, async (path) => {
		if (path !== jobsPath(51, 2)) {
			return says([VM, 'queued'])
		}
		if (++waiters === 2) {
			both()
		}
		await seen
		return LOST
	})
	const [first, second] = await Promise.all([take('acceptance', 60), take('certificate', 61)])
	assert.deepEqual(given.sort(), [['restore-51-2', 200], ['restore-51-2', 404]], 'the other one changes nothing')
	assert.equal(second, 'waits', 'the later waiter does not pass the first')
	assert.equal(first === 'turn' ? first : await take('acceptance', 60), 'turn', 'at its next request at the latest')
	assert.equal((await names.queue('later-70-1', 30)).body.holder, 'acceptance-60-1')
})
