from django.test import RequestFactory
from django.utils.cache import get_cache_key
from django.core.cache import cache
from django.urls import reverse
from ai.client import get_ai_client
import logging
from ai.exceptions import AIResponseError

logger = logging.getLogger(__name__)

def get_me_queryset(category):
    valid_categories = {
        'sunscreen': 'Sunscreen',
        'moisturizer': 'Moisturizer',
        'cleanser': 'Cleanser',
        'serum': 'Serum',
        'mask': 'Mask',
        "lip care": "Lip Care"
    }

    category_name = valid_categories.get(category.lower())
    from .models import Item
    if category_name:
        return Item.objects.filter(category__name=category_name)
    return Item.objects.none()

def detect_safety(name):
    # prompt = (
    #     f"Classify the safety of this ingredient as 'S' (Safe), 'R' (Risky), or 'N' (Neutral). "
    #     f"Also provide a brief note explaining the decision. "
    #     f"Format your response exactly like this:\n"
    #     f"Safety: <S|R|N>\nNote: <explanation>\n"
    #     f"Ingredient: {name}"
    # )
    
    prompt = f"""
        You are an assistant specializing in cosmetic ingredient safety.

        Evaluate the following ingredient specifically for its use in
        topical cosmetic and skincare formulations.

        Ingredient: {name}

        Classification rules:
        - S (Safe): Generally considered low concern when used appropriately
        in cosmetic formulations.
        - R (Risky): Has recognized safety concerns, significant irritation
        or sensitization potential, or relevant restrictions depending on
        concentration or conditions of use.
        - N (Neutral): Available evidence is insufficient, mixed, or the
        safety assessment depends strongly on concentration, formulation,
        or conditions of use.

        Important instructions:
        1. Evaluate cosmetic use only. Do not discuss food packaging,
        industrial applications, or unrelated uses.
        2. Consider skin irritation, sensitization, phototoxicity,
        comedogenicity where relevant, and known cosmetic use restrictions.
        3. Do not assume that an ingredient contains BPA, phthalates,
        or other contaminants without specific evidence.
        4. Do not invent regulatory approvals, studies, or health risks.
        5. Distinguish a potential hazard from the actual risk at typical
        cosmetic concentrations.
        6. If reliable information is insufficient, classify as N.
        7. Keep the explanation brief, factual, and specific to this ingredient.
        8. This is an informational estimate, not a clinically validated
        safety assessment.

        Return exactly two lines:
        Safety: <S|R|N>
        Note: <brief explanation>
    """

    try:
        client = get_ai_client()
        text = client.generate(prompt)
        
        safety = None
        note = ""

        for line in text.splitlines():
            line = line.strip()
            
            if line.upper().startswith("SAFETY:"):
                safety = line.split(":", 1)[1].strip().upper()
                
            elif line.upper().startswith("NOTE:"):
                note = line.split(":", 1)[1].strip()

        if safety:
            safety = safety[:1]  # Take only the first character
            if safety in ['S', 'R', 'N'] and note:
                return safety, note
        
        raise AIResponseError(
            f"Invalid safety analysis response for ingredient: {name}"
        )

    except Exception:
        logger.exception("Ingredient safety analysis failed.")
        raise

def analyze_base_ingredient(ingredient, force=False):
    from django.utils import timezone
    from .models import BaseIngredient, Ingredient, IngredientAlias

    # Determine the BaseIngredient instance from the provided ingredient    
    if isinstance(ingredient, BaseIngredient):
        base = ingredient
    elif isinstance(ingredient, Ingredient):
        base = ingredient.base_ingredient

        if base is None:
            ingredient_name = ingredient.name.strip()
            
            alias = IngredientAlias.objects.select_related('base_ingredient').filter(
                name__iexact=ingredient_name
            ).first()
            
            if alias:
                base = alias.base_ingredient
            else:
                base, _ = BaseIngredient.objects.get_or_create(
                    name=ingredient_name
                )
                
            ingredient.base_ingredient = base
            ingredient.save(update_fields=["base_ingredient"])
    else:
        raise TypeError(
            "Expected Ingredient or BaseIngredient instance."
        )

    # If the base ingredient has already been analyzed and is completed, we skip re-analysis unless 'force' is True.
    if base.status == "completed" and not force:
        return base

    # Devam eden analizleri tekrar başlatma.
    if base.status == "processing":
        return base

    base.status = "processing"
    base.attempts += 1
    base.error = ""
    base.save(update_fields=["status", "attempts", "error"])

    safety, note = detect_safety(base.name)

    if safety is None or note is None:
        base.status = "failed"
        base.error = "AI analysis failed or returned an invalid response."
    else:
        base.safety = safety
        base.note = note
        base.status = "completed"
        base.last_analyzed_at = timezone.now()
        base.error = ""

    base.save()

    return base

def clear_cache_for_detail(request, pk):
    rf = RequestFactory()
    path = reverse('item:detail', kwargs={'pk': pk})
    fake_request = rf.get(
        path,
        HTTP_HOST=request.get_host(),
        secure=request.is_secure(),
    )
    fake_request.user = request.user
    key = get_cache_key(fake_request)
    if key:
        cache.delete(key)

def clear_cache_for_browse():
    from django.core.cache import cache
    try:
        cache_version = cache.get("browse_cache_version", "1")
        new_version = str(int(cache_version) + 1)
        cache.set("browse_cache_version", new_version, timeout=None)
    except Exception as e:
        logger.exception("Browse cache invalidation failed.")

def clear_cache_for_comparison(request, item_id1, item_id2):
    rf = RequestFactory()
    path = reverse(
        'item:comparison_page', 
        kwargs={'item_id1': item_id1, 'item_id2': item_id2}
    )
    fake_request = rf.get(
        path,
        HTTP_HOST=request.get_host(),
        secure=request.is_secure(),
    )
    fake_request.user = getattr(request, 'user', None)
    key = get_cache_key(fake_request, method='GET')
    if key:
        cache.delete(key)
        return True
    return False

def enqueue_base_ingredient_analysis(base_ingredient):
    from django.db import transaction
    from django.utils import timezone
    from .models import BaseIngredient, AIAnalysisTask

    with transaction.atomic():
        base = BaseIngredient.objects.select_for_update().get(
            pk=base_ingredient.pk
        )

        if base.status == "completed":
            return None

        active_task = AIAnalysisTask.objects.filter(
            base_ingredient=base,
            status__in=["pending", "processing"],
        ).first()

        if active_task:
            return active_task

        base.status = "pending"
        base.save(update_fields=["status"])

        return AIAnalysisTask.objects.create(
            base_ingredient=base,
            available_at=timezone.now(),
        )