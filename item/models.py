from django.db import models
from django.db.models import Q

class Category(models.Model):
    name = models.CharField(max_length=200)

    class Meta:
        ordering = ['name']
        verbose_name_plural = 'Categories'

    def __str__(self):
        return self.name

def item_image_upload_to(instance, filename):
    return f"items/{instance.pk}/{filename}"

class Ingredient(models.Model):
    name = models.CharField(max_length=255)
    base_ingredient = models.ForeignKey('BaseIngredient', on_delete=models.SET_NULL, null=True, blank=True)
    safety = models.CharField(
        choices=(('S', "Safe"),
                ('N', "Neutral"),
                ('R', "Risky"),
                ),max_length=1,default='N',blank=True, null=True)
    note = models.TextField(blank=True, null=True)
    status = models.CharField(
        max_length=20,
        choices=[
            ('pending', 'Pending'),
            ('processing', 'Processing'),
            ('completed', 'Completed'),
            ('failed', 'Failed'),
        ],
        default='pending',
        db_index=True,
    )
    attempts = models.PositiveSmallIntegerField(default=0)
    last_analyzed_at = models.DateTimeField(null=True, blank=True)
    error = models.TextField(blank=True, null=True)

    class Meta:
        ordering = ['name']
        verbose_name_plural = 'Ingredients'
        constraints = [
            models.UniqueConstraint(
                models.functions.Lower('name'),
                name='unique_ingredient_name_ci'
            )
        ]

    def __str__(self):
        return self.name

class Item(models.Model):
    category = models.ForeignKey(Category, on_delete=models.CASCADE)
    name = models.CharField(max_length=200)
    description = models.TextField(blank=True, null=True)
    image = models.ImageField(upload_to=item_image_upload_to, blank=True, null=True)
    ingredients = models.ManyToManyField(Ingredient)
    brands = models.CharField(max_length=200, blank=True, null=True)
    skintype = models.CharField(max_length=200, blank=True, null=True)

    def __str__(self):
        return (self.brands or '') + ' ' + self.name

    def calculate_health_score(self):
        ingredients = self.ingredients.select_related('base_ingredient')

        total_count = ingredients.count()     

        analyzed_ingredients = ingredients.filter(
            base_ingredient__status='completed',
            base_ingredient__safety__in=['S', 'R']
        )
        
        safe_count = analyzed_ingredients.filter(
            base_ingredient__safety='S'
        ).count()
        risky_count = analyzed_ingredients.filter(
            base_ingredient__safety='R'
        ).count()
        
        analyzed_count = safe_count + risky_count

        score = (
            round(safe_count / analyzed_count * 100)
            if analyzed_count else None
        )
        
        coverage = (
            round(analyzed_count / total_count * 100)
            if total_count else 0
        )

        return {
            'score': score,
            'safe': safe_count,
            'risky': risky_count,
            'analyzed': analyzed_count,
            'total': total_count,
            'coverage': coverage
        }


class BaseIngredient(models.Model):
    name = models.CharField(max_length=255, unique=True)

    safety = models.CharField(
        choices=(
            ('S', 'Safe'),
            ('N', 'Neutral'),
            ('R', 'Risky'),
        ),
        max_length=1,
        default='N',
        blank=True,
        null=True,
    )
    note = models.TextField(blank=True, null=True)

    status = models.CharField(
        max_length=20,
        choices=[
            ('pending', 'Pending'),
            ('processing', 'Processing'),
            ('completed', 'Completed'),
            ('failed', 'Failed'),
        ],
        default='pending',
        db_index=True,
    )
    attempts = models.PositiveSmallIntegerField(default=0)
    last_analyzed_at = models.DateTimeField(null=True, blank=True)
    error = models.TextField(blank=True, null=True)

    class Meta:
        ordering = ['name']
        constraints = [
            models.UniqueConstraint(
                models.functions.Lower('name'),
                name='unique_base_ingredient_name_ci'
            )
        ]

    def __str__(self):
        return self.name


class IngredientAlias(models.Model):
    name = models.CharField(max_length=255)
    base_ingredient = models.ForeignKey(
        BaseIngredient,
        on_delete=models.CASCADE,
        related_name='aliases'
    )

    class Meta:
        ordering = ['name']
        constraints = [
            models.UniqueConstraint(
                models.functions.Lower('name'),
                name='unique_ingredient_alias_name_ci'
            )
        ]

    def __str__(self):
        return f"{self.name} → {self.base_ingredient.name}"

class AIAnalysisTask(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('processing', 'Processing'),
        ('completed', 'Completed'),
        ('failed', 'Failed'),
    ]

    base_ingredient = models.ForeignKey(
        BaseIngredient,
        on_delete=models.CASCADE,
        related_name='analysis_tasks',
    )
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='pending',
        db_index=True,
    )
    attempts = models.PositiveSmallIntegerField(default=0)
    max_attempts = models.PositiveSmallIntegerField(default=5)
    available_at = models.DateTimeField(db_index=True)
    locked_at = models.DateTimeField(null=True, blank=True)
    lease_token = models.UUIDField(
        null=True,
        blank=True,
        editable=False,
    )
    error = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['created_at']
        indexes = [
            models.Index(
                fields=['status', 'available_at'],
                name='ai_task_status_available_idx',
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['base_ingredient'],
                condition=Q(status__in=['pending', 'processing']),
                name='unique_pending_processing_task_per_base_ingredient'
            )
        ]

    def __str__(self):
        return f"{self.base_ingredient.name} - {self.status}"
