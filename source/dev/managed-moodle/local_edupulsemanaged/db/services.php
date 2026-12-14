<?php
defined('MOODLE_INTERNAL') || die();

$functions = [
    'local_edupulsemanaged_get_grade_items_v1' => [
        'classname' => '\\local_edupulsemanaged\\external\\get_grade_items',
        'description' => 'Read gradebook facts for one active course enrolment without recalculating grades.',
        'type' => 'read',
        'ajax' => false,
        'capabilities' => 'local/edupulsemanaged:readgrades',
    ],
    'local_edupulsemanaged_get_academic_evidence_v2' => [
        'classname' => '\\local_edupulsemanaged\\external\\get_academic_evidence',
        'description' => 'Read bounded academic metadata for an approved active course participant.',
        'type' => 'read',
        'ajax' => false,
        'capabilities' => 'local/edupulsemanaged:readacademicevidence',
    ],
];
