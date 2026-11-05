"""Negative fixture: dynamic calls and relative imports that produce None callee/module."""
from . import models


class DynamicCallModel:
    def execute(self, method, *args, **kwargs):
        # Calls where func is an expression (e.g. Call, Subscript) have callee=None
        return getattr(self, method)(*args, **kwargs)

    def dispatch(self, handlers, idx):
        return handlers[idx]()
