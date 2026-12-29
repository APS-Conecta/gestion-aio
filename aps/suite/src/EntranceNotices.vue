<!--
  - SPDX-FileCopyrightText: 2026 APS Conecta
  - SPDX-License-Identifier: AGPL-3.0-or-later
-->
<!-- The Entrance, only when there is something to say of it: who shares the server's ports, and a failure since this
  administrator's last visit (lib/Controller/EntranceController.php). -->
<template>
	<div class="notices">
		<NcNoteCard v-if="stopped" type="warning" :text="stopped" />
		<NcNoteCard v-if="shares" type="info" :text="shares" />
	</div>
</template>

<script>
import NcNoteCard from '@nextcloud/vue/components/NcNoteCard'
import { ask } from './api.js'

export default {
	name: 'EntranceNotices',
	components: { NcNoteCard },
	data() {
		return { stopped: null, shares: null }
	},

	async mounted() {
		const { stopped, shares } = await ask('GET', 'entrance').catch(() => ({}))
		this.stopped = stopped
		this.shares = shares
	},
}
</script>

<style scoped>
.notices {
	max-width: 900px;
	padding-inline: calc(7 * var(--default-grid-baseline));
}
</style>
