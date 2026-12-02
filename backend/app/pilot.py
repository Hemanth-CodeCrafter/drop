"""Explicit trusted-device pilot. No identity verification; never deploy behind a proxy."""
import os
from uuid import UUID, uuid4, uuid5
from fastapi import HTTPException, Request
from sqlalchemy import select, func, text
from . import models as m, services as s
from .domain.naming import normalize_name

NAMESPACE = UUID('f7489c38-b3f8-48a1-b835-a62381e38eac')
ORIGIN = 'http://127.0.0.1:5173'
HOST = '127.0.0.1:8000'

def enabled():
    return os.getenv('DROP_LOCAL_PILOT') == '1'

def require_local(request: Request):
    if not enabled():
        raise HTTPException(404, 'Local pilot disabled')
    if (not request.client or request.client.host != '127.0.0.1'
            or request.headers.get('host') != HOST
            or request.headers.get('origin') != ORIGIN
            or any(h in request.headers for h in ('forwarded','x-forwarded-for','x-forwarded-host','x-forwarded-proto','x-real-ip'))):
        raise HTTPException(403, 'Local pilot requires direct loopback access')

def marker(ident):
    return uuid5(NAMESPACE, str(ident))

def is_profile(row):
    return (row['role'] == 'operator' and row['auth_user_id'] == marker(row['id'])
            and row['operator_code'] == 'PILOT-' + row['id'].hex)

def public_profile(row):
    return {k:row[k] for k in ('id','display_name','operator_code','role','is_active')}

def profiles(db):
    rows = s.rows(db, select(m.user).where(m.user.c.role == 'operator', m.user.c.operator_code.startswith('PILOT-')).order_by(m.user.c.display_name))
    return [row for row in rows if is_profile(row)]

def register(db, name):
    name = ' '.join(name.split())
    if not normalize_name(name): s.fail('INVALID_REQUEST','Name cannot be blank')
    db.execute(select(func.pg_advisory_xact_lock(3190311)))
    for row in profiles(db):
        if normalize_name(row['display_name']) == normalize_name(name):
            if not row['is_active']: s.fail('UNAUTHORIZED_ACTION','Operator inactive')
            return public_profile(row)
    ident=uuid4()
    row=dict(db.execute(text('SELECT * FROM "drop".register_local_profile(:ident, :auth, :name)'),{'ident':ident,'auth':marker(ident),'name':name}).mappings().one())
    s.audit(db,row,None,'register_local_operator',m.user,ident,None,public_profile(row))
    return public_profile(row)
