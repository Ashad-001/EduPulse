"""Task 62 integration checks. Run explicitly against the pinned disposable MySQL."""
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from threading import Barrier
from uuid import uuid4
from unittest.mock import patch

from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, OperationalError, connection, connections, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

from .models import (
    AcademicResourceOwnership, AcademicTerm, AuditEvent, CourseOffering,
    Enrollment, Institution, InstitutionMembership, TeacherAssignment,
)
from .services import academics, assessments, ingestion, institutions, integrations, ownership


class DisposableMySQLTests(TransactionTestCase):
    @classmethod
    def setUpClass(cls):
        if (
            (
                os.environ.get("EDUPULSE_MYSQL_TASK62"),
                os.environ.get("EDUPULSE_MYSQL_TASK64"),
                connection.settings_dict["NAME"],
            ) not in {("1", None, "test_edupulse_task62"), (None, "1", "test_edupulse_task64")}
            or settings.SETTINGS_MODULE != "api.mysql_test_settings"
            or connection.vendor != "mysql"
        ):
            raise RuntimeError("Run explicitly against a dedicated disposable MySQL test schema.")
        super().setUpClass()

    def setUp(self):
        user = get_user_model()
        self.admin = user.objects.create_user(username="mysql-fixture-admin")
        self.backup = user.objects.create_user(username="mysql-fixture-backup")
        self.operator = user.objects.create_superuser(
            username="mysql-fixture-operator", password=None, role="admin"
        )
        self.student = user.objects.create_user(username="mysql-fixture-student")
        self.teacher = user.objects.create_user(username="mysql-fixture-teacher")
        self.scope = Institution.objects.create(code="TASK62", name="Test scope")
        self.member = self.membership(self.admin, "institution_admin")
        self.membership(self.backup, "institution_admin")
        self.student_membership = self.membership(self.student, "student")
        self.teacher_membership = self.membership(self.teacher, "teacher")
        self.term = AcademicTerm.objects.create(
            institution=self.scope, code="TERM", name="Original",
            start_date=date(2026, 1, 1), end_date=date(2026, 12, 31),
        )
        self.offering = CourseOffering.objects.create(
            academic_term=self.term, course_code="CODE", section="A", title="Synthetic",
        )

    def membership(self, user, role):
        return InstitutionMembership.objects.create(
            institution=self.scope, user=user, institutional_role=role,
        )

    def race(self, *operations):
        barrier = Barrier(len(operations))

        def execute(operation):
            worker = connections["default"]
            try:
                with transaction.atomic():
                    with worker.cursor() as cursor:
                        cursor.execute("SET SESSION innodb_lock_wait_timeout = 8")
                        cursor.execute("SELECT CONNECTION_ID()")
                        identifier = cursor.fetchone()[0]
                    barrier.wait(timeout=10)
                    try:
                        result = operation()
                    except (IntegrityError, ValidationError, PermissionDenied) as error:
                        return identifier, type(error).__name__, None
                    return identifier, "committed", result.pk
            finally:
                worker.close()

        with ThreadPoolExecutor(max_workers=len(operations)) as pool:
            futures = [pool.submit(execute, operation) for operation in operations]
            results = [future.result(timeout=25) for future in futures]
        self.assertEqual(len({result[0] for result in results}), len(operations))
        outcomes = [(status, pk) for _, status, pk in results]
        print(f"{self._testMethodName}: independent connection outcomes {outcomes}", flush=True)
        return outcomes

    def assert_single_create(self, operation, queryset, action):
        results = self.race(operation, operation)
        self.assertEqual(sum(status == "committed" for status, _ in results), 1, results)
        self.assertTrue(all(status in ("committed", "IntegrityError", "ValidationError")
                            for status, _ in results), results)
        self.assertEqual(queryset.count(), 1)
        self.assertEqual(AuditEvent.objects.filter(action=action).count(), 1)

    def test_migrated_schema_and_transaction_configuration(self):
        executor = MigrationExecutor(connection)
        self.assertFalse(executor.migration_plan(executor.loader.graph.leaf_nodes()))
        with connection.cursor() as cursor:
            cursor.execute("SELECT VERSION(), @@transaction_isolation, @@sql_mode")
            version, isolation, sql_mode = cursor.fetchone()
            self.assertTrue(version.startswith("8.0.44"))
            self.assertEqual(isolation, "READ-COMMITTED")
            self.assertIn("STRICT_TRANS_TABLES", sql_mode)
            cursor.execute("""SELECT TABLE_NAME, ENGINE FROM INFORMATION_SCHEMA.TABLES
                              WHERE TABLE_SCHEMA=DATABASE() AND TABLE_TYPE='BASE TABLE'""")
            engines = dict(cursor.fetchall())
            unique_pairs = {
                "InstitutionMembership": ["institution_id", "user_id"],
                "TeacherAssignment": ["course_offering_id", "membership_id"],
                "Enrollment": ["course_offering_id", "membership_id"],
            }
            for name in ("InstitutionMembership", "TeacherAssignment", "Enrollment",
                         "AssessmentDefinitionRevision", "AssessmentAttempt",
                         "AssessmentResultRevision", "ProvenanceRevision",
                         "IngestionItem", "BrowserRefreshSession"):
                model = apps.get_model("api", name)
                table = model._meta.db_table
                self.assertEqual(engines[table], "InnoDB")
                constraints = connection.introspection.get_constraints(cursor, table)
                self.assertTrue(any(info["foreign_key"] for info in constraints.values()), table)
                self.assertTrue(any(info["index"] or info["unique"] for info in constraints.values()), table)
                if name in unique_pairs:
                    self.assertTrue(any(info["unique"] and info["columns"] == unique_pairs[name]
                                        for info in constraints.values()), table)
            table = apps.get_model("api", "AssessmentResultRevision")._meta.db_table
            constraints = connection.introspection.get_constraints(cursor, table)
            self.assertTrue(any(info["check"] for info in constraints.values()))
            cursor.execute("""SELECT COLUMN_NAME, COLUMN_TYPE FROM INFORMATION_SCHEMA.COLUMNS
                              WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s
                                AND COLUMN_NAME IN ('raw_score','maximum_score')""", [table])
            self.assertEqual(dict(cursor.fetchall()), {
                "raw_score": "decimal(24,8)", "maximum_score": "decimal(24,8)",
            })

    def test_duplicate_membership_race(self):
        candidate = get_user_model().objects.create_user(username="mysql-fixture-candidate")
        self.assert_single_create(
            lambda: institutions.add_membership(actor=self.admin, institution=self.scope,
                                                user=candidate, institutional_role="student"),
            InstitutionMembership.objects.filter(user=candidate), "membership.created",
        )

    def test_duplicate_enrollment_race(self):
        self.assert_single_create(
            lambda: academics.enroll_student(actor=self.admin, institution=self.scope,
                                             course_offering=self.offering, membership=self.student_membership),
            Enrollment.objects.filter(course_offering=self.offering), "enrollment.created",
        )

    def test_duplicate_assignment_race(self):
        self.assert_single_create(
            lambda: academics.assign_teacher(actor=self.admin, institution=self.scope,
                                             course_offering=self.offering, membership=self.teacher_membership),
            TeacherAssignment.objects.filter(course_offering=self.offering), "teacher_assignment.created",
        )

    def test_membership_revocation_races_with_enrollment(self):
        outcomes = self.race(
            lambda: institutions.deactivate_membership(actor=self.backup, institution=self.scope,
                                                       membership=self.member),
            lambda: academics.enroll_student(actor=self.admin, institution=self.scope,
                                             course_offering=self.offering, membership=self.student_membership),
        )
        self.assertEqual(outcomes[0][0], "committed")
        self.assertIn(outcomes[1][0], ("committed", "PermissionDenied"))
        self.member.refresh_from_db()
        self.assertEqual(self.member.status, InstitutionMembership.Status.DEACTIVATED)
        count = int(outcomes[1][0] == "committed")
        self.assertEqual(Enrollment.objects.count(), count)
        self.assertEqual(AuditEvent.objects.filter(action="enrollment.created").count(), count)
        with self.assertRaises(PermissionDenied):
            academics.enroll_student(actor=self.admin, institution=self.scope,
                                     course_offering=self.offering, membership=self.student_membership)

    def test_enrollment_lock_timeout_leaves_no_partial_write(self):
        def enroll():
            return academics.enroll_student(actor=self.admin, institution=self.scope,
                                            course_offering=self.offering,
                                            membership=self.student_membership)

        def blocked_attempt():
            worker = connections["default"]
            try:
                with worker.cursor() as cursor:
                    cursor.execute("SET SESSION innodb_lock_wait_timeout = 1")
                try:
                    enroll()
                except OperationalError as error:
                    return error.args[0]
                return None
            finally:
                worker.close()

        with transaction.atomic(), ThreadPoolExecutor(max_workers=1) as pool:
            Institution.objects.select_for_update().get(pk=self.scope.pk)
            self.assertEqual(pool.submit(blocked_attempt).result(timeout=12), 1205)
        self.assertFalse(Enrollment.objects.exists())
        self.assertFalse(AuditEvent.objects.filter(action="enrollment.created").exists())
        enroll()
        self.assertEqual(Enrollment.objects.count(), 1)
        self.assertEqual(AuditEvent.objects.filter(action="enrollment.created").count(), 1)

    def definition(self):
        AcademicResourceOwnership.objects.create(
            institution=self.scope, resource="assessment_definitions", ownership="local",
        )
        grant = apps.get_model("api", "AcademicCapabilityGrant")
        for operation in ("definition.create", "definition.revise"):
            grant.objects.create(
                membership=self.member, course_offering=self.offering, operation=operation,
                enabled=True, recorded_by=self.operator, decision_reference=uuid4(),
            )
        return assessments.create_definition(
            actor=self.admin, institution=self.scope, course_offering=self.offering,
            metadata={"title": "Initial"},
        )

    def test_stale_assessment_revision_race(self):
        definition = self.definition()
        first = definition.current_revision

        def revise(title):
            return lambda: assessments.append_revision(
                actor=self.admin, institution=self.scope, definition=definition,
                expected_revision_id=first.pk, changes={"title": title},
            )

        results = self.race(revise("Left"), revise("Right"))
        self.assertCountEqual([status for status, _ in results], ["committed", "ValidationError"])
        definition.refresh_from_db()
        self.assertEqual(definition.revisions.count(), 2)
        self.assertEqual(definition.current_revision.previous_id, first.pk)
        first.refresh_from_db()
        self.assertEqual(first.title, "Initial")
        first.title = "Tampered"
        with self.assertRaises(ValidationError):
            first.save()

    def test_assessment_pinning_decimal_unknown_and_constraints(self):
        definition = self.definition()
        first = definition.current_revision
        enrollment = Enrollment.objects.create(course_offering=self.offering, membership=self.student_membership)
        participation = apps.get_model("api", "AssessmentParticipation").objects.create(
            institution=self.scope, enrollment=enrollment, definition=definition,
        )
        attempt = apps.get_model("api", "AssessmentAttempt").objects.create(
            institution=self.scope, participation=participation, definition_revision=first,
        )
        result = apps.get_model("api", "AssessmentResult").objects.create(
            institution=self.scope, participation=participation,
        )
        revisions = apps.get_model("api", "AssessmentResultRevision").objects
        unknown = revisions.create(result=result, definition_revision=first, sequence=1)
        score = revisions.create(
            result=result, definition_revision=first, sequence=2, previous=unknown,
            result_state="graded", score_kind="numeric", raw_score="0.12345678", maximum_score="1",
        )
        assessments.append_revision(actor=self.admin, institution=self.scope, definition=definition,
                                    expected_revision_id=first.pk, changes={"title": "New revision"})
        unknown.refresh_from_db()
        score.refresh_from_db()
        attempt.refresh_from_db()
        self.assertIsNone(unknown.raw_score)
        self.assertEqual(score.raw_score, Decimal("0.12345678"))
        self.assertEqual(attempt.definition_revision_id, first.pk)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Enrollment.objects.bulk_create([Enrollment(course_offering=self.offering, membership=self.student_membership)])
        with self.assertRaises(IntegrityError), transaction.atomic():
            Enrollment.objects.bulk_create([Enrollment(course_offering_id=999999999, membership=self.student_membership)])

    def approved_item(self):
        source = integrations.register_source(actor=self.operator, institution=self.scope,
                                               namespace="task62", display_name="Synthetic", category="sis")
        ownership.configure_ownership(actor=self.operator, institution=self.scope,
                                      resource="academic_terms", ownership="external")
        with self.assertRaises(ownership.OwnershipConflict):
            academics.create_academic_term(
                actor=self.admin, institution=self.scope, code="BLOCKED", name="Blocked",
                start_date=date(2026, 1, 1), end_date=date(2026, 12, 31),
            )
        integrations.bind_resource(actor=self.operator, institution=self.scope, source=source,
                                   resource="academic_terms")
        external = integrations.register_external_record(actor=self.operator, institution=self.scope, source=source,
                                                         entity_type="academic_term", external_id="Term-A")
        integrations.map_external_record(actor=self.operator, institution=self.scope, record=external, target=self.term)
        _, credential = ingestion.provision_principal(actor=self.operator, institution=self.scope,
                                                      source=source, resource="academic_terms")
        proof = ingestion.authenticate_credential(credential)
        run, _ = ingestion.start_run(proof=proof, idempotency_key="task62")
        envelope = {
            "entity_type": "academic_term", "external_id": "Term-A", "source_revision": "v1",
            "fields": {"name": "Updated", "start_date": "2026-01-02", "end_date": "2026-12-30"},
        }
        item, replay = ingestion.receive_item(proof=proof, run_id=run.pk, envelope=envelope)
        self.assertFalse(replay)
        duplicate, replay = ingestion.receive_item(proof=proof, run_id=run.pk, envelope=envelope)
        self.assertTrue(replay)
        self.assertEqual(duplicate.pk, item.pk)
        ingestion.validate_item(proof=proof, run_id=run.pk, item_id=item.pk)
        with self.assertRaises(ValidationError):
            ingestion.apply_item(actor=self.admin, institution=self.scope, item_id=item.pk)
        preview = ingestion.review_preview(actor=self.admin, institution=self.scope, item_id=item.pk)
        ingestion.review_item(actor=self.admin, institution=self.scope, item_id=item.pk,
                              decision="approve", preview_key=preview["preview_key"])
        return item, proof, run, envelope

    def test_concurrent_ingestion_apply_is_idempotent_and_atomic(self):
        item, _, _, _ = self.approved_item()
        def apply():
            return ingestion.apply_item(actor=self.admin, institution=self.scope, item_id=item.pk)

        with patch("api.services.ingestion._audit", side_effect=RuntimeError("fixture rollback")):
            with self.assertRaises(RuntimeError):
                apply()
        item.refresh_from_db()
        self.term.refresh_from_db()
        revisions = apps.get_model("api", "ProvenanceRevision").objects
        self.assertEqual((item.status, self.term.name, revisions.count()), ("approved", "Original", 0))
        results = self.race(apply, apply)
        self.assertEqual([status for status, _ in results], ["committed", "committed"])
        self.assertEqual(results[0][1], results[1][1])
        item.refresh_from_db()
        self.term.refresh_from_db()
        self.assertEqual((item.status, self.term.name), ("applied", "Updated"))
        self.assertEqual(revisions.filter(item=item).count(), 1)
        self.assertEqual(AuditEvent.objects.filter(action="ingestion_item.applied").count(), 1)

    def test_conflicting_ingestion_and_cross_source_identity(self):
        item, proof, run, envelope = self.approved_item()
        another = integrations.register_source(
            actor=self.operator, institution=self.scope, namespace="other",
            display_name="Second synthetic source", category="sis",
        )
        unrelated = integrations.register_external_record(
            actor=self.operator, institution=self.scope, source=another,
            entity_type="academic_term", external_id=envelope["external_id"],
        )
        self.assertNotEqual(unrelated.source_id, item.source_id)
        changed = dict(envelope, fields={**envelope["fields"], "name": "Conflicting"})
        conflict, replay = ingestion.receive_item(
            proof=proof, run_id=run.pk, envelope=changed,
        )
        self.assertFalse(replay)
        self.assertEqual(conflict.status, "conflict")
        with self.assertRaises(ValidationError):
            ingestion.apply_item(actor=self.admin, institution=self.scope, item_id=conflict.pk)
        self.term.refresh_from_db()
        self.assertEqual(self.term.name, "Original")
        self.assertFalse(apps.get_model("api", "ProvenanceRevision").objects.exists())
