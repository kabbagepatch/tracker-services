from fastapi import FastAPI
from fastapi.testclient import TestClient

from ..content_length import MAX_BODY_BYTES, ContentLengthMiddleware

app = FastAPI()
app.add_middleware(ContentLengthMiddleware)

@app.get("/")
def read():
    return {}

@app.post("/")
def write(data: dict):
    return data

client = TestClient(app)

def test_allows_small_body():
    assert client.post("/", json={"a": 1}).json() == {"a": 1}

def test_allows_get_without_length():
    assert client.get("/").status_code == 200

def test_body_size_boundary():
    padding = MAX_BODY_BYTES - len(b'{"a":""}')
    assert client.post("/", content=b'{"a":"' + b"x" * padding + b'"}', headers={"content-type": "application/json"}).status_code == 200
    assert client.post("/", content=b'{"a":"' + b"x" * (padding + 1) + b'"}', headers={"content-type": "application/json"}).status_code == 413

def test_rejects_chunked_body():
    assert client.post("/", content=iter([b'{"a":', b"1}"])).status_code == 411
