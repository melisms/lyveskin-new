from django.test import TestCase
from django.urls import reverse
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from unittest.mock import patch

from item.models import (
    Category,
    Item,
    Ingredient,
    BaseIngredient,
    IngredientAlias,
)
from item.forms import NewItemForm
from item.utils import analyze_base_ingredient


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
    @patch("item.views.analyze_base_ingredient")
    def test_create_item(self, mock_analyze, mock_detail_cache, mock_browse_cache):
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
        self.assertEqual(mock_analyze.call_count, 2)
        mock_detail_cache.assert_called_once()
        mock_browse_cache.assert_called_once()

        self.assertRedirects(
            response,
            reverse("item:detail", kwargs={"pk": item.pk}),
            fetch_redirect_response=False,
        )

    @patch("item.views.clear_cache_for_browse")
    @patch("item.views.clear_cache_for_detail")
    @patch("item.views.analyze_base_ingredient")
    def test_edit_item(self, mock_analyze, mock_detail_cache, mock_browse_cache):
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
        self.assertEqual(mock_analyze.call_count, 2)

        mock_detail_cache.assert_called_once()
        mock_browse_cache.assert_called_once()

        self.assertRedirects(
            response,
            reverse("item:detail", kwargs={"pk": item.pk}),
            fetch_redirect_response=False,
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