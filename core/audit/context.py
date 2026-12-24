from contextvars import ContextVar

_actor = ContextVar("audit_actor", default=(None, "system"))


def current_actor():
    return _actor.get()


def set_actor(user=None, label=""):
    return _actor.set((user, label or (str(user) if user else "system")))


def reset_actor(token):
    _actor.reset(token)


class ActorMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = request.user if request.user.is_authenticated else None
        token = set_actor(user)
        try:
            return self.get_response(request)
        finally:
            reset_actor(token)
