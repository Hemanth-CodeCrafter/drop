"""Small synchronous adapter for HTTPX ASGI transport; no Starlette TestClient dependency."""
import asyncio
import httpx

class Client:
    def __init__(self, app): self.app=app
    def request(self, method, path, **kwargs):
        async def run():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),base_url='http://test') as client:
                return await client.request(method,path,**kwargs)
        return asyncio.run(run())
    def get(self,path,**kwargs): return self.request('GET',path,**kwargs)
    def post(self,path,**kwargs): return self.request('POST',path,**kwargs)
    def delete(self,path,**kwargs): return self.request('DELETE',path,**kwargs)
