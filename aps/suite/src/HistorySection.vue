<!--
  - SPDX-FileCopyrightText: 2026 APS Conecta
  - SPDX-License-Identifier: AGPL-3.0-or-later
-->
<!-- The place's history: the updates with their results and every change made here (lib/History.php). -->
<template>
	<NcSettingsSection name="Historial" description="Las actualizaciones de la suite y los últimos cambios hechos en esta página.">
		<NcNoteCard v-if="error" type="error" text="No se pudo leer el historial. Recarga la página en unos minutos." />
		<p v-else-if="lines?.length === 0">
			Todavía no hay actualizaciones ni cambios.
		</p>
		<ul v-else>
			<li v-for="(line, i) in lines" :key="i" class="line">
				{{ line.what }}
				<div class="when">
					{{ line.when }} · {{ line.who }}
				</div>
			</li>
		</ul>
	</NcSettingsSection>
</template>

<script>
import NcNoteCard from '@nextcloud/vue/components/NcNoteCard'
import NcSettingsSection from '@nextcloud/vue/components/NcSettingsSection'
import { ask } from './api.js'

export default {
	name: 'HistorySection',
	components: { NcNoteCard, NcSettingsSection },
	expose: ['load'],
	data() {
		return { lines: null, error: false, asked: 0 }
	},

	mounted() {
		this.load()
	},

	methods: {
		async load() {
			const asked = ++this.asked
			const lines = await ask('GET', 'history').catch(() => null)
			// A change made meanwhile asked again: only the last answer counts.
			if (asked === this.asked) {
				this.lines = lines
				this.error = lines === null
			}
		},
	},
}
</script>

<style scoped>
.line {
	padding-block: calc(2 * var(--default-grid-baseline));
	border-block-end: 1px solid var(--color-border);
	overflow-wrap: anywhere;
}

.when {
	color: var(--color-text-maxcontrast);
}
</style>
