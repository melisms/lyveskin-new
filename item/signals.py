import logging
from django.db.models.signals import post_save,m2m_changed
from django.dispatch import receiver
from django.contrib.auth.models import User
from .models import Item, Ingredient
from users.models import UserProfile

logger = logging.getLogger(__name__)

@receiver(m2m_changed, sender=Item.ingredients.through)
def format_and_check_ingredients(sender, instance, action, reverse, model, pk_set, **kwargs):
    if action != 'post_add' or reverse:
        return
    
    if not pk_set:
        return
    
    logger.info("Ingredients added to item: %s", instance.name)
    ingredients = Ingredient.objects.filter(pk__in=pk_set)

    for ingredient in ingredients:
        formatted_name = ' '.join(
            word.capitalize() for word in ingredient.name.split()
        )
        
        if ingredient.name == formatted_name:
            continue
        
        existing = Ingredient.objects.filter(name=formatted_name).exclude(pk=ingredient.pk).first()

        if existing:
            instance.ingredients.remove(ingredient)
            instance.ingredients.add(existing)
            logger.debug("Replaced ingredient '%s' with existing formatted '%s'", ingredient.name, formatted_name)
            continue
            
        ingredient.name = formatted_name
        ingredient.save(update_fields=['name'])


@receiver(post_save, sender=User)
def create_profile(sender, instance, created, **kwargs):
    if created:
        UserProfile.objects.create(user=instance)



