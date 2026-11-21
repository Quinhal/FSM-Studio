"""Public errors contain stable codes and safe messages, never provider secrets."""


class AppError(Exception):
    def __init__(self, status: int, code: str, message: str, details: object = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.details = details
