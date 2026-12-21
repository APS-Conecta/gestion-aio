<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later
// The job classes AIO's cron runs, cron.php's job class list: every class in Nextcloud's job list but TaskProcessing's
// SynchronousBackgroundJob, which claims a scheduled task of each synchronous provider, a Model task among them, while
// AIO's own worker runs another, so two of the Model's requests reached Ollama at once (#258). The suite's two
// TaskProcessing workers take every task as it is scheduled. A list lifts cron.php's maintenance window, so outside the
// window, as CronService reads it, the list holds the classes of time-sensitive jobs alone. The image's /cron.sh passes
// them to each cron.php run; an error goes to stderr, so a failed run leaves cron.php to run every job.

use OCP\BackgroundJob\IJob;
use OCP\DB\QueryBuilder\IQueryBuilder;

ini_set('display_errors', 'stderr');
require '/var/www/html/lib/base.php';

$start = \OCP\Server::get(\OCP\IConfig::class)->getSystemValueInt('maintenance_window_start', 100);
$hour = (int)gmdate('G');
$window = $start > 23
	|| ($start <= 20 ? $hour >= $start && $hour <= $start + 4 : $hour >= $start || $hour <= $start - 20);
$query = \OCP\Server::get(\OCP\IDBConnection::class)->getQueryBuilder();
$synchronous = $query->createNamedParameter(\OC\TaskProcessing\SynchronousBackgroundJob::class);
$query->selectDistinct('class')->from('jobs')->where($query->expr()->neq('class', $synchronous));
if (!$window) {
	$sensitive = $query->createNamedParameter(IJob::TIME_SENSITIVE, IQueryBuilder::PARAM_INT);
	$query->andWhere($query->expr()->eq('time_sensitive', $sensitive));
}
echo implode(' ', $query->executeQuery()->fetchFirstColumn());
