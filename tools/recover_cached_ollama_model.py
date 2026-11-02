"""Re-register existing Qwen weights/template offline; preserve the original manifest."""
import json
from pathlib import Path
import requests

cache = Path('C:/Users/CSM/.ollama/models')
manifest_path = cache / 'manifests/registry.ollama.ai/library/qwen2.5/latest'
manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
output = Path(__file__).resolve().parents[1] / 'outputs/other-crops-20261013'
backup = output / 'ollama-original-manifest.json'
if not backup.exists():
    backup.write_bytes(manifest_path.read_bytes())
payload = {'model': 'qwen2.5:latest', 'stream': False}
for layer in manifest['layers']:
    blob = cache / 'blobs' / layer['digest'].replace(':', '-')
    assert blob.stat().st_size == layer['size']
    kind = layer['mediaType'].rsplit('.', 1)[-1]
    if kind == 'model':
        response = requests.head('http://localhost:11434/api/blobs/' + layer['digest'], timeout=20)
        response.raise_for_status()
        payload['files'] = {'cached-qwen2.5.gguf': layer['digest']}
    elif kind in ('system', 'template', 'license'):
        payload[kind] = blob.read_text(encoding='utf-8')
response = requests.post('http://localhost:11434/api/create', json=payload, timeout=120)
response.raise_for_status()
result = response.json()
(output / 'ollama-recovery.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
print(json.dumps(result))
