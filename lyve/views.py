import os

from django.shortcuts import render
from item.models import Category, Item, Ingredient
from django.contrib.auth.models import User
import requests
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
import json
import logging
import difflib
from django.core.cache import cache
from django.views.decorators.cache import cache_page
from django.conf import settings
cache_time = 60 * 10

def home(request):
    return render(request, "lyve/home.html")
@cache_page(cache_time)
def about(request):
    return render(request, "lyve/about.html")
@cache_page(cache_time)
def labeling(request):
    return render(request, "lyve/labeling.html")

@cache_page(cache_time)
def products(request):
    items = Item.objects.all()
    categories = Category.objects.all()
    categorized_items = {category: [] for category in categories}
    for item in items:
        categorized_items[item.category].append(item)

    return render(request, "lyve/products.html",{
        'categories': categories,
        'items': items,
        'categorized_items': categorized_items,
    })

from django.core.paginator import Paginator
@cache_page(cache_time)
def ingredients(request):
    ingredient_list = Ingredient.objects.select_related(
        'base_ingredient'
    ).all()

    
    paginator = Paginator(ingredient_list, 100)  
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    return render(request, "lyve/ingredients.html", {
        'page_obj': page_obj,
        'is_paginated': page_obj.has_other_pages(),  
        'ingredients': page_obj.object_list,  
    })

@cache_page(cache_time)
def ingredients_view(request, letter=None):
    ingredients = Ingredient.objects.select_related(
        'base_ingredient'
    )
    
    if letter:
        ingredients = ingredients.filter(name__istartswith=letter.upper())

    return render(request, 'lyve/ingredients.html', {
        'ingredients': ingredients, 
        'letter': letter
    })

@cache_page(cache_time)
def compare(request):
    return render(request, "lyve/compare.html")
@cache_page(cache_time)
def skintype(request):
    return render(request, "lyve/skintype.html")
@cache_page(cache_time)
def skincareroutine(request):
        return render(request, "lyve/skincareroutine.html")
def test(request):
        return render(request, "users/test.html")
    
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.core.cache import cache
from django.contrib.auth import get_user_model
import json, requests, difflib, logging

User = get_user_model()
SESSION_CHAT_HISTORY_KEY = 'ollama_chat_history'
OLLAMA_API_URL = os.getenv(
    "OLLAMA_API_URL",
    "http://host.docker.internal:11434/api/generate"
)

LLM_API_URL = (
    "https://generativelanguage.googleapis.com/v1beta/"
    "models/gemini-3.8-flash:generateContent"
)

LLM_API_KEY = os.getenv("LLM_API_KEY")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "mistral")

def get_chat_history(session):
    return session.get(SESSION_CHAT_HISTORY_KEY, [])

def add_to_chat_history(session, user_input, model_response):
    history = get_chat_history(session)
    history.append({'user': user_input, 'bot': model_response})
    session[SESSION_CHAT_HISTORY_KEY] = history
    session.modified = True

def cache_ollama_answer(question, answer):
    cache_key = f"ollama_response:{question}"
    cache.set(cache_key, answer, timeout=600)

    # Track cached keys in a set stored in cache
    keys = cache.get('ollama_cached_questions', set())
    keys.add(cache_key)
    cache.set('ollama_cached_questions', keys, timeout=None)
    
import random

def serialize_items(items):
    product_data = []
  
    items_list = list(items)
 
    random.shuffle(items_list)
    
    for item in items_list:
        image_url = getattr(item.image, 'url', None) if hasattr(item, 'image') else None
        if not image_url:
            image_url = item.image if isinstance(item.image, str) else '/static/images/product-placeholder.jpg'
        product_data.append({
            'id': item.id,
            'name': item.name,
            'image': image_url,
            'url': f"/items/{item.id}/"
        })
    return product_data

def build_prompt(session, question):
    history = get_chat_history(session)
    formatted = "\n".join([f"User: {msg['user']}\nAssistant: {msg['bot']}" for msg in history])
    return f"""
    You are a helpful assistant for a skincare product website.
    Answer the user's question concisely and clearly.
    {formatted}
    User: {question}
    Assistant:
    """

@csrf_exempt
def ask_ollama(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'POST method required'})

    try:
        try:
            body = json.loads(request.body)
        except json.JSONDecodeError:
            return JsonResponse({
                'answer': "I couldn't understand your message. Could you please try again?"
            }, status=400)

        question = body.get('question', '').lower()
        words = question.split()
        cache_key = f"ollama_response:{question}"

        if cached_answer := cache.get(cache_key):
            return JsonResponse({'answer': cached_answer})

       
        if len(words) >= 2:
            items = cache.get("items_name_list")
            if not items:
                from item.models import Item  
                items = list(Item.objects.values("id", "name"))
                cache.set("items_name_list", items, 600)

            for item in items:
                item_words = item['name'].lower().split()
                if sum(1 for w in item_words if w in words) >= 3:
               
               
                    from item.models import Item  
                    product_item = Item.objects.filter(id=item['id']).first()
                    if product_item:
                        return JsonResponse({
                            'answer': f"Here is the {item['name']} you asked about:",
                            'product_results': True,
                            'category': 'Product Search',
                            'products': serialize_items([product_item])
                        })
                    else:
                        return JsonResponse({
                            'answer': f"Sorry, I couldn't find the product you're looking for."
                        })

       
        category_keywords = {
            "lip care": "Lip Care", 
            "tonic": "Tonic",
            "cleanser": "Cleanser", 
            "moisturizer": "Moisturizer",
            "serum": "Serum", 
            "sunscreen": "Sunscreen",
        }

        for keyword, category_name in category_keywords.items():
            if keyword in question:
                from item.models import Item
                items = Item.objects.filter(category__name__icontains=category_name)[:10]
                if items.exists():
                    return JsonResponse({
                        'answer': f"We have the following {category_name.lower()} products:",
                        'product_results': True,
                        'category': category_name,
                        'products': serialize_items(items)
                    })
                else:
                    answer = f"Sorry, we don't currently have any {category_name.lower()} products listed."
                    cache_ollama_answer(question, answer)
                    return JsonResponse({'answer': answer})

      
        if any(w in question for w in ['items', 'products']) and len(words) >= 3:
            from item.models import Item
            items = Item.objects.all()[:10]
            if items.exists():
                return JsonResponse({
                    'answer': "Here are some of our products:",
                    'product_results': True,
                    'category': 'Our Products',
                    'products': serialize_items(items)
                })
            else:
                answer = "Sorry, we don't have any products listed currently."
                cache_ollama_answer(question, answer)
                return JsonResponse({'answer': answer})

      
        if "profile" in question and request.user.is_authenticated:
            return JsonResponse({
                "answer": "Redirecting to your profile page.",
                "redirect": f"/profile/{request.user.id}/"
            })

      
        if "profile" in words:
            possible_names = [w for w in words if w != "profile"]
            if possible_names:
                usernames = cache.get("all_usernames")
                if not usernames:
                    usernames = list(User.objects.values_list('username', flat=True))
                    cache.set("all_usernames", usernames, 600)

                for name in possible_names:
                    matches = difflib.get_close_matches(name, [u.lower() for u in usernames], n=1, cutoff=0.7)
                    if matches:
                        matched_user = User.objects.get(username__iexact=matches[0])
                        return JsonResponse({
                            "answer": f"Redirecting to {matched_user.username}'s profile page.",
                            "redirect": f"/profile/{matched_user.id}/"
                        })
                        
        prompt = build_prompt(request.session, question)
        try:    
            if not settings.DEBUG:
                api_key = os.getenv("LLM_API_KEY")
                if not api_key:
                    raise ValueError("LLM_API_KEY is not configured.")
                
                response = requests.post(
                    LLM_API_URL,
                    headers={
                        "x-goog-api-key": api_key,
                        "Content-Type": "application/json",
                    },
                    json={
                        "contents": [
                            {
                                "role": "user",
                                "parts": [{"text": prompt}],
                            }
                        ],
                        "generationConfig": {
                            "temperature": 0.7,
                            "maxOutputTokens": 1024,
                        },
                    },
                    timeout=90,
                )
                response.raise_for_status()
                if response.status_code != 200:
                    print("Gemini API error:", response.status_code, response.text[:2000])
                
                data = response.json()
                
                answer = "".join(
                    part.get("text", "")
                    for part in data.get("candidates", [{}])[0]
                    .get("content", {})
                    .get("parts", [])
                ) or "I couldn't generate a response just now. Could you try asking again?"
            else:
                response = requests.post(
                    OLLAMA_API_URL,
                    json={
                        "model": OLLAMA_MODEL,
                        "prompt": prompt,
                        "stream": False,
                    },
                    timeout=90
                )
                response.raise_for_status()
                data = response.json()
                answer = data.get("response", "I couldn't generate a response just now. Could you try asking again?")
        
        except requests.exceptions.HTTPError as e:
            status_code = e.response.status_code if e.response is not None else None

            logging.getLogger(__name__).error(
                "LLM HTTP error (status=%s): %s",
                status_code,
                e,
                exc_info=True
            )

            if status_code == 429:
                message = (
                    "I'm receiving too many requests right now. "
                    "Please try again a little later."
                )
            else:
                message = (
                    "I'm having a little trouble connecting right now. "
                    "Please try again in a moment."
                )

            return JsonResponse({'answer': message})
        
        except requests.exceptions.RequestException as e:
            logging.getLogger(__name__).error("LLM request failed: %s", e)
            return JsonResponse({
                "answer": (
                    "I'm having a little trouble connecting right now. "
                    "Please try again in a moment."
                )
            })

        except ValueError as e:
            logging.getLogger(__name__).error("LLM configuration error: %s", e)
            return JsonResponse({
                "answer": "I'm temporarily unable to respond. Please try again later."
            })
        
        add_to_chat_history(request.session, question, answer)
        cache_ollama_answer(question, answer)
        return JsonResponse({'answer': answer})

    except Exception as e:
        logging.getLogger(__name__).error("Unexpected error in ask_ollama", exc_info=True)
        return JsonResponse({'answer': 'Something went wrong while processing your message. Please try again.'})

