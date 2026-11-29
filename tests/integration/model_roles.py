"""A model for the router only. A graph test about the router must not also hand the same scripted model to the answerer (B6)."""


def router_only(llm):
    return lambda role: llm(role) if role == "router" else None
