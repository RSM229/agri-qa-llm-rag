import urllib.request
import json

req = urllib.request.Request(
    'http://127.0.0.1:8000/api/auth/delete/Aurora',
    method='DELETE'
)
try:
    response = urllib.request.urlopen(req)
    print(response.read().decode())
except Exception as e:
    print(f'Error: {e}')
