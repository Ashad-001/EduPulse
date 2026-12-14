<?php
namespace local_edupulsemanaged\external;

use core_external\external_api;
use core_external\external_function_parameters;
use core_external\external_multiple_structure;
use core_external\external_single_structure;
use core_external\external_value;
use core_external\external_warnings;

defined('MOODLE_INTERNAL') || die();

final class get_academic_evidence extends external_api {
    private const COMPONENT = 'local_edupulsemanaged';
    private const CAPABILITY = 'local/edupulsemanaged:readacademicevidence';
    private const MAX_ITEMS = 100;
    private const MAX_ATTEMPTS = 20;

    public static function execute_parameters(): external_function_parameters {
        return new external_function_parameters([
            'courseid' => new external_value(PARAM_INT, 'Approved course ID or zero for identity'),
            'userid' => new external_value(PARAM_INT, 'Approved course learner ID or zero for identity'),
            'version' => new external_value(PARAM_INT, 'Evidence contract version', VALUE_DEFAULT, 2),
        ]);
    }

    public static function execute(int $courseid, int $userid, int $version = 2): array {
        global $CFG, $DB, $USER;
        ['courseid' => $courseid, 'userid' => $userid, 'version' => $version] =
            self::validate_parameters(self::execute_parameters(), compact('courseid', 'userid', 'version'));
        if (!in_array($version, [2, 3], true)) {
            throw new \invalid_parameter_exception('Unsupported academic evidence version.');
        }
        $installation = self::verify_reader();
        $observed = time();
        if ($courseid === 0 && $userid === 0) {
            return self::response($installation, 0, 0, 0, $observed, 'partial', [], $version);
        }
        if ($courseid <= SITEID || $userid < 1 || $userid === (int)$USER->id) {
            self::deny();
        }
        $moduleids = self::scope($courseid);
        $course = get_course($courseid);
        $context = \context_course::instance($courseid);
        self::validate_context($context);
        require_capability(self::CAPABILITY, $context);
        require_once($CFG->dirroot . '/group/lib.php');
        require_once($CFG->libdir . '/gradelib.php');
        if (!$course->visible || !is_enrolled($context, $USER, self::CAPABILITY, true)
                || !is_enrolled($context, $userid, 'moodle/grade:view', true)
                || !groups_user_groups_visible($course, $userid)
                || !$DB->record_exists('user', ['id' => $userid, 'deleted' => 0, 'suspended' => 0])) {
            self::deny();
        }

        // These reads have their own observation boundary. No course-wide transaction or history is asserted.
        $provider = get_fast_modinfo($course, $USER->id);
        $learner = get_fast_modinfo($course, $userid);
        $gradeitems = $DB->get_records('grade_items', ['courseid' => $courseid], 'id',
            'id,categoryid,itemtype,itemmodule,iteminstance,itemnumber,gradetype,scaleid,outcomeid,grademin,grademax,' .
            'hidden,needsupdate,calculation,aggregationcoef', 0, self::MAX_ITEMS + 1);
        if (count($gradeitems) > self::MAX_ITEMS) {
            throw new \invalid_parameter_exception('The course gradebook exceeds the evidence limit.');
        }
        $native = $version === 3 ? self::learner_grade_report($course, $context, $userid) : [];
        $items = [];
        foreach ($moduleids as $cmid) {
            $cm = $provider->get_cms()[$cmid] ?? null;
            if (!$cm || (int)$cm->course !== $courseid || !in_array($cm->modname, ['assign', 'quiz'], true)
                    || !groups_user_groups_visible($course, $userid, $cm)) {
                self::deny();
            }
            $modulecontext = \context_module::instance($cmid);
            self::validate_context($modulecontext);
            require_capability(self::CAPABILITY, $modulecontext);
            $qualified = array_values(array_filter($gradeitems, static function ($item) use ($cm) {
                return $item->itemtype === 'mod' && $item->itemmodule === $cm->modname
                    && (int)$item->iteminstance === (int)$cm->instance;
            }));
            if (count($qualified) !== 1 || (int)$qualified[0]->itemnumber !== 0) {
                // No authority can be established for this exact activity-grade item relationship.
                continue;
            }
            $gradeitem = $qualified[0];
            $grade = $DB->get_record('grade_grades', ['itemid' => $gradeitem->id, 'userid' => $userid],
                'id,finalgrade,hidden,timemodified,excluded,overridden');
            $learnermodule = $learner->get_cms()[$cmid] ?? null;
            $learnervisible = $learnermodule && $learnermodule->uservisible;
            $item = self::metadata($course, $cm, $modulecontext, $learnervisible,
                $gradeitem, $grade ?: null, $userid, $observed);
            $row = $native[(int)$gradeitem->id] ?? null;
            if ($row && $cm->modname === 'assign' && $item['grade_state'] === 'visible'
                    && $item['grading_scope'] === 'individual' && empty($grade->overridden) && empty($grade->excluded)
                    && empty($gradeitem->calculation) && $item['grade_modified_at']
                    && !$gradeitem->hidden && !$grade->hidden && empty($learnermodule->availability)
                    && !$DB->record_exists_select('assign', 'id = ? AND (markingworkflow <> 0 OR blindmarking <> 0)',
                        [$cm->instance])
                    && has_capability('mod/assign:view', $modulecontext, $userid, false)
                    && isset($row['graderaw'], $row['grademax'], $row['grademin'])
                    && empty($row['gradeishidden']) && empty($row['gradehiddenbydate'])
                    && empty($row['gradeneedsupdate']) && is_numeric($row['graderaw'])
                    && (float)$row['graderaw'] === (float)$grade->finalgrade
                    && (float)$row['grademax'] === (float)$gradeitem->grademax
                    && (float)$row['grademin'] === 0.0) {
                $item['visibility'] = 'visible';
                $item['proof_score'] = (string)$grade->finalgrade;
                $item['proof_maximum'] = (string)$gradeitem->grademax;
            }
            $items[] = $item;
        }

        $complete = count($items) === count($moduleids);
        $weights = $complete ? self::weights($courseid, $userid, $gradeitems, $items) : [];
        foreach ($items as &$item) {
            $item['weight'] = $weights[$item['grade_item_id']] ?? null;
        }
        unset($item);
        return self::response($installation, $courseid, $context->id, $userid, $observed,
            $complete ? 'complete' : 'partial', $items, $version);
    }

    private static function learner_grade_report(\stdClass $course, \context_course $context, int $userid): array {
        global $CFG;
        require_once($CFG->dirroot . '/grade/report/user/lib.php');
        if (!$course->showgrades || !has_capability('gradereport/user:view', $context, $userid, false)
                || has_capability('moodle/grade:viewhidden', $context, $userid, false)) {
            return [];
        }
        $report = new \gradereport_user\report\user((int)$course->id, null, $context, $userid, true);
        if (!$report->showgrade || !$report->fill_table()) {
            return [];
        }
        return array_column($report->gradeitemsdata, null, 'id');
    }

    private static function deny(): never {
        throw new \moodle_exception('nopermissions', 'error', '', self::CAPABILITY);
    }

    private static function verify_reader(): string {
        global $DB, $USER;
        $reader = get_config(self::COMPONENT, 'readeruserid');
        $installation = get_config(self::COMPONENT, 'installationid');
        if (!is_string($reader) || !preg_match('/\A[1-9][0-9]{0,14}\z/', $reader)
                || (int)$reader !== (int)$USER->id || is_siteadmin($USER)
                || !$DB->record_exists('user', ['id' => $USER->id, 'deleted' => 0, 'suspended' => 0, 'confirmed' => 1])
                || !is_string($installation)
                || !preg_match('/\A[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}\z/', $installation)) {
            self::deny();
        }
        return $installation;
    }

    private static function scope(int $courseid): array {
        $raw = get_config(self::COMPONENT, 'scopejson');
        $scope = is_string($raw) && strlen($raw) <= 32768 ? json_decode($raw, false, 4) : null;
        $modules = is_object($scope) ? ($scope->{(string)$courseid} ?? null) : null;
        if (!is_array($modules) || !$modules || count($modules) > self::MAX_ITEMS
                || array_filter($modules, static fn($id) => !is_int($id) || $id <= 0)
                || count($modules) !== count(array_unique($modules))) {
            self::deny();
        }
        sort($modules, SORT_NUMERIC);
        return $modules;
    }

    private static function metadata(\stdClass $course, \cm_info $cm, \context_module $context,
            bool $learnervisible, \stdClass $gradeitem, ?\stdClass $grade, int $userid, int $observed): array {
        global $DB;
        // Gradebook visibility is one source fact. Activity review policy remains separate.
        $hidden = !$course->showgrades || !$learnervisible
            || self::hidden((int)$gradeitem->hidden, $observed)
            || ($grade && self::hidden((int)$grade->hidden, $observed));
        $supported = (int)$gradeitem->gradetype === GRADE_TYPE_VALUE && !$gradeitem->scaleid
            && !$gradeitem->outcomeid && (float)$gradeitem->grademin === 0.0 && (float)$gradeitem->grademax > 0;
        $state = $hidden ? 'hidden' : 'unknown';
        if (!$hidden && $supported && !$gradeitem->needsupdate) {
            if ($grade === null || $grade->finalgrade === null) {
                $state = 'ungraded';
            } elseif (is_numeric($grade->finalgrade) && is_finite((float)$grade->finalgrade)
                    && (float)$grade->finalgrade >= 0 && (float)$grade->finalgrade <= (float)$gradeitem->grademax) {
                $state = 'visible';
            }
        }
        $timing = [
            'attempt_id' => null, 'attempt_number' => null, 'submission_state' => 'unknown',
            'submitted_at' => null, 'due_at' => null, 'deadline_basis' => 'unknown', 'obligation' => 'unknown',
            'coverage' => 'partial', 'grading_scope' => 'unknown', 'assessed_at' => null,
        ];
        if ($learnervisible) {
            $facts = $cm->modname === 'assign'
                ? self::assignment($cm, $context, $userid, $observed, $supported, $grade)
                : self::quiz($cm, $context, $userid, $observed, $supported, $grade);
            $timing = $facts + $timing;
            if (!empty($facts['withheld'])) {
                $state = 'hidden';
                $hidden = true;
            }
            unset($timing['withheld']);
        }
        return [
            'module_id' => (int)$cm->id, 'activity_id' => (int)$cm->instance, 'type' => $cm->modname,
            'grade_item_id' => (int)$gradeitem->id,
            'grade_row_id' => !$hidden && $grade ? (int)$grade->id : null,
            'grade_modified_at' => !$hidden && $grade && $grade->timemodified ? (int)$grade->timemodified : null,
            'grade_state' => $state, 'learner_visible' => $learnervisible,
            // An explicit hide is sufficient here. Visible shadow status remains unknown pending learner-view equivalence.
            'visibility' => $hidden ? 'hidden' : 'unknown', 'weight' => null,
        ] + $timing;
    }

    private static function hidden(int $flag, int $observed): bool {
        return $flag === 1 || $flag > $observed;
    }

    private static function assignment(\cm_info $cm, \context_module $context, int $userid, int $observed,
            bool $supported, ?\stdClass $grade): array {
        global $CFG, $DB;
        require_once($CFG->dirroot . '/mod/assign/locallib.php');
        $assign = new \assign($context, $cm, get_course($cm->course));
        $instance = $assign->get_instance($userid);
        $baseline = (int)$assign->get_default_instance()->duedate;
        $group = (bool)$instance->teamsubmission;
        $flags = $assign->get_user_flags($userid, false);
        // Anonymous assessments and currently unreleased workflow marks remain hidden.
        $withheld = (!empty($instance->blindmarking) && empty($instance->revealidentities))
            || (!empty($instance->markingworkflow) && ($flags->workflowstate ?? '') !== ASSIGN_MARKING_WORKFLOW_STATE_RELEASED);
        $facts = ['grading_scope' => $group ? 'group' : 'individual', 'withheld' => $withheld];
        if ($group || (!empty($instance->blindmarking) && empty($instance->revealidentities))) {
            return $facts;
        }
        $assign->update_effective_access($userid);
        $effective = $assign->get_instance($userid);
        $due = (int)$effective->duedate;
        $basis = $due !== $baseline ? 'override' : 'activity';
        if ((int)($flags->extensionduedate ?? 0) > $due) {
            $due = (int)$flags->extensionduedate;
            $basis = 'extension';
        }
        if ($due > 0) {
            $facts += ['due_at' => $due, 'deadline_basis' => $basis];
        }

        $attempts = $DB->get_records('assign_submission',
            ['assignment' => $cm->instance, 'userid' => $userid, 'groupid' => 0], 'attemptnumber DESC, id DESC',
            'id,attemptnumber,status,latest', 0, self::MAX_ATTEMPTS + 1);
        if (count($attempts) > self::MAX_ATTEMPTS) {
            return $facts;
        }
        $required = $supported && !($grade->excluded ?? false) && empty($effective->nosubmissions)
            && (int)$effective->allowsubmissionsfromdate <= $observed
            && (!$due || (int)$effective->allowsubmissionsfromdate <= $due)
            && has_capability('mod/assign:submit', $context, $userid, false);
        if ($required) {
            $facts['obligation'] = 'required';
        }
        if (!$attempts && $required && $due > $observed) {
            return $facts + ['submission_state' => 'not_submitted', 'coverage' => 'complete'];
        }
        $latest = reset($attempts);
        if (!$latest || !$latest->latest || count(array_filter($attempts, static fn($entry) => $entry->latest)) !== 1) {
            return $facts;
        }
        $state = match ($latest->status) {
            ASSIGN_SUBMISSION_STATUS_SUBMITTED => 'submitted',
            ASSIGN_SUBMISSION_STATUS_DRAFT => 'draft',
            ASSIGN_SUBMISSION_STATUS_REOPENED => 'reopened',
            ASSIGN_SUBMISSION_STATUS_NEW => $required && $due > 0 && $observed > $due
                && empty($flags->locked) && count($attempts) === 1 && (int)$latest->attemptnumber === 0
                ? 'not_submitted' : 'unknown',
            default => 'unknown',
        };
        $facts += [
            'attempt_id' => (int)$latest->id, 'attempt_number' => (int)$latest->attemptnumber + 1,
            'submission_state' => $state, 'coverage' => $state === 'unknown' ? 'partial' : 'complete',
        ];
        if ($state === 'submitted' && !empty($effective->submissiondrafts)) {
            $time = self::assignment_submission_time((int)$latest->id, $context->id, $userid, $observed);
            if ($time !== null) {
                $facts['submitted_at'] = $time;
                $facts['assessed_at'] = $time;
            }
        }
        return $facts;
    }

    private static function assignment_submission_time(int $submissionid, int $contextid, int $userid, int $observed): ?int {
        global $DB;
        $stores = explode(',', (string)get_config('tool_log', 'enabled_stores'));
        if (!in_array('logstore_standard', $stores, true)) {
            return null;
        }
        // Only a single native submission event from this learner proves the exact transition.
        // Copies, duplicate transitions, missing logs and staff acting for the learner abstain.
        $events = $DB->get_records('logstore_standard_log', [
            'eventname' => '\\mod_assign\\event\\assessable_submitted', 'objecttable' => 'assign_submission',
            'contextid' => $contextid, 'objectid' => $submissionid, 'userid' => $userid,
        ], 'id', 'id,timecreated,realuserid', 0, 2);
        $event = reset($events);
        return count($events) === 1 && !$event->realuserid
            && (int)$event->timecreated > 0 && (int)$event->timecreated <= $observed ? (int)$event->timecreated : null;
    }

    private static function quiz(\cm_info $cm, \context_module $context, int $userid, int $observed,
            bool $supported, ?\stdClass $grade): array {
        global $CFG, $DB;
        require_once($CFG->dirroot . '/mod/quiz/lib.php');
        $instance = $DB->get_record('quiz', ['id' => $cm->instance, 'course' => $cm->course], '*', MUST_EXIST);
        $baseline = (int)$instance->timeclose;
        $effective = quiz_update_effective_access($instance, $userid);
        $due = (int)$effective->timeclose;
        $facts = ['grading_scope' => 'individual'];
        if ($due > 0) {
            $facts += ['due_at' => $due, 'deadline_basis' => $due === $baseline ? 'activity' : 'override'];
        }
        if ($supported && !($grade->excluded ?? false) && has_capability('mod/quiz:attempt', $context, $userid, false)) {
            $facts['obligation'] = 'required';
        }
        $attempts = $DB->get_records('quiz_attempts',
            ['quiz' => $cm->instance, 'userid' => $userid, 'preview' => 0], 'attempt DESC, id DESC',
            'id,attempt,state,timefinish', 0, self::MAX_ATTEMPTS + 1);
        if (!$attempts && ($facts['obligation'] ?? null) === 'required' && $due > $observed) {
            return $facts + ['submission_state' => 'not_submitted', 'coverage' => 'complete'];
        }
        if (count($attempts) !== 1) {
            // Best/last/average grading with multiple attempts needs an exact attribution contract.
            return $facts;
        }
        $attempt = reset($attempts);
        $facts += ['attempt_id' => (int)$attempt->id, 'attempt_number' => (int)$attempt->attempt];
        if ($attempt->state === 'finished' && (int)$attempt->timefinish > 0 && (int)$attempt->timefinish <= $observed) {
            // Moodle may finish an attempt automatically. Completion establishes chronology, while a
            // learner submission timestamp requires separate authority and is intentionally withheld.
            $facts += ['submission_state' => 'submitted', 'assessed_at' => (int)$attempt->timefinish,
                'coverage' => 'complete'];
        } elseif ($attempt->state === 'inprogress') {
            $facts['submission_state'] = 'draft';
        }
        return $facts;
    }

    private static function weights(int $courseid, int $userid, array $gradeitems, array $items): array {
        global $DB;
        $categories = $DB->get_records('grade_categories', ['courseid' => $courseid], 'id', '*', 0, 2);
        $category = reset($categories);
        if (count($categories) !== 1 || $category->parent !== null
                || (int)$category->aggregation !== GRADE_AGGREGATE_WEIGHTED_MEAN
                || $category->droplow || $category->keephigh || $category->aggregateonlygraded) {
            return [];
        }
        $expected = array_column($items, null, 'grade_item_id');
        $weights = [];
        $total = 0;
        foreach ($gradeitems as $gradeitem) {
            if ($gradeitem->itemtype === 'course' && (int)$gradeitem->iteminstance === (int)$category->id
                    && !$gradeitem->calculation) {
                continue;
            }
            $item = $expected[$gradeitem->id] ?? null;
            if (!$item || $item['obligation'] !== 'required' || $item['grading_scope'] !== 'individual'
                    || $item['grade_state'] === 'hidden' || $item['grade_state'] === 'unknown'
                    || $gradeitem->calculation || (int)$gradeitem->categoryid !== (int)$category->id
                    || $DB->record_exists_select('grade_grades', 'itemid = ? AND userid = ? AND excluded <> 0',
                        [$gradeitem->id, $userid])) {
                return [];
            }
            // Read decimal coefficients as scaled integers. Reject totals that only appear 100 after rounding.
            $coefficient = (string)$gradeitem->aggregationcoef;
            if (!preg_match('/\A([0-9]{1,3})(?:\.([0-9]{1,5}))?\z/', $coefficient, $parts)) {
                return [];
            }
            $weight = (int)$parts[1] * 100000 + (int)str_pad($parts[2] ?? '', 5, '0');
            $total += $weight;
            $weights[$gradeitem->id] = sprintf('%d.%05d', intdiv($weight, 100000), $weight % 100000);
        }
        return count($weights) === count($expected) && $total === 10000000 ? $weights : [];
    }

    private static function response(string $installation, int $courseid, int $contextid, int $userid,
            int $observed, string $coverage, array $items, int $version): array {
        return [
            'version' => $version, 'installation_id' => $installation, 'course_id' => $courseid, 'context_id' => $contextid,
            'user_id' => $userid, 'observed_at' => $observed, 'coverage' => $coverage, 'items' => $items, 'warnings' => [],
        ];
    }

    public static function execute_returns(): external_single_structure {
        $integer = static fn() => new external_value(PARAM_INT, 'Identifier or epoch seconds');
        $nullableint = static fn() => new external_value(PARAM_INT, 'Verified identifier or epoch seconds',
            VALUE_REQUIRED, null, NULL_ALLOWED);
        $state = static fn() => new external_value(PARAM_ALPHAEXT, 'Evidence state');
        return new external_single_structure([
            'version' => $integer(), 'installation_id' => new external_value(PARAM_RAW, 'Pinned installation UUID'),
            'course_id' => $integer(), 'context_id' => $integer(), 'user_id' => $integer(), 'observed_at' => $integer(),
            'coverage' => $state(), 'warnings' => new external_warnings(),
            'items' => new external_multiple_structure(new external_single_structure([
                'module_id' => $integer(), 'activity_id' => $integer(), 'type' => $state(),
                'grade_item_id' => $integer(), 'grade_row_id' => $nullableint(), 'grade_modified_at' => $nullableint(),
                'grade_state' => $state(), 'attempt_id' => $nullableint(), 'attempt_number' => $nullableint(),
                'submission_state' => $state(), 'submitted_at' => $nullableint(), 'due_at' => $nullableint(),
                'deadline_basis' => $state(), 'obligation' => $state(), 'coverage' => $state(), 'grading_scope' => $state(),
                'assessed_at' => $nullableint(), 'visibility' => $state(),
                'learner_visible' => new external_value(PARAM_BOOL, 'Moodle learner-context activity visibility'),
                'proof_score' => new external_value(PARAM_RAW, 'Exact native learner mark', VALUE_OPTIONAL),
                'proof_maximum' => new external_value(PARAM_RAW, 'Exact native learner maximum', VALUE_OPTIONAL),
                'weight' => new external_value(PARAM_RAW, 'Verified course percentage coefficient',
                    VALUE_REQUIRED, null, NULL_ALLOWED),
            ])),
        ]);
    }
}
