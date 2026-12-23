"""A pretend Mac for the tests."""


class FakeNative:
    """Remembers what it was asked and behaves like the overlay."""

    def __init__(self):
        self.calls, self.els, self.clip = [], {}, {"change": 1, "secret": False, "image": False, "text": "old text"}

    async def call(self, op, timeout=5, **a):
        self.calls.append((op, a))
        if op in ("pop", "text"):
            i = f"el{len(self.els) + 1}"
            self.els[i] = {"id": i, "name": a.get("name", "text"), "x": a.get("x", 1500), "y": a.get("y", 44), "w": 100, "h": 100, "visible": True}
            return self.els[i]
        if op == "list":
            return {"elements": list(self.els.values())}
        if op == "move":
            self.els[a["el"]].update(x=a["x"], y=a["y"])
            return self.els[a["el"]]
        if op == "clear":
            n = len(self.els)
            self.els = {}
            return {"closed": n}
        return {"bounds": {"w": 1728, "h": 1117}, "perms": {"screen": True, "accessibility": True}, "clipboard": self.clip,
                "apps": {"apps": [{"name": "Safari", "path": "/Applications/Safari.app", "hidden": False}, {"name": "WezTerm", "path": "/Applications/WezTerm.app", "hidden": False}]},
                "caret": {"app": "Notes", "certain": True}, "type": {"app": "Notes", "verified": True}}.get(op, {})
