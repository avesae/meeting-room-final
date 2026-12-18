class Error(Exception):
    def __init__(self, status: int, code: str, message: str, details: list | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.details = details or []


def missing():
    return Error(404, "NOT_FOUND", "Объект не найден")


def forbidden():
    return Error(403, "FORBIDDEN", "Нет прав для этой операции")


def unauthorized():
    return Error(401, "UNAUTHORIZED", "Проверьте учётные данные или токен")


def invalid(field, message):
    return Error(422, "VALIDATION_ERROR", message, [
        {"field": field, "issue": "business_rule", "message": message}
    ])


def overlap():
    return Error(409, "SLOT_TAKEN", "Переговорка занята в это время")
