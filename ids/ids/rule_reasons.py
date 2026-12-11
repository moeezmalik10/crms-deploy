"""Why a rule fired: the rule's name and the field it matched in.

The matched text is never returned, because it can be part of a password and reasons are saved
to the intrusion log.
"""
import re

from ids.sql_detector import SQL_PATTERNS
from ids.xss_detector import XSS_PATTERNS

SQL_NAMES = ["OR/AND condition", "UNION SELECT", "DROP TABLE", "INSERT INTO",
             "DELETE FROM", "UPDATE ... SET", "SQL comment (--)"]
XSS_NAMES = ["script tag", "javascript: link", "onerror handler", "onload handler",
             "iframe tag", "img tag", "svg tag"]


def _reasons(kind, patterns, names, fields):
    found = [
        {"feature": f"{kind} rule: {name}", "contribution": None, "value": field}
        for field, text in fields.items()
        for pattern, name in zip(patterns, names)
        if re.search(pattern, text, re.IGNORECASE)
    ]
    return found[:3]


def sql_reasons(email, password):
    return _reasons("SQL", SQL_PATTERNS, SQL_NAMES, {"email": email, "password": password})


def xss_reasons(email, password):
    return _reasons("XSS", XSS_PATTERNS, XSS_NAMES, {"email": email, "password": password})
