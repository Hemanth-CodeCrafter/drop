import pytest
from uuid import uuid4

@pytest.fixture
def signed_tokens(monkeypatch):
    from datetime import datetime,timezone,timedelta
    from cryptography.hazmat.primitives.asymmetric import rsa
    from app import main as api
    import jwt,json
    from types import SimpleNamespace
    private=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    public=json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(private.public_key()))
    public.update(kid='test-key',alg='RS256')
    jwk=jwt.PyJWK.from_dict(public)
    issuer='https://test-project.supabase.co/auth/v1'
    monkeypatch.setenv('SUPABASE_URL','https://test-project.supabase.co')
    monkeypatch.setattr(api,'jwks',lambda _:SimpleNamespace(get_signing_key_from_jwt=lambda token:jwk))
    def make(**overrides):
        claims=dict(sub=str(uuid4()),iss=issuer,aud='authenticated',exp=datetime.now(timezone.utc)+timedelta(minutes=5))
        return jwt.encode(claims|overrides,private,algorithm='RS256',headers={'kid':'test-key'})
    return make

