<?php
namespace local_edupulsemanaged\external;

use core_external\external_api;
use core_external\external_function_parameters;
use core_external\external_multiple_structure;
use core_external\external_single_structure;
use core_external\external_value;
use core_external\external_warnings;

defined('MOODLE_INTERNAL') || die();

final class get_grade_items extends external_api {
    private const CAPABILITY = 'local/edupulsemanaged:readgrades';
    private const MAX_ITEMS = 100;

    public static function execute_parameters(): external_function_parameters {
        return new external_function_parameters([
            'courseid' => new external_value(PARAM_INT, 'Course ID'),
            'userid' => new external_value(PARAM_INT, 'Active course participant ID'),
        ]);
    }

    public static function execute(int $courseid, int $userid): array {
        global $CFG, $DB, $USER;
        ['courseid' => $courseid, 'userid' => $userid] =
            self::validate_parameters(self::execute_parameters(), compact('courseid', 'userid'));
        if ($courseid <= SITEID || $userid < 1 || $userid == $USER->id || is_siteadmin($USER)) {
            throw new \moodle_exception('nopermissions', 'error', '', self::CAPABILITY);
        }
        $course = get_course($courseid);
        $context = \context_course::instance($course->id);
        self::validate_context($context);
        require_capability(self::CAPABILITY, $context);
        require_once($CFG->dirroot . '/group/lib.php');
        if (!$course->visible || !is_enrolled($context, $USER, self::CAPABILITY, true)
                || !is_enrolled($context, $userid, 'moodle/grade:view', true)
                || !groups_user_groups_visible($course, $userid)
                || !$DB->record_exists('user', ['id' => $userid, 'deleted' => 0, 'suspended' => 0])) {
            throw new \moodle_exception('nopermissions', 'error', '', self::CAPABILITY);
        }
        $rows = $DB->get_records_sql(
            'SELECT i.id, i.itemname, i.itemtype, i.itemmodule, i.iteminstance, i.scaleid,
                    i.grademin, i.grademax, i.hidden AS itemhidden, i.needsupdate, i.outcomeid,
                    g.hidden AS gradehidden, g.finalgrade, g.timemodified,
                    cm.id AS cmid, cm.visible AS cmvisible
               FROM {grade_items} i
          LEFT JOIN {grade_grades} g ON g.itemid = i.id AND g.userid = :userid
          LEFT JOIN {modules} m ON i.itemtype = :itemtype AND m.name = i.itemmodule
          LEFT JOIN {course_modules} cm ON cm.module = m.id AND cm.instance = i.iteminstance AND cm.course = i.courseid
              WHERE i.courseid = :courseid
           ORDER BY i.id',
            compact('courseid', 'userid') + ['itemtype' => 'mod'], 0, self::MAX_ITEMS + 1);
        if (count($rows) > self::MAX_ITEMS) {
            throw new \invalid_parameter_exception('The gradebook exceeds the preview limit.');
        }
        $items = [];
        $now = time();
        foreach ($rows as $row) {
            $hiddenbydate = $row->itemhidden > $now || ($row->gradehidden ?? 0) > $now;
            $hidden = !$course->showgrades || $hiddenbydate || $row->itemhidden == 1 || $row->gradehidden == 1
                || ($row->cmid !== null && !$row->cmvisible);
            $unsafegrade = $row->needsupdate || ($row->itemtype === 'mod' && $row->cmid === null);
            $numeric = !$row->scaleid && !$row->outcomeid && ($row->itemtype === 'manual'
                || ($row->itemtype === 'mod' && in_array($row->itemmodule, ['assign', 'quiz'], true)));
            $item = [
                'id' => (int)$row->id,
                'itemname' => $row->itemname ?? '',
                'itemtype' => $row->itemtype,
                'itemmodule' => $row->itemmodule ?? '',
                'iteminstance' => (int)$row->iteminstance,
                'scaleid' => (int)$row->scaleid,
                'outcomeid' => (int)$row->outcomeid,
                'grademin' => (float)$row->grademin,
                'grademax' => (float)$row->grademax,
                'gradeishidden' => $hidden,
                'gradehiddenbydate' => $hiddenbydate,
                'gradeneedsupdate' => (bool)$unsafegrade,
            ];
            if ($row->cmid !== null) {
                $item['cmid'] = (int)$row->cmid;
            }
            if ($numeric && !$hidden && !$unsafegrade) {
                // Final grade is Moodle's effective gradebook value. This read never regrades.
                $item['graderaw'] = $row->finalgrade === null ? null : (float)$row->finalgrade;
                $item['grademodified'] = (int)$row->timemodified;
            }
            $items[] = $item;
        }
        return ['usergrades' => [['courseid' => $courseid, 'userid' => $userid, 'gradeitems' => $items]], 'warnings' => []];
    }

    public static function execute_returns(): external_single_structure {
        $item = new external_single_structure([
            'id' => new external_value(PARAM_INT, 'Grade item ID'),
            'itemname' => new external_value(PARAM_TEXT, 'Grade item label'),
            'itemtype' => new external_value(PARAM_ALPHA, 'Grade item type'),
            'itemmodule' => new external_value(PARAM_PLUGIN, 'Activity module type'),
            'iteminstance' => new external_value(PARAM_INT, 'Activity instance ID or zero'),
            'cmid' => new external_value(PARAM_INT, 'Course module ID when available', VALUE_OPTIONAL),
            'scaleid' => new external_value(PARAM_INT, 'Moodle scale ID or zero'),
            'outcomeid' => new external_value(PARAM_INT, 'Moodle outcome ID or zero'),
            'grademin' => new external_value(PARAM_FLOAT, 'Minimum marks'),
            'grademax' => new external_value(PARAM_FLOAT, 'Maximum marks'),
            'gradeishidden' => new external_value(PARAM_BOOL, 'Grade or grade item hidden'),
            'gradehiddenbydate' => new external_value(PARAM_BOOL, 'Future grade visibility date'),
            'gradeneedsupdate' => new external_value(PARAM_BOOL, 'Grade item requires recalculation'),
            'graderaw' => new external_value(PARAM_FLOAT, 'Current final grade or null', VALUE_OPTIONAL, null, NULL_ALLOWED),
            'grademodified' => new external_value(PARAM_INT, 'Grade row modification time or zero', VALUE_OPTIONAL),
        ]);
        return new external_single_structure([
            'usergrades' => new external_multiple_structure(new external_single_structure([
                'courseid' => new external_value(PARAM_INT, 'Course ID'),
                'userid' => new external_value(PARAM_INT, 'Learner ID'),
                'gradeitems' => new external_multiple_structure($item),
            ])),
            'warnings' => new external_warnings(),
        ]);
    }
}
