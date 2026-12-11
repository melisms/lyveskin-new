
import logging
import time
from uuid import uuid4
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import close_old_connections, transaction
from django.db.models import F, Q
from django.utils import timezone

from ai.exceptions import AIConfigurationError
from item.models import AIAnalysisTask, BaseIngredient
from item.utils import detect_safety

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Process ingredient AI analysis tasks from PostgreSQL."

    def add_arguments(self, parser):
        parser.add_argument(
            "--once",
            action="store_true",
            help="Process at most one task and exit.",
        )
        parser.add_argument(
            "--poll-interval",
            type=float,
            default=5,
            help="Seconds to wait when no task is available.",
        )
        parser.add_argument(
            "--stale-after",
            type=int,
            default=600,
            help="Seconds before a locked task can be recovered.",
        )

    def handle(self, *args, **options):
        once = options["once"]
        poll_interval = max(1, options["poll_interval"])
        stale_after = max(60, options["stale_after"])

        self.stdout.write(self.style.SUCCESS("AI worker started."))

        try:
            while True:
                close_old_connections()

                try:
                    claimed_task = self.claim_task(stale_after)

                    if claimed_task is not None:
                        task_id, lease_token = claimed_task
                        self.process_task(task_id, lease_token)

                    elif once:
                        self.stdout.write("No available tasks.")
                        break

                    else:
                        time.sleep(poll_interval)

                    if once:
                        break

                finally:
                    close_old_connections()

        except KeyboardInterrupt:
            self.stdout.write("AI worker stopped.")

    def claim_task(self, stale_after):
        now = timezone.now()
        stale_before = now - timedelta(seconds=stale_after)
        lease_token = uuid4()

        with transaction.atomic():
            task = (
                AIAnalysisTask.objects
                .select_for_update(skip_locked=True)
                .filter(
                    Q(
                        status="pending",
                        available_at__lte=now,
                    )
                    | Q(
                        status="processing",
                        locked_at__lte=stale_before,
                    )
                    | Q(
                        status="processing",
                        locked_at__isnull=True,
                    )
                )
                .order_by("created_at")
                .first()
            )

            if task is None:
                return None

            if task.attempts >= task.max_attempts:
                task.status = "failed"
                task.locked_at = None
                task.lease_token = None
                task.error = "Maximum attempts reached."
                task.save(
                    update_fields=[
                        "status",
                        "locked_at",
                        "error",
                        "updated_at",
                        "lease_token",
                    ]
                )

                BaseIngredient.objects.filter(
                    pk=task.base_ingredient_id
                ).update(
                    status="failed",
                    error="Maximum AI analysis attempts reached.",
                )

                return None

            task.status = "processing"
            task.attempts += 1
            task.locked_at = now
            task.lease_token = lease_token
            task.error = ""
            task.save(
                update_fields=[
                    "status",
                    "attempts",
                    "locked_at",
                    "error",
                    "updated_at",
                    "lease_token",
                ]
            )

            BaseIngredient.objects.filter(
                pk=task.base_ingredient_id
            ).update(
                status="processing",
                attempts=F("attempts") + 1,
                error="",
            )

            return task.pk, lease_token

    def process_task(self, task_id, lease_token):
        task = AIAnalysisTask.objects.select_related(
            "base_ingredient"
        ).get(pk=task_id)

        base = task.base_ingredient
        
        # Ensure that the task is still valid and has not been claimed by another worker
        if not AIAnalysisTask.objects.filter(
            pk=task_id,
            status="processing",
            lease_token=lease_token,
        ).exists():
            return

        try:
            safety, note = detect_safety(base.name)

            now = timezone.now()

            with transaction.atomic():
                current_task = (
                    AIAnalysisTask.objects
                    .select_for_update()
                    .filter(
                        pk=task_id,
                        status="processing",
                        lease_token=lease_token,
                    )
                    .first()
                )
                
                if current_task is None:
                    return
                
                BaseIngredient.objects.filter(pk=base.pk).update(
                    safety=safety,
                    note=note,
                    status="completed",
                    last_analyzed_at=now,
                    error="",
                )

                current_task.status = "completed"
                current_task.locked_at = None
                current_task.lease_token = None
                current_task.error = ""
                current_task.save(
                    update_fields=[
                        "status",
                        "locked_at",
                        "lease_token",
                        "error",
                        "updated_at",
                    ]
                )

            self.stdout.write(
                self.style.SUCCESS(
                    f"Analysis completed: {base.name}"
                )
            )

        except AIConfigurationError as exc:
            self.fail_task(task, exc, retry=False, lease_token=lease_token)

        except Exception as exc:
            logger.exception(
                "AI analysis task %s failed for %s",
                task_id,
                base.name,
            )
            self.fail_task(task, exc, retry=True, lease_token=lease_token)

    def fail_task(self, task, error, retry, lease_token):
        now = timezone.now()
        message = f"{type(error).__name__}: {error}"
        
        with transaction.atomic():
            current_task = (
                AIAnalysisTask.objects
                .select_for_update()
                .filter(
                    pk=task.pk,
                    status="processing",
                    lease_token=lease_token,
                )
                .first()
            )
            
            if current_task is None:
                return

            if retry and current_task.attempts < current_task.max_attempts:
                delay = min(
                    60 * (2 ** (current_task.attempts - 1)),
                    3600,
                )
                
                current_task.status = "pending"
                current_task.available_at = now + timedelta(seconds=delay)
                current_task.locked_at = None
                current_task.lease_token = None
                current_task.error = message
                current_task.save(
                    update_fields=[
                        "status",
                        "available_at",
                        "locked_at",
                        "lease_token",
                        "error",
                        "updated_at",
                    ]
                )

                BaseIngredient.objects.filter(
                    pk=current_task.base_ingredient_id
                ).update(
                    status="pending",
                    error=message,
                )
                
                result = "retry"
            else:
                current_task.status = "failed"
                current_task.locked_at = None
                current_task.lease_token = None
                current_task.error = message
                current_task.save(
                    update_fields=[
                        "status",
                        "locked_at",
                        "lease_token",
                        "error",
                        "updated_at",
                    ]
                )

                BaseIngredient.objects.filter(
                    pk=current_task.base_ingredient_id
                ).update(
                    status="failed",
                    error=message,
                )

                result = "failed"
        
        if result == "retry":
            self.stdout.write(
                self.style.WARNING(
                    f"Retry scheduled for {task.base_ingredient.name} "
                    f"in {delay} seconds."
                )
            )
        else:
            self.stdout.write(
                self.style.ERROR(
                    f"Analysis failed permanently: "
                    f"{task.base_ingredient.name}"
                )
            )