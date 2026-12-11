from django.core.management.base import BaseCommand
from item.models import Ingredient, BaseIngredient
from django.db.models import Q

class Command(BaseCommand):
    help = "Link ingredients to base ingredients using exact normalized matching"

    def handle(self, *args, **kwargs):
        base_ingredients = {
            base.name.strip().casefold(): base 
            for base in BaseIngredient.objects.all()
        }

        linked = 0
        unmatched = 0
        
        ingredients = Ingredient.objects.filter(
            base_ingredient__isnull=True
        )
        
        for ingredient in ingredients:
            normalized_name = ingredient.name.strip().casefold()
            base = base_ingredients.get(normalized_name)
            
            if base:
                ingredient.base_ingredient = base
                ingredient.save(update_fields=['base_ingredient'])
                linked += 1
            else:
                unmatched += 1
                self.stdout.write(
                    f"Unmatched: {ingredient.name}"
                )
        
        self.stdout.write(
            self.style.SUCCESS(
                f"\nLinked: {linked} | Unmatched: {unmatched}"
            )
        )