from django import forms
from django.db import transaction
from .models import Item, Ingredient, Category, BaseIngredient, IngredientAlias
from skinc.validators import validate_uploaded_image

class NewItemForm(forms.ModelForm):
    image = forms.ImageField(
        required=False,
        validators=[validate_uploaded_image],
        help_text="Upload an image file (JPEG, PNG, WEBP) not exceeding 5 MB."
    )
    
    ingredients_text = forms.CharField(
        widget=forms.Textarea(attrs={'class': 'input-classes'}),
        required=False,
        help_text="Enter ingredients separated by semicolons (;)."
    )
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        
        if self.instance.pk:
            ingredients = '; '.join(
                ing.name for ing in self.instance.ingredients.all()
            )
            self.initial['ingredients_text'] = ingredients
            self.initial_ingredients = ingredients
        else:
            self.initial_ingredients = ''

    class Meta:
        model = Item
        fields = ('category', 'brands', 'name', 'ingredients_text', 'description', 'image', 'skintype')
        widgets = {
            'category': forms.Select(attrs={'class': 'input-classes'}),
            'brands': forms.TextInput(attrs={'class': 'input-classes'}),
            'name': forms.TextInput(attrs={'class': 'input-classes'}),
            'description': forms.Textarea(attrs={'class': 'input-classes'}),
            'skintype': forms.TextInput(attrs={'class': 'input-classes'}),
            'image': forms.FileInput(attrs={'class': 'input-classes'}),
        }

    @staticmethod
    def normalize_ingredients(text):
        if not text:
            return set()

        names = []
        seen = set()
        
        for raw_name in text.replace('\n', ';').split(';'):
            name = ' '.join(raw_name.strip().split())
            
            if not name:
                continue
            
            key = name.casefold()
            
            if key not in seen:
                seen.add(key)
                names.append(name)
        
        return names
    
    def save(self, commit=True):
        item = super().save(commit=False)
        
        if not commit:
            self._pending_ingredient_names = self.normalize_ingredients(
                self.cleaned_data.get('ingredients_text', '')
            )
            return item
        
        with transaction.atomic():
            image = self.cleaned_data.get('image')
            if not item.pk:
                item.image = None
                item.save()
            
            if image:
                item.image = image
            
            item.save()
            self.save_ingredients(item)
        
        return item
    
    def save_ingredients(self, item):
        names = self.normalize_ingredients(self.cleaned_data.get('ingredients_text', ''))
        item.ingredients.clear()
        
        ingredients = []
        
        for name in names:
            alias = (
                IngredientAlias.objects
                .select_related('base_ingredient')
                .filter(name__iexact=name)
                .first()
            )
            
            if alias:
                base = alias.base_ingredient
            else:
                base, _ = BaseIngredient.objects.get_or_create(
                    name__iexact=name,
                    defaults={'name': name},
                )
            
            ingredient = (
                Ingredient.objects
                .filter(name__iexact=name)
                .first()
            )
            
            if ingredient is None:
                ingredient = Ingredient.objects.create(
                    name=name,
                    base_ingredient=base,
                )
            elif ingredient.base_ingredient_id != base.id:
                ingredient.base_ingredient = base
                ingredient.save(update_fields=['base_ingredient'])
            
            ingredients.append(ingredient)

        item.ingredients.add(*ingredients)
        
    def save_m2m(self):
        super().save_m2m()

        if hasattr(self, '_pending_ingredient_names'):
            with transaction.atomic():
                self.save_ingredients(self.instance)

class ComparisonForm(forms.Form):
    category = forms.ModelChoiceField(queryset=Category.objects.all(), empty_label="--- Select a category ---")
    item1 = forms.ModelChoiceField(
        queryset=Item.objects.filter(pk__isnull=False), 
        empty_label="--- Select an item ---",
        widget=forms.Select(attrs={'style': 'width: 200px;'}))
    item2 = forms.ModelChoiceField(
        queryset=Item.objects.filter(pk__isnull=False), 
        empty_label="--- Select an item ---",
        widget=forms.Select(attrs={'style': 'width: 200px;'}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        if self.is_bound:  # Check if form is submitted
            category_id = self.data.get('category')
            if category_id:
                try:
                    category = Category.objects.get(pk=category_id)
                    self.fields['item1'].queryset = Item.objects.filter(category=category)
                    self.fields['item2'].queryset = Item.objects.filter(category=category)
                except (ValueError, TypeError, Category.DoesNotExist):
                    pass
    
    def clean(self):
        cleaned_data = super().clean()
        # Optionally, add validation to ensure both items are selected
        item1 = cleaned_data.get('item1')
        item2 = cleaned_data.get('item2')
        if item1 and item2 and item1 == item2:
            raise forms.ValidationError("You cannot compare the same item twice.")
        return cleaned_data
