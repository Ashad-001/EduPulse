<?php
defined('MOODLE_INTERNAL') || die();

$capabilities = [
    'local/edupulsemanaged:readgrades' => [
        'riskbitmask' => RISK_PERSONAL,
        'captype' => 'read',
        'contextlevel' => CONTEXT_COURSE,
        'archetypes' => [],
    ],
    'local/edupulsemanaged:readacademicevidence' => [
        'riskbitmask' => RISK_PERSONAL,
        'captype' => 'read',
        'contextlevel' => CONTEXT_MODULE,
        'archetypes' => [],
    ],
];
