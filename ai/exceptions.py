class AIError(Exception):
    """Base class for AI-related exceptions."""
    pass

class AIRateLimitError(AIError):
    """Exception raised when the AI service rate limit is exceeded."""
    
    def __init__(self, message, retry_after=None):
        super().__init__(message)
        self.retry_after = retry_after

class AIServiceUnavailableError(AIError):
    """Exception raised when the AI service is unavailable."""
    pass

class AIConfigurationError(AIError):
    """Exception raised for configuration issues with the AI service."""
    pass

class AIResponseError(AIError):
    """Exception raised for unexpected responses from the AI service."""
    pass