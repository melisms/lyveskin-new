from django.test import TestCase, override_settings
from django.urls import reverse
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction, DatabaseError
from unittest.mock import patch, Mock
from django.core.cache import cache

from item.models import (
    Category,
    Item,
    Ingredient,
    BaseIngredient,
    IngredientAlias,
    AIAnalysisTask
)
from item.forms import NewItemForm
from item.utils import analyze_base_ingredient, enqueue_base_ingredient_analysis, clear_cache_for_browse
from datetime import timedelta
from django.utils import timezone
import threading
from ai.exceptions import AIConfigurationError
from item.management.commands.run_ai_worker import Command


class IngredientAliasTests(TestCase):
    def setUp(self):
        self.category = Category.objects.create(name="Skincare")

        self.item = Item.objects.create(
            category=self.category,
            name="Test Product",
        )

        self.base_ingredient = BaseIngredient.objects.create(
            name="Glycyrrhiza Glabra Root Extract",
            safety="S",
            status="completed",
            note="Previously analyzed ingredient.",
        )

        self.alias = IngredientAlias.objects.create(
            name="Licorice Root Extract",
            base_ingredient=self.base_ingredient,
        )

    def test_alias_maps_to_canonical_ingredient(self):
        """Alias girildiğinde doğru BaseIngredient kaydına bağlanmalı."""

        form = NewItemForm()
        form.cleaned_data = {
            "ingredients_text": "Licorice Root Extract"
        }

        form.save_ingredients(self.item)

        ingredient = self.item.ingredients.get(
            name="Licorice Root Extract"
        )

        self.assertEqual(
            ingredient.base_ingredient,
            self.base_ingredient,
        )

    def test_alias_lookup_is_case_insensitive(self):
        """Alias eşleştirmesi büyük/küçük harfe duyarlı olmamalı."""

        form = NewItemForm()
        form.cleaned_data = {
            "ingredients_text": "LICORICE ROOT EXTRACT"
        }

        form.save_ingredients(self.item)

        ingredient = self.item.ingredients.get(
            name__iexact="Licorice Root Extract"
        )

        self.assertEqual(
            ingredient.base_ingredient_id,
            self.base_ingredient.id,
        )

    def test_normal_ingredient_creates_base_ingredient(self):
        """Alias bulunamazsa yeni BaseIngredient oluşturulmalı."""

        form = NewItemForm()
        form.cleaned_data = {
            "ingredients_text": "Test Normal Ingredient"
        }

        form.save_ingredients(self.item)

        ingredient = self.item.ingredients.get(
            name="Test Normal Ingredient"
        )

        self.assertIsNotNone(ingredient.base_ingredient)
        self.assertEqual(
            ingredient.base_ingredient.name,
            "Test Normal Ingredient",
        )

    def test_existing_ingredient_gets_correct_base(self):
        """Mevcut Ingredient yanlış bağlantıya sahipse düzeltilmeli."""

        wrong_base = BaseIngredient.objects.create(
            name="Wrong Base Ingredient"
        )

        ingredient = Ingredient.objects.create(
            name="Licorice Root Extract",
            base_ingredient=wrong_base,
        )

        self.item.ingredients.add(ingredient)

        form = NewItemForm()
        form.cleaned_data = {
            "ingredients_text": "Licorice Root Extract"
        }

        form.save_ingredients(self.item)

        ingredient.refresh_from_db()

        self.assertEqual(
            ingredient.base_ingredient_id,
            self.base_ingredient.id,
        )


class BaseIngredientAnalysisTests(TestCase):
    def setUp(self):
        self.base_ingredient = BaseIngredient.objects.create(
            name="Test Ingredient"
        )

        self.ingredient = Ingredient.objects.create(
            name="Test Ingredient",
            base_ingredient=self.base_ingredient,
        )

    @patch("item.utils.detect_safety")
    def test_successful_analysis(self, mock_detect):
        """Başarılı analiz sonucu BaseIngredient üzerine kaydedilmeli."""

        mock_detect.return_value = (
            "S",
            "No significant safety concerns identified.",
        )

        result = analyze_base_ingredient(self.ingredient)

        self.base_ingredient.refresh_from_db()

        self.assertEqual(result.status, "completed")
        self.assertEqual(result.safety, "S")
        self.assertEqual(
            result.note,
            "No significant safety concerns identified.",
        )
        self.assertEqual(result.attempts, 1)
        self.assertIsNotNone(result.last_analyzed_at)

        mock_detect.assert_called_once_with("Test Ingredient")

    @patch("item.utils.detect_safety")
    def test_completed_ingredient_is_not_analyzed_again(
        self,
        mock_detect,
    ):
        """Tamamlanmış analiz force olmadan tekrar çalışmamalı."""

        self.base_ingredient.status = "completed"
        self.base_ingredient.safety = "S"
        self.base_ingredient.save()

        analyze_base_ingredient(self.ingredient)

        mock_detect.assert_not_called()

    @patch("item.utils.detect_safety")
    def test_failed_analysis_updates_status(self, mock_detect):
        """Geçersiz AI sonucu analiz durumunu failed yapmalı."""

        mock_detect.return_value = (None, None)

        analyze_base_ingredient(self.ingredient)

        self.base_ingredient.refresh_from_db()

        self.assertEqual(self.base_ingredient.status, "failed")
        self.assertEqual(self.base_ingredient.attempts, 1)
        self.assertTrue(self.base_ingredient.error)

    @patch("item.utils.detect_safety")
    def test_processing_ingredient_is_not_analyzed_again(
        self,
        mock_detect,
    ):
        """İşlemdeki içerik ikinci kez analiz edilmemeli."""

        self.base_ingredient.status = "processing"
        self.base_ingredient.save()

        analyze_base_ingredient(self.ingredient)

        mock_detect.assert_not_called()

    @patch("item.utils.detect_safety")
    def test_alias_analysis_uses_canonical_name(self, mock_detect):
        """Alias üzerinden analiz yapılırken canonical isim kullanılmalı."""

        alias_base = BaseIngredient.objects.create(
            name="Canonical Ingredient"
        )

        IngredientAlias.objects.create(
            name="Alternative Ingredient",
            base_ingredient=alias_base,
        )

        ingredient = Ingredient.objects.create(
            name="Alternative Ingredient"
        )

        mock_detect.return_value = (
            "S",
            "Analysis completed.",
        )

        analyze_base_ingredient(ingredient)

        ingredient.refresh_from_db()
        alias_base.refresh_from_db()

        self.assertEqual(
            ingredient.base_ingredient_id,
            alias_base.id,
        )
        self.assertEqual(alias_base.status, "completed")

        mock_detect.assert_called_once_with("Canonical Ingredient")


class ItemHealthScoreTests(TestCase):
    def setUp(self):
        self.category = Category.objects.create(name="Skincare")

        self.item = Item.objects.create(
            category=self.category,
            name="Health Score Test",
        )

    def test_health_score_calculation(self):
        """S ve R içerikleri üzerinden sağlık skoru hesaplanmalı."""

        safe_base = BaseIngredient.objects.create(
            name="Safe Ingredient",
            safety="S",
            status="completed",
        )

        risky_base = BaseIngredient.objects.create(
            name="Risky Ingredient",
            safety="R",
            status="completed",
        )

        neutral_base = BaseIngredient.objects.create(
            name="Neutral Ingredient",
            safety="N",
            status="completed",
        )

        self.item.ingredients.add(
            Ingredient.objects.create(
                name="Safe Ingredient",
                base_ingredient=safe_base,
            ),
            Ingredient.objects.create(
                name="Risky Ingredient",
                base_ingredient=risky_base,
            ),
            Ingredient.objects.create(
                name="Neutral Ingredient",
                base_ingredient=neutral_base,
            ),
        )

        result = self.item.calculate_health_score()

        self.assertEqual(result["score"], 50)
        self.assertEqual(result["safe"], 1)
        self.assertEqual(result["risky"], 1)
        self.assertEqual(result["analyzed"], 2)
        self.assertEqual(result["total"], 3)
        self.assertEqual(result["coverage"], 67)

    def test_health_score_without_analyzed_ingredients(self):
        """Analiz edilmiş S/R içeriği yoksa skor None olmalı."""

        self.item.ingredients.add(
            Ingredient.objects.create(name="Pending Ingredient")
        )

        result = self.item.calculate_health_score()

        self.assertIsNone(result["score"])
        self.assertEqual(result["analyzed"], 0)
        self.assertEqual(result["coverage"], 0)

class ItemViewIntegrationTests(TestCase):

    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="testuser",
            password="testpass123"
        )

        self.category = Category.objects.create(
            name="Skincare"
        )

    @patch("item.views.clear_cache_for_browse")
    @patch("item.views.clear_cache_for_detail")
    @patch("item.views.enqueue_base_ingredient_analysis")
    def test_create_item(self, mock_enqueue, mock_detail_cache, mock_browse_cache):
        response = self.client.post(
            reverse("item:new"),
            {
                "category": self.category.id,
                "name": "Test Moisturizer",
                "brands": "Test Brand",
                "ingredients_text": "Glycerin, Niacinamide",
                "description": "Test description",
                "skintype": "All skin types",
            }
        )

        self.assertEqual(response.status_code, 302)

        item = Item.objects.get(name="Test Moisturizer")

        self.assertEqual(item.category, self.category)
        self.assertEqual(item.ingredients.count(), 2)
        self.assertEqual(mock_enqueue.call_count, 2)
        mock_detail_cache.assert_called_once()
        mock_browse_cache.assert_called_once()

        self.assertRedirects(
            response,
            reverse("item:detail", kwargs={"pk": item.pk}),
            fetch_redirect_response=False,
        )

    @patch("item.views.clear_cache_for_browse")
    @patch("item.views.clear_cache_for_detail")
    @patch("item.views.enqueue_base_ingredient_analysis")
    def test_edit_item(self, mock_enqueue, mock_detail_cache, mock_browse_cache):
        self.client.force_login(self.user)

        item = Item.objects.create(
            category=self.category,
            name="Old Moisturizer",
        )

        response = self.client.post(
            reverse("item:edit_item", kwargs={"item_id": item.pk}),
            {
                "category": self.category.id,
                "name": "Updated Moisturizer",
                "brands": "Updated Brand",
                "ingredients_text": "Aqua, Glycerin",
                "description": "Updated description",
                "skintype": "Dry skin",
            }
        )

        self.assertEqual(response.status_code, 302)

        item.refresh_from_db()

        self.assertEqual(item.name, "Updated Moisturizer")
        self.assertEqual(item.brands, "Updated Brand")
        self.assertEqual(item.ingredients.count(), 2)
        self.assertEqual(mock_enqueue.call_count, 2)

        mock_detail_cache.assert_called_once()
        mock_browse_cache.assert_called_once()

        self.assertRedirects(
            response,
            reverse("item:detail", kwargs={"pk": item.pk}),
            fetch_redirect_response=False,
        )
    
    def test_create_item_creates_analysis_tasks(self):
        response = self.client.post(
            reverse("item:new"),
            {
                "category": self.category.id,
                "name": "Queue Test Moisturizer",
                "brands": "Queue Test Brand",
                "ingredients_text": "Glycerin, Niacinamide",
                "description": "Queue test description",
                "skintype": "All skin types",
            }
        )

        self.assertEqual(response.status_code, 302)

        item = Item.objects.get(name="Queue Test Moisturizer")

        self.assertEqual(item.ingredients.count(), 2)

        base_ingredients = BaseIngredient.objects.filter(
            ingredient__item=item
        ).distinct()

        self.assertEqual(base_ingredients.count(), 2)

        for base in base_ingredients:
            self.assertTrue(
                AIAnalysisTask.objects.filter(
                    base_ingredient=base,
                    status="pending",
                ).exists()
            )
    def test_edit_item_creates_analysis_tasks(self):
        self.client.force_login(self.user)

        item = Item.objects.create(
            category=self.category,
            name="Queue Edit Moisturizer",
        )

        response = self.client.post(
            reverse("item:edit_item", kwargs={"item_id": item.pk}),
            {
                "category": self.category.id,
                "name": "Queue Edit Moisturizer Updated",
                "brands": "Queue Edit Brand",
                "ingredients_text": "Aqua, Glycerin",
                "description": "Queue edit description",
                "skintype": "Dry skin",
            }
        )

        self.assertEqual(response.status_code, 302)

        item.refresh_from_db()

        self.assertEqual(item.ingredients.count(), 2)

        base_ingredients = BaseIngredient.objects.filter(
            ingredient__item=item
        ).distinct()

        self.assertEqual(base_ingredients.count(), 2)

        for base in base_ingredients:
            self.assertTrue(
                AIAnalysisTask.objects.filter(
                    base_ingredient=base,
                    status="pending",
                ).exists()
            )

class ItemBrowsingAndFavoritesTests(TestCase):

    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="viewtestuser",
            password="testpass123"
        )

        self.category = Category.objects.create(name="Skincare")

        self.item = Item.objects.create(
            category=self.category,
            name="Test Moisturizer",
            brands="Test Brand"
        )

    @patch("item.views.cache.set")
    @patch("item.views.cache.get", return_value=None)
    def test_browse_items(self, mock_cache_get, mock_cache_set):
        response = self.client.get(reverse("item:browse"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "item/browse.html")
        self.assertContains(response, "Test Moisturizer")
        self.assertIn(self.item, response.context["items"])

    @patch("item.views.cache.set")
    @patch("item.views.cache.get", return_value=None)
    def test_browse_items_by_search_query(
        self, mock_cache_get, mock_cache_set
    ):
        response = self.client.get(
            reverse("item:browse"),
            {"query": "Moisturizer"}
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Test Moisturizer")
        self.assertEqual(response.context["query"], "Moisturizer")

    @patch("item.views.cache.set")
    @patch("item.views.cache.get", return_value=None)
    def test_detail_page(self, mock_cache_get, mock_cache_set):
        response = self.client.get(
            reverse("item:detail", kwargs={"pk": self.item.pk})
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "item/detail.html")
        self.assertEqual(response.context["item"], self.item)
        self.assertIn("health_score", response.context)
        self.assertIn("safe_count", response.context)
        self.assertIn("risky_count", response.context)
        self.assertIn("neutral_count", response.context)

    def test_add_to_favorites(self):
        self.client.force_login(self.user)

        response = self.client.post(
            reverse(
                "item:add_to_favorites",
                kwargs={"pk": self.item.pk}
            )
        )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            self.user.userprofile.favorites.filter(
                pk=self.item.pk
            ).exists()
        )

    def test_add_existing_favorite_again(self):
        self.client.force_login(self.user)
        self.user.userprofile.favorites.add(self.item)

        response = self.client.post(
            reverse(
                "item:add_to_favorites",
                kwargs={"pk": self.item.pk}
            )
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            self.user.userprofile.favorites.count(),
            1
        )

    def test_remove_from_favorites(self):
        self.client.force_login(self.user)
        self.user.userprofile.favorites.add(self.item)

        response = self.client.post(
            reverse(
                "item:remove_from_favorites",
                kwargs={"pk": self.item.pk}
            )
        )

        self.assertEqual(response.status_code, 302)
        self.assertFalse(
            self.user.userprofile.favorites.filter(
                pk=self.item.pk
            ).exists()
        )

    def test_remove_non_existing_favorite(self):
        self.client.force_login(self.user)

        response = self.client.post(
            reverse(
                "item:remove_from_favorites",
                kwargs={"pk": self.item.pk}
            )
        )

        self.assertEqual(response.status_code, 302)
        self.assertFalse(
            self.user.userprofile.favorites.filter(
                pk=self.item.pk
            ).exists()
        )

    def test_favorites_require_login(self):
        add_response = self.client.get(
            reverse(
                "item:add_to_favorites",
                kwargs={"pk": self.item.pk}
            )
        )

        remove_response = self.client.get(
            reverse(
                "item:remove_from_favorites",
                kwargs={"pk": self.item.pk}
            )
        )

        self.assertEqual(add_response.status_code, 302)
        self.assertEqual(remove_response.status_code, 302)
        self.assertIn("/login/", add_response.url)
        self.assertIn("/login/", remove_response.url)

class ItemComparisonTests(TestCase):

    def setUp(self):
        self.category = Category.objects.create(name="Skincare")

        self.item1 = Item.objects.create(
            category=self.category,
            name="Moisturizer A",
            brands="Brand A"
        )

        self.item2 = Item.objects.create(
            category=self.category,
            name="Moisturizer B",
            brands="Brand B"
        )

        self.other_category = Category.objects.create(
            name="Haircare"
        )

        self.other_item = Item.objects.create(
            category=self.other_category,
            name="Shampoo"
        )

    @patch("item.views.clear_cache_for_comparison")
    def test_successful_comparison(self, mock_clear_cache):
        response = self.client.post(
            reverse("item:compare_items"),
            {
                "category": self.category.id,
                "item1": self.item1.id,
                "item2": self.item2.id,
            }
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response, "item/comparison_page.html"
        )

        self.assertEqual(
            response.context["item1"], self.item1
        )
        self.assertEqual(
            response.context["item2"], self.item2
        )

        self.assertEqual(response.context["item1_safe_count"], 0)
        self.assertEqual(response.context["item1_risky_count"], 0)
        self.assertEqual(response.context["item2_safe_count"], 0)
        self.assertEqual(response.context["item2_risky_count"], 0)

        mock_clear_cache.assert_called_once_with(
            response.wsgi_request,
            self.item1.id,
            self.item2.id
        )

    def test_same_item_comparison_is_rejected(self):
        response = self.client.post(
            reverse("item:compare_items"),
            {
                "category": self.category.id,
                "item1": self.item1.id,
                "item2": self.item1.id,
            }
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response, "item/compare_items.html"
        )
        self.assertFalse(response.context["form"].is_valid())

    def test_items_from_different_categories_are_rejected(self):
        response = self.client.post(
            reverse("item:compare_items"),
            {
                "category": self.category.id,
                "item1": self.item1.id,
                "item2": self.other_item.id,
            }
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["form"].is_valid())

    def test_comparison_form_page(self):
        response = self.client.get(
            reverse("item:compare_items")
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response, "item/compare_items.html"
        )

    def test_comparison_page(self):
        response = self.client.get(
            reverse(
                "item:comparison_page",
                kwargs={
                    "item_id1": self.item1.id,
                    "item_id2": self.item2.id,
                }
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response, "item/comparison_page.html"
        )

        self.assertEqual(
            response.context["item1"], self.item1
        )
        self.assertEqual(
            response.context["item2"], self.item2
        )

    def test_comparison_page_returns_404_for_invalid_item(self):
        response = self.client.get(
            reverse(
                "item:comparison_page",
                kwargs={
                    "item_id1": 999999,
                    "item_id2": self.item2.id,
                }
            )
        )

        self.assertEqual(response.status_code, 404)

class IngredientCaseInsensitiveConstraintTests(TestCase):

    def test_duplicate_ingredient_with_different_case_is_rejected(self):
        Ingredient.objects.create(name="Citric Acid")

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Ingredient.objects.create(name="citric acid")

    def test_duplicate_base_ingredient_with_different_case_is_rejected(self):
        BaseIngredient.objects.create(name="Citric Acid")

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                BaseIngredient.objects.create(name="citric acid")

class AIWorkerTests(TestCase):

    def setUp(self):
        self.command = Command()

        self.base = BaseIngredient.objects.create(
            name="Worker Test Ingredient",
            status="pending",
        )

    def create_task(self, **kwargs):
        defaults = {
            "base_ingredient": self.base,
            "status": "pending",
            "available_at": timezone.now(),
        }
        defaults.update(kwargs)

        return AIAnalysisTask.objects.create(**defaults)

    def test_claim_task(self):
        """Worker pending görevi alıp processing durumuna geçirmeli."""

        task = self.create_task()

        task_id, lease_token = self.command.claim_task(stale_after=600)

        task.refresh_from_db()
        self.base.refresh_from_db()

        self.assertEqual(task_id, task.id)
        self.assertEqual(lease_token, task.lease_token)
        self.assertEqual(task.status, "processing")
        self.assertEqual(task.attempts, 1)
        self.assertIsNotNone(task.locked_at)

        self.assertEqual(self.base.status, "processing")
        self.assertEqual(self.base.attempts, 1)

    @patch(
        "item.management.commands.run_ai_worker.detect_safety",
        return_value=("S", "Safe for cosmetic use."),
    )
    def test_successful_task_processing(self, mock_detect):
        """Başarılı AI sonucu hem görev hem BaseIngredient üzerine yazılmalı."""

        task = self.create_task()

        task_id, lease_token = self.command.claim_task(stale_after=600)
        self.command.process_task(task_id, lease_token)

        task.refresh_from_db()
        self.base.refresh_from_db()

        mock_detect.assert_called_once_with(self.base.name)

        self.assertEqual(task.status, "completed")
        self.assertIsNone(task.locked_at)
        self.assertIsNone(task.lease_token)
        self.assertEqual(self.base.status, "completed")
        self.assertEqual(self.base.safety, "S")
        self.assertEqual(
            self.base.note,
            "Safe for cosmetic use.",
        )
        self.assertIsNotNone(self.base.last_analyzed_at)

    @patch(
        "item.management.commands.run_ai_worker.detect_safety",
        side_effect=RuntimeError("Temporary AI failure"),
    )
    def test_temporary_error_schedules_retry(self, mock_detect):
        """Geçici hata görevi yeniden pending yapmalı."""

        task = self.create_task()

        task_id, lease_token = self.command.claim_task(stale_after=600)
        self.command.process_task(task_id, lease_token)

        task.refresh_from_db()
        self.base.refresh_from_db()

        self.assertEqual(task.status, "pending")
        self.assertEqual(task.attempts, 1)
        self.assertIsNone(task.locked_at)
        self.assertGreater(
            task.available_at,
            timezone.now() + timedelta(seconds=50),
        )

        self.assertEqual(self.base.status, "pending")
        self.assertIn("Temporary AI failure", self.base.error)

    @patch(
        "item.management.commands.run_ai_worker.detect_safety",
        side_effect=AIConfigurationError("Missing API key"),
    )
    def test_configuration_error_is_not_retried(self, mock_detect):
        """Konfigürasyon hatası tekrar denenmeden failed olmalı."""

        task = self.create_task()

        task_id, lease_token = self.command.claim_task(stale_after=600)
        self.command.process_task(task_id, lease_token)

        task.refresh_from_db()
        self.base.refresh_from_db()

        self.assertEqual(task.status, "failed")
        self.assertIsNone(task.locked_at)
        self.assertIn("Missing API key", task.error)

        self.assertEqual(self.base.status, "failed")
        self.assertIn("Missing API key", self.base.error)

    def test_max_attempts_marks_task_failed(self):
        """Maksimum deneme sayısına ulaşan görev failed olmalı."""

        task = self.create_task(
            attempts=5,
            max_attempts=5,
        )

        task_id = self.command.claim_task(stale_after=600)

        task.refresh_from_db()
        self.base.refresh_from_db()

        self.assertIsNone(task_id)
        self.assertEqual(task.status, "failed")
        self.assertIsNone(task.locked_at)

        self.assertEqual(self.base.status, "failed")
        self.assertIn(
            "Maximum AI analysis attempts reached",
            self.base.error,
        )

    def test_stale_processing_task_can_be_reclaimed(self):
        """Uzun süredir kilitli görev yeniden alınabilmeli."""

        task = self.create_task(
            status="processing",
            attempts=1,
            locked_at=timezone.now() - timedelta(minutes=11),
        )

        self.base.status = "processing"
        self.base.save(update_fields=["status"])

        task_id, lease_token = self.command.claim_task(stale_after=600)

        task.refresh_from_db()

        self.assertEqual(task_id, task.id)
        self.assertEqual(task.lease_token, lease_token)
        self.assertEqual(task.status, "processing")
        self.assertEqual(task.attempts, 2)
    
    
    @patch(
        "item.management.commands.run_ai_worker.detect_safety",
        return_value=("R", "New worker result."),
    )
    def test_stale_worker_cannot_overwrite_new_worker_result(self, mock_detect):
        task = self.create_task()

        # First worker claims the task.
        first_task_id, first_token = self.command.claim_task(
            stale_after=600
        )

        # Simulate the first worker becoming stale.
        AIAnalysisTask.objects.filter(pk=task.pk).update(
            locked_at=timezone.now() - timedelta(minutes=11)
        )

        # Second worker reclaims the same task with a new token.
        second_task_id, second_token = self.command.claim_task(
            stale_after=600
        )

        self.assertEqual(first_task_id, second_task_id)
        self.assertNotEqual(first_token, second_token)

        # The old worker must not run its AI analysis.
        self.command.process_task(first_task_id, first_token)
        mock_detect.assert_not_called()

        task.refresh_from_db()
        self.base.refresh_from_db()

        self.assertEqual(task.status, "processing")
        self.assertEqual(task.lease_token, second_token)
        self.assertEqual(self.base.status, "processing")

        # The current worker can complete the task.
        self.command.process_task(second_task_id, second_token)

        task.refresh_from_db()
        self.base.refresh_from_db()

        self.assertEqual(task.status, "completed")
        self.assertIsNone(task.lease_token)
        self.assertEqual(self.base.status, "completed")
        self.assertEqual(self.base.safety, "R")
        self.assertEqual(self.base.note, "New worker result.")
        mock_detect.assert_called_once_with(self.base.name)

    def test_processing_task_with_null_locked_at_can_be_reclaimed(self):
        task = self.create_task(
            status="processing",
            attempts=1,
            locked_at=None,
        )

        self.base.status = "processing"
        self.base.save(update_fields=["status"])

        task_id, lease_token = self.command.claim_task(stale_after=600)

        task.refresh_from_db()
        self.base.refresh_from_db()

        self.assertEqual(task_id, task.id)
        self.assertEqual(task.status, "processing")
        self.assertEqual(task.attempts, 2)
        self.assertEqual(task.lease_token, lease_token)
        self.assertIsNotNone(task.locked_at)
        self.assertEqual(self.base.status, "processing")
    
    def test_heartbeat_refreshes_task_lock(self):
        task = self.create_task()
        task_id, lease_token = self.command.claim_task(stale_after=600)

        old_locked_at = timezone.now() - timedelta(minutes=2)

        AIAnalysisTask.objects.filter(pk=task_id).update(
            locked_at=old_locked_at
        )

        stop_event = Mock()
        stop_event.wait.side_effect = [False, True]

        with patch(
            "item.management.commands.run_ai_worker.close_old_connections"
        ):
            self.command.heartbeat(
                task_id,
                lease_token,
                stop_event,
                interval=0.01,
            )

        task.refresh_from_db()

        self.assertGreater(task.locked_at, old_locked_at)
        self.assertEqual(task.lease_token, lease_token)
        self.assertEqual(task.status, "processing")

    @patch(
        "item.management.commands.run_ai_worker.close_old_connections"
    )
    def test_worker_once_stops_on_database_error(self, mock_close):
        from django.core.management.base import CommandError
        from django.db import DatabaseError

        with patch.object(
            self.command,
            "claim_task",
            side_effect=DatabaseError("Database unavailable"),
        ):
            with self.assertRaises(CommandError):
                self.command.handle(
                    once=True,
                    poll_interval=1,
                    stale_after=600,
                    drain=False,
                    max_runtime=480
                )

    @patch("item.management.commands.run_ai_worker.close_old_connections")
    @patch("item.management.commands.run_ai_worker.time.sleep")
    def test_worker_retries_after_database_error(
        self, mock_sleep, mock_close
    ):
        from django.db import DatabaseError

        with patch.object(
            self.command,
            "claim_task",
            side_effect=[
                DatabaseError("Database unavailable"),
                KeyboardInterrupt,
            ],
        ) as mock_claim:
            self.command.handle(
                once=False,
                poll_interval=2,
                stale_after=600,
                drain=False,
                max_runtime=480
            )

        self.assertEqual(mock_claim.call_count, 2)
        mock_sleep.assert_called_once_with(2)
        self.assertGreaterEqual(mock_close.call_count, 3)

    def test_database_error_is_reraised(self):
        task = self.create_task()
        task_id, lease_token = self.command.claim_task(stale_after=600)

        with patch(
            "item.management.commands.run_ai_worker.detect_safety",
            side_effect=DatabaseError("Database unavailable"),
        ):
            with self.assertRaises(DatabaseError):
                self.command.process_task(task_id, lease_token)
    
    def test_deleted_task_is_ignored(self):
        task = self.create_task()
        task_id = task.pk

        task.delete()

        self.command.process_task(
            task_id,
            lease_token=None,
        )
    
    @patch("item.management.commands.run_ai_worker.detect_safety")
    def test_rate_limit_schedules_retry_after(self, mock_detect):
        """429 hatasında görev, sağlayıcının belirttiği süre ertelenmeli."""

        from ai.exceptions import AIRateLimitError

        retry_after = 7200

        mock_detect.side_effect = AIRateLimitError(
            "Gemini API rate limit exceeded.",
            retry_after=retry_after,
        )

        task = self.create_task()

        task_id, lease_token = self.command.claim_task(
            stale_after=600
        )

        before = timezone.now()

        self.command.process_task(task_id, lease_token)

        after = timezone.now()

        task.refresh_from_db()
        self.base.refresh_from_db()

        self.assertEqual(task.status, "pending")
        self.assertIsNone(task.locked_at)
        self.assertIsNone(task.lease_token)

        self.assertGreaterEqual(
            task.available_at,
            before + timedelta(seconds=retry_after),
        )
        self.assertLessEqual(
            task.available_at,
            after + timedelta(seconds=retry_after),
        )

        self.assertEqual(self.base.status, "pending")
        self.assertIn("AIRateLimitError", task.error)
    
    @patch("item.management.commands.run_ai_worker.close_old_connections")
    def test_drain_stops_after_rate_limit(self, mock_close):
        with patch.object(
            self.command,
            "claim_task",
            return_value=(1, "lease-token"),
        ) as mock_claim:
            with patch.object(
                self.command,
                "process_task",
                side_effect=lambda *_: setattr(
                    self.command,
                    "rate_limit_hit",
                    True,
                ),
            ) as mock_process:
                self.command.handle(
                    once=False,
                    poll_interval=1,
                    stale_after=600,
                    drain=True,
                    max_runtime=480,
                )

        self.assertEqual(mock_claim.call_count, 1)
        mock_process.assert_called_once_with(1, "lease-token")

class BaseIngredientEnqueueTests(TestCase):

    def setUp(self):
        self.base = BaseIngredient.objects.create(
            name="Glycerin",
        )

    def test_new_ingredient_creates_task(self):
        task = enqueue_base_ingredient_analysis(self.base)

        self.assertIsNotNone(task)
        self.assertEqual(task.base_ingredient, self.base)
        self.assertEqual(task.status, "pending")
        self.assertEqual(
            AIAnalysisTask.objects.filter(
                base_ingredient=self.base
            ).count(),
            1,
        )

        self.base.refresh_from_db()
        self.assertEqual(self.base.status, "pending")

    def test_existing_active_task_is_reused(self):
        first_task = enqueue_base_ingredient_analysis(self.base)
        second_task = enqueue_base_ingredient_analysis(self.base)

        self.assertEqual(first_task.pk, second_task.pk)
        self.assertEqual(
            AIAnalysisTask.objects.filter(
                base_ingredient=self.base
            ).count(),
            1,
        )

    def test_completed_ingredient_is_not_enqueued(self):
        self.base.status = "completed"
        self.base.save(update_fields=["status"])

        task = enqueue_base_ingredient_analysis(self.base)

        self.assertIsNone(task)
        self.assertEqual(
            AIAnalysisTask.objects.filter(
                base_ingredient=self.base
            ).count(),
            0,
        )

    def test_processing_task_is_reused(self):
        first_task = enqueue_base_ingredient_analysis(self.base)

        first_task.status = "processing"
        first_task.save(update_fields=["status"])

        second_task = enqueue_base_ingredient_analysis(self.base)

        self.assertEqual(first_task.pk, second_task.pk)
        self.assertEqual(
            AIAnalysisTask.objects.filter(
                base_ingredient=self.base
            ).count(),
            1,
        )

@override_settings(CACHES={
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "browse-cache-test",
    }
})
class BrowseCacheTests(TestCase):

    def test_clear_browse_cache_increments_version(self):
        from item.utils import clear_cache_for_browse

        cache.set("browse_cache_version", "1", timeout=None)

        clear_cache_for_browse()

        self.assertEqual(
            cache.get("browse_cache_version"),
            "2",
        )

    def test_clear_browse_cache_works_without_existing_version(self):
        from item.utils import clear_cache_for_browse

        cache.delete("browse_cache_version")

        clear_cache_for_browse()

        self.assertEqual(
            cache.get("browse_cache_version"),
            "2",
        )

    def test_browse_cache_key_changes_after_invalidation(self):
        cache.set("browse_cache_version", "1", timeout=None)

        old_key = "browse_cache:v1:query=&category=0"
        cache.set(old_key, "old response", timeout=60)

        clear_cache_for_browse()

        new_version = cache.get("browse_cache_version")
        new_key = f"browse_cache:v{new_version}:query=&category=0"

        self.assertEqual(new_version, "2")
        self.assertEqual(cache.get(old_key), "old response")
        self.assertIsNone(cache.get(new_key))
