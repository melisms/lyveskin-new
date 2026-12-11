class AIError(Exception):
    """Base class for AI-related exceptions."""
    pass

class AIRateLimitError(AIError):
    """Exception raised when the AI service rate limit is exceeded."""
    pass

class AIServiceUnavailableError(AIError):
    """Exception raised when the AI service is unavailable."""
    pass

class AIConfigurationError(AIError):
    """Exception raised for configuration issues with the AI service."""
    pass

class AIResponseError(AIError):
    """Exception raised for unexpected responses from the AI service."""
    pass