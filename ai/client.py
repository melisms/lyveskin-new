import logging
import requests
import re
from django.conf import settings
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone
from .exceptions import (
    AIRateLimitError,
    AIServiceUnavailableError,
    AIConfigurationError,
    AIResponseError,
)

logger = logging.getLogger(__name__)

class AIClient:
    def __init__(self):
        self.provider = settings.AI_PROVIDER.lower()
        self.timeout = settings.AI_REQUEST_TIMEOUT
    
    def generate(self, prompt):
        if self.provider == "gemini":
            return self._generate_with_gemini(prompt)
        elif self.provider == "ollama":
            return self._generate_with_ollama(prompt)
        
        raise AIConfigurationError(
            f"Unsupported AI provider: {self.provider}"
        )
    
    def _generate_with_gemini(self, prompt):
        api_key = settings.GEMINI_API_KEY
        if not api_key:
            raise AIConfigurationError(
                "Gemini API key is not configured."
            )
        
        url = (
            "https://generativelanguage.googleapis.com/v1beta/"
            f"models/{settings.GEMINI_MODEL}:generateContent"
        )
        
        payload = {
            "contents": [
                {
                    "parts": [{
                        "text": prompt
                    }]
                }
            ],
            "generationConfig": {
                "temperature": 0.2,
                "maxOutputTokens": 256,
            }
        }
        
        try:
            response = requests.post(
                url,
                params={"key": api_key},
                json=payload,
                timeout=self.timeout
            )
            
            if response.status_code == 429:
                error_details = response.text[:1500]  # Limit to first 1500 characters
                retry_after = None
                
                logger.warning(
                    "Gemini API rate limit response: %s",
                    error_details
                )
                
                retry_header = response.headers.get("Retry-After")
                if retry_header:
                    try:
                        retry_after = float(retry_header)
                    except ValueError:
                        try:
                            retry_date = parsedate_to_datetime(retry_header)
                            
                            if retry_date.tzinfo is None:
                                retry_date = retry_date.replace(tzinfo=timezone.utc)
                                
                            retry_after = (retry_date - datetime.now(timezone.utc)).total_seconds()
                        except (TypeError, ValueError, OverflowError):
                            retry_after = None
                
                if retry_after is None:
                    try:
                        err_msg = response.json().get("error", {}).get("message", "")
                        match = re.search(
                            r"retry\s+in\s+"
                            r"(?:(\d+(?:\.\d+)?)h)?\s*"
                            r"(?:(\d+(?:\.\d+)?)m)?\s*"
                            r"(?:(\d+(?:\.\d+)?)s)?",
                            err_msg,
                            re.IGNORECASE,
                        )
                        if match:
                            hours = float(match.group(1) or 0)
                            minutes = float(match.group(2) or 0)
                            seconds = float(match.group(3) or 0)
                            retry_after = (hours * 3600 + minutes * 60 + seconds)
                    except (ValueError, AttributeError, TypeError):
                        retry_after = None
                
                if retry_after is not None:
                    retry_after = max(1, int(retry_after))
                
                raise AIRateLimitError(
                    "Gemini API rate limit exceeded.",
                    retry_after=retry_after
                )
            
            if response.status_code == 503:
                raise AIServiceUnavailableError(
                    "Gemini is temporarily unavailable."
                )
            
            if response.status_code in (401, 403):
                raise AIConfigurationError(
                    "Invalid Gemini API key or insufficient permissions."
                )
            
            response.raise_for_status()
            data = response.json()
            
            return data["candidates"][0]["content"]["parts"][0]["text"]
        
        except requests.Timeout as e:
            raise AIServiceUnavailableError(
                "Request to Gemini timed out."
            ) from e
        
        except requests.RequestException as e:
            logger.exception("Gemini API request failed.")
            raise AIServiceUnavailableError(
                "Gemini API request failed."
            ) from e
        
        except (KeyError, IndexError, TypeError) as e:
            raise AIResponseError(
                "Unexpected response structure from Gemini."
            ) from e
    
    def _generate_with_ollama(self, prompt):
        payload = {
            "model": settings.OLLAMA_MODEL,
            "prompt": prompt,
            "stream": False,
        }
        
        try:
            response = requests.post(
                settings.OLLAMA_API_URL,
                json=payload,
                timeout=self.timeout,
            )

            response.raise_for_status()

            data = response.json()
            return data["response"]

        except requests.Timeout as exc:
            raise AIServiceUnavailableError(
                "Ollama request timed out."
            ) from exc

        except requests.RequestException as exc:
            logger.exception("Ollama request failed.")
            raise AIServiceUnavailableError(
                "Ollama request failed."
            ) from exc

        except (KeyError, TypeError) as exc:
            raise AIResponseError(
                "Ollama returned an invalid response."
            ) from exc

def get_ai_client():
    return AIClient()
