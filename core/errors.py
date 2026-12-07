class ServiceError(Exception):
    """An expected, user-facing error (bad input, conflict, missing row)."""

    status_code = 400

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class NotFound(ServiceError):
    status_code = 404


class Conflict(ServiceError):
    status_code = 409
