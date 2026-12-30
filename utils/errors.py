class UserError(Exception):
    """Something the person can fix. The message is shown to them as it is."""


class ApiError(UserError):
    """RhythmTyper's API didn't give us an answer."""


class NotFound(ApiError):
    pass


class BadRequest(ApiError):
    pass
