<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later
// The job classes AIO's cron runs, cron.php's job class list: every class in Nextcloud's job list but TaskProcessing's
// SynchronousBackgroundJob, which claims a scheduled task of each synchronous provider, a Model task among them, while
// AIO's own worker runs another, so two of the Model's requests reached Ollama at once (#258). The suite's two
// TaskProcessing workers take every task as it is scheduled. The image's /cron.sh passes them to each cron.php run.

require '/var/www/html/lib/base.php';

$query = \OCP\Server::get(\OCP\IDBConnection::class)->getQueryBuilder();
$synchronous = $query->createNamedParameter(\OC\TaskProcessing\SynchronousBackgroundJob::class);
$query->selectDistinct('class')->from('jobs')->where($query->expr()->neq('class', $synchronous));
echo implode(' ', $query->executeQuery()->fetchFirstColumn());
