"""Replay cached LLM rewrites, or explicitly opt in to fresh generation.

Offline example:
    python eval/attack_llm.py --data data/cohorts/llm_gpt41.json --t 8 \
        --cache artifacts/llm_rewriting/gpt41.json --model gpt-4.1 --assignment uniform_legacy

Cache entries are bound to both the file ID and exact watermarked source.
Cache misses require explicit generation permission. Incompatible entries fail.
The released caches were produced before the guards existed, so replay embeds
with guards disabled and the uniform_legacy assignment profile.
"""

import sys, os, ast, re, time, json
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# ── Prompt ────────────────────────────────────────────────────────────────────

SYSTEM_PROMPT = """\
You are an expert Python developer. Your task is to refactor Python code to \
improve its readability and follow clean, idiomatic Python style.

Rules:
- Preserve the exact same functionality and logic
- Return only the refactored code, no explanation
"""

USER_TEMPLATE = """\
Refactor the following Python code:

```python
{code}
```

Return only the refactored Python code."""


# ── Code extraction ──────────────────────────────────────────────────────────

def _extract_code(raw: str) -> str:
    """Extract Python code from LLM response (handles fences, explanations)."""
    # Try fenced code blocks
    blocks = re.findall(r'```(?:python)?\s*\n(.*?)```', raw, re.DOTALL)
    if blocks:
        return max(blocks, key=len).strip()

    # Try as-is
    try:
        ast.parse(raw)
        return raw
    except SyntaxError:
        pass

    # Strip leading/trailing non-code text
    lines = raw.split('\n')
    code_start = 0
    code_end = len(lines)
    for i, line in enumerate(lines):
        s = line.strip()
        if s and (s.startswith(('import ', 'from ', 'def ', 'class ', 'if ', 'for ',
                   'while ', 'try:', 'with ', '#')) or '=' in s
                   or s.startswith(('return ', 'print('))):
            code_start = i
            break
    for i in range(len(lines) - 1, -1, -1):
        s = lines[i].strip()
        if s and not s.startswith(('Note', 'I ', 'This ', 'The ', 'Here')):
            code_end = i + 1
            break
    candidate = '\n'.join(lines[code_start:code_end]).strip()
    try:
        ast.parse(candidate)
        return candidate
    except SyntaxError:
        pass

    return raw


# Cache replay is standard-library-only. Network clients are created lazily.
_cache_mem = {}


def _cache_load(cache_path: Path) -> dict:
    path = Path(cache_path).resolve()
    if path not in _cache_mem:
        _cache_mem[path] = json.loads(path.read_text()) if path.exists() else {}
    return _cache_mem[path]


def _cache_put(cache_path, file_id, wm_src, attacked, original_file='', model=''):
    data = _cache_load(cache_path)
    data[file_id] = dict(original_file=original_file, watermarked_src=wm_src,
                         refactored_src=attacked, model=model)
    path = Path(cache_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(data, indent=2) + '\n')
    temporary.replace(path)


def _call_gpt(wm_src, model='gpt-4.1', retries=2):
    """Generate a new observation. Failures are never returned as clean code."""
    from openai import OpenAI
    if not os.environ.get('OPENAI_API_KEY'):
        raise RuntimeError('OPENAI_API_KEY is required for fresh OpenAI generation')
    with OpenAI(max_retries=retries, timeout=120) as client:
        response = client.chat.completions.create(
            model=model,
            messages=[{'role': 'system', 'content': SYSTEM_PROMPT},
                      {'role': 'user', 'content': USER_TEMPLATE.format(code=wm_src)}],
            temperature=0.0, max_tokens=4096)
    raw = response.choices[0].message.content
    if not raw:
        raise ValueError('The API returned no code')
    code = _extract_code(raw)
    ast.parse(code)
    return code


def _call_ollama(wm_src, model):
    import urllib.request
    payload = json.dumps(dict(model=model,
        prompt=SYSTEM_PROMPT + '\n\n' + USER_TEMPLATE.format(code=wm_src),
        stream=False, options={'temperature': 0, 'num_predict': 4096})).encode()
    request = urllib.request.Request('http://localhost:11434/api/generate',
        data=payload, headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=120) as response:
        raw = json.loads(response.read())['response']
    code = _extract_code(raw)
    ast.parse(code)
    return code


def attack_llm_refactor(wm_src, file_id='', cache_path=None, model='gpt-4.1',
                        original_file='', allow_api=False):
    """Replay only an exact source binding, or explicitly permit a fresh call."""
    if cache_path is not None and file_id:
        entry = _cache_load(cache_path).get(file_id)
        if entry is not None:
            if entry.get('watermarked_src') != wm_src:
                raise ValueError(f'Cached watermark input differs for {file_id}; '
                                 'check curve, code mode, payload, and source')
            if entry.get('model') and entry['model'] != model:
                raise ValueError(f'Cached model differs for {file_id}')
            return entry['refactored_src']
    if not allow_api:
        raise FileNotFoundError(f'No matching cached rewrite for {file_id}; '
                                'fresh generation requires --allow-api')
    if model.startswith(('qwen', 'llama', 'deepseek', 'codellama', 'gpt-oss')):
        attacked = _call_ollama(wm_src, model)
    else:
        attacked = _call_gpt(wm_src, model)
    if cache_path is not None and file_id:
        _cache_put(cache_path, file_id, wm_src, attacked, original_file, model)
    return attacked


def main():
    import argparse
    from core.watermarker_mc import MultiChannelWatermarker
    from core.ecc import experiment_key
    parser = argparse.ArgumentParser(description='Replay or generate LLM rewrites from a JSON cohort')
    parser.add_argument('--data', required=True)
    parser.add_argument('--cache', required=True)
    parser.add_argument('--t', type=int, default=8)
    parser.add_argument('--code', choices=['compact', 'rs16'], default='compact')
    parser.add_argument('--curve', choices=['legacy', 'secp256k1'], default='legacy')
    parser.add_argument('--assignment', choices=['coverage', 'uniform_legacy'], default='coverage')
    parser.add_argument('--model', default='gpt-4.1')
    parser.add_argument('--samples', type=int, default=250)
    parser.add_argument('--allow-api', action='store_true')
    args = parser.parse_args()
    data = json.loads(Path(args.data).read_text())
    wm = MultiChannelWatermarker(t=args.t, code=args.code, key=experiment_key(args.curve),
                                 assignment=args.assignment, guards=False)
    completed = 0
    for fid, source in list(data.items())[:args.samples]:
        marked, _ = wm.embed(source, 'gpt4')
        attack_llm_refactor(marked, fid.split('/')[-1], Path(args.cache),
                            args.model, fid, args.allow_api)
        completed += 1
    if not completed:
        raise ValueError('Empty cohort')
    print(f'Completed {completed} rewrites; API generation allowed: {args.allow_api}')


if __name__ == '__main__':
    main()
