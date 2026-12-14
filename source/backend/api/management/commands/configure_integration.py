"""Deliberate platform-operator configuration; never starts synchronization."""
import getpass
import sys
import warnings

from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.hashers import check_password
from django.core.management.base import BaseCommand, CommandError

from api.models import (AcademicResourceOwnership, AcademicTerm, CourseOffering,
                        ExternalSourceRecord, Institution, InstitutionMembership, IntegrationSource)
from api.services import integrations


class Command(BaseCommand):
    help = "Interactively configure sources, resource bindings and typed identity mappings; no imports."

    def add_arguments(self, parser):
        actions = parser.add_subparsers(dest="operation", required=True)
        for name in ("register", "status", "bind", "unbind", "reference", "map", "reverse-membership"):
            action = actions.add_parser(name)
            action.add_argument("--institution-id", required=True, type=int)
            if name == "register":
                action.add_argument("--namespace", required=True)
                action.add_argument("--category", required=True, choices=IntegrationSource.Category.values)
            if name in ("status", "bind", "reference"):
                action.add_argument("--source-id", required=True, type=int)
            if name == "status":
                action.add_argument("--status", required=True, choices=IntegrationSource.Status.values)
            if name in ("bind", "unbind"):
                action.add_argument("--resource", required=True, choices=AcademicResourceOwnership.Resource.values)
                action.add_argument("--expected-source-id", type=int, required=name == "unbind")
            if name == "reference":
                action.add_argument("--entity-type", required=True, choices=ExternalSourceRecord.EntityType.values)
            if name == "map":
                action.add_argument("--record-id", required=True, type=int)
                action.add_argument("--target-id", required=True, type=int)
                action.add_argument("--expected-target-id", type=int)
            if name == "reverse-membership":
                for field in ("mapping-id", "record-id", "source-id", "target-id"):
                    action.add_argument(f"--{field}", required=True, type=int)
                action.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        if not sys.stdin.isatty():
            raise CommandError("An interactive terminal is required for hidden password entry.")
        try:
            username = input("Platform administrator username: ").strip()
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                password = getpass.getpass("Platform administrator password: ")
            User = get_user_model()
            operation = options["operation"]
            if operation == "reverse-membership":
                actor = User.objects.filter(**{User.USERNAME_FIELD: username}).first()
                if actor is None or not check_password(password, actor.password):
                    actor = None
            else:
                actor = authenticate(**{User.USERNAME_FIELD: username, "password": password})
            del password
            if actor is None or not actor.is_admin():
                raise CommandError("Authentication failed or operator is not a platform administrator; no configuration changed.")
            institution = Institution.objects.get(pk=options["institution_id"], status="active")
            values = dict(actor=actor, institution=institution)
            if operation == "reverse-membership":
                values.update({key: options[key] for key in ("mapping_id", "record_id", "source_id", "target_id")})
                values.update(external_id=input("Exact external identifier: "),
                              source_context=input("Exact source context (empty if none): "))
                integrations.reverse_membership_mapping(**values)
                if not options["apply"]:
                    self.stdout.write("Dry run passed; mapping unchanged.")
                    return
                for key in ("mapping_id", "record_id", "source_id", "target_id"):
                    self.stdout.write(f"{key}: {values[key]}")
                confirmation = f"reverse {values['mapping_id']}"
                if input(f"Type '{confirmation}' to confirm: ") != confirmation:
                    self.stdout.write("Cancelled; mapping unchanged.")
                    return
                integrations.reverse_membership_mapping(**values, apply=True)
                self.stdout.write("Membership mapping reversed and audited.")
                return
            summary = [f"Operation: {operation!r}", f"Institution ID: {institution.pk}"]
            if operation in ("status", "bind", "reference"):
                values["source"] = IntegrationSource.objects.get(pk=options["source_id"], institution=institution)
                summary.append(f"Source ID: {values['source'].pk}")
            if operation == "register":
                values.update(namespace=options["namespace"], category=options["category"], display_name=input("Source display name: ").strip())
                summary.extend([f"Namespace: {values['namespace']!r}", f"Category: {values['category']!r}"])
                service = integrations.register_source
            elif operation == "status":
                values["status"] = options["status"]
                summary.append(f"Requested lifecycle status: {values['status']!r}")
                service = integrations.set_source_status
            elif operation in ("bind", "unbind"):
                values.update(resource=options["resource"], expected_source_id=options["expected_source_id"])
                summary.extend([f"Resource: {values['resource']!r}", f"Expected previous source ID: {values['expected_source_id']!r}"])
                service = integrations.bind_resource if operation == "bind" else integrations.unbind_resource
            elif operation == "reference":
                # No trimming/case conversion: provider identifiers are opaque.
                values.update(entity_type=options["entity_type"], external_id=input("Exact external identifier (not echoed in summary/audit): "), source_context=input("Exact source context (empty if none): "))
                summary.append(f"Entity type: {values['entity_type']!r}; opaque reference withheld")
                service = integrations.register_external_record
            else:
                record = ExternalSourceRecord.objects.get(pk=options["record_id"], source__institution=institution)
                model = {"membership": InstitutionMembership, "academic_term": AcademicTerm, "course_offering": CourseOffering}[record.entity_type]
                values.update(record=record, target=model.objects.get(pk=options["target_id"]), expected_target_id=options["expected_target_id"])
                summary.extend([f"External reference ID: {record.pk}", f"Entity type: {record.entity_type!r}", f"Target ID: {values['target'].pk}", f"Expected previous target ID: {values['expected_target_id']!r}"])
                service = integrations.map_external_record
            self.stdout.write("\n".join(summary))
            self.stdout.write("This changes configuration only. It does not connect, import, verify provenance or grant account privileges.")
            if input("Confirm configuration by typing 'yes': ").strip().lower() != "yes":
                self.stdout.write("Cancelled; configuration unchanged.")
                return
            service(**values)
        except CommandError:
            raise
        except (getpass.GetPassWarning, EOFError, KeyboardInterrupt):
            raise CommandError("Secure input unavailable or cancelled; configuration unchanged.") from None
        except Exception:
            # No raw validation/SQL/provider identifiers or secrets in output.
            raise CommandError("Configuration failed authorization, validation or persistence; no change committed. Review lifecycle, tenant scope, duplicates and expected IDs.") from None
        self.stdout.write(self.style.SUCCESS("Configuration saved; no connector or synchronization was started."))
