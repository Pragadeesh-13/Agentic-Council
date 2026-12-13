class CouncilExecutionError(RuntimeError):
    """Explicit public run termination, without exposing provider request secrets."""
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.public_message = message
