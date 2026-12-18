"""The synthetic profile generator now ships with the engine (Demo Mode uses it); the
evaluation keeps importing it from here."""

from talentlens_engine.demo.synthetic import (  # noqa: F401
    CEFR,
    CURRENT_COUNTRIES,
    EMPLOYERS,
    GULF,
    NEXT_ROLE,
    ROLE_EMPLOYERS,
    ROLES,
    TODAY,
    Truth,
    generate,
    load,
    truth_json,
)
