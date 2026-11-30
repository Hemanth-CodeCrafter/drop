"""Immutable operation presets; normalized name is the business operation identity."""
from hashlib import sha256
import json
import re
from string import Formatter
from .generation import OperationSpec, SINGLE, GROUP, ROLES
from .naming import normalize_name
from .errors import DomainError, INVALID_GENERATION_REQUEST


def invalid(message):
    raise DomainError(INVALID_GENERATION_REQUEST, message)


def custom_spec(data):
    name = ' '.join(data['name'].split())
    pattern = data['pattern']
    roles = tuple(normalize_name(r).replace(' ', '_') for r in data.get('role_keys', []))
    if not name or len(name) > 200 or not normalize_name(name):
        invalid('Enter a task type (1–200 characters)')
    if pattern not in (SINGLE, GROUP, ROLES):
        invalid('Unknown generation pattern')
    reserved = {'operation', 'materials', 'workstation'}
    if pattern == ROLES:
        if not 2 <= len(roles) <= 30 or len(set(roles)) != len(roles) or any(r in reserved or not re.fullmatch(r'[a-z][a-z0-9_]{0,63}', r) for r in roles):
            invalid('Use 2–30 distinct role names (letters, digits, underscores; no reserved names)')
    elif roles:
        invalid('Roles are only supported for role-based tasks')
    template = (data.get('title_template') or '{operation} {materials}').strip()
    if not template or len(template) > 1000:
        invalid('Invalid title template length')
    try:
        fields = []
        for _, field, spec, conversion in Formatter().parse(template):
            if field is not None:
                if field not in reserved.union(roles) or spec or conversion:
                    raise ValueError()
                fields.append(field)
        if 'operation' not in fields or ('materials' not in fields and (not roles or not set(roles).issubset(fields))):
            raise ValueError()
    except ValueError:
        invalid('Title must include {operation} and {materials} or every named role; only supported placeholders are allowed')
    key = json.dumps([normalize_name(name), pattern, roles, template], ensure_ascii=False, separators=(',', ':'))
    return OperationSpec('CUSTOM_' + sha256(key.encode()).hexdigest(), name, pattern, 2, roles, template)


def signature_key(signature):
    """Named roles are identities, not UI ordering. Keep legacy stored signatures intact."""
    try:
        pattern, values = json.loads(signature)
        if pattern == ROLES:
            return json.dumps([pattern, sorted((normalize_name(r).replace(' ', '_'), n) for r, n in values)], ensure_ascii=False, separators=(',', ':'))
    except (ValueError, TypeError, AttributeError):
        pass
    return signature
