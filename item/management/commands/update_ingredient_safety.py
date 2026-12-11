from django.core.management.base import BaseCommand
from item.models import BaseIngredient, IngredientAlias
from item.utils import analyze_base_ingredient

class Command(BaseCommand):
    help = 'Update safety information for BaseIngredient records'
    
    def add_arguments(self, parser):
        parser.add_argument(
            '--limit',
            type=int,
            default=None,
            help='Analyze only a limited number of base ingredients.'
        )
        
        parser.add_argument(
            '--force',
            action='store_true',
            help='Re-analyze completed BaseIngredient records.'
        )
        
        parser.add_argument(
            '--name',
            type=str,
            default=None,
            help='Analyze a specific BaseIngredient by name.'
        )

    def handle(self, *args, **options):        
        name = options.get('name')
        
        if name:
            base_ingredients = BaseIngredient.objects.all()
            
            alias = IngredientAlias.objects.select_related('base_ingredient').filter(name__iexact=name).first()
            
            if alias:
                base_ingredients = base_ingredients.filter(
                    id=alias.base_ingredient.id
                )
            else:
                base_ingredients = base_ingredients.filter(
                    name__iexact=name
                )
        else:
            base_ingredients = BaseIngredient.objects.filter(
                ingredient__isnull=False
            ).distinct()
        
        if not options.get('force'):
            base_ingredients = base_ingredients.filter(
                status__in=['pending', 'failed']
            )
        else:
            base_ingredients = base_ingredients.exclude(
                status__in=['processing']
            )
        
        limit = options.get('limit')
        if limit is not None:
            base_ingredients = base_ingredients[:limit]
        
        total = base_ingredients.count()
        
        self.stdout.write(
            f"Analyzing {total} base ingredients..."
        )

        for base in base_ingredients:
            try:
                analyze_base_ingredient(
                    base, 
                    force=options.get('force', False)
                )
                
                base.refresh_from_db()
                
                self.stdout.write(
                    f"ID={base.id} | {base.name}: "
                    f"Status={base.status}, Safety={base.safety}"
                )
            
            except Exception as e:
                base.status = 'failed'
                base.error = str(e)
                base.save(update_fields=['status', 'error'])
                
                self.stdout.write(
                    self.style.ERROR(
                        f"Error analyzing {base.name}: {e}"
                    )
                )
        
        self.stdout.write(
            self.style.SUCCESS(
                "Update complete."
            )
        )