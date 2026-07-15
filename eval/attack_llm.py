"""
LLM Refactoring Attack using GPT-4.1

Cache-based: first call hits the API and saves the result,
subsequent calls read from cache. No API cost on re-runs.

All results are stored in a single JSON file (cache_path), keyed by file_id:
  {
    "s023453487": {
      "original_file": "data/t2/p00010/s023453487.py",
      "watermarked_src": "...",
      "refactored_src": "..."
    },
    ...
  }

Usage as import:
    from attack_llm import attack_llm_refactor
    attacked = attack_llm_refactor(wm_src, file_id='s023453487',
                                    cache_path=Path('data/LLM/t2.json'))

Usage standalone:
    python attack_llm.py --data data/t2 --samples 50 --t 2 --cache data/LLM/t2.json
"""

import sys, os, ast, re, time, json
sys.path.insert(0, '.')

import openai
from pathlib import Path

openai.api_key = os.environ['OPENAI_API_KEY']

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


# ── Cache helpers ─────────────────────────────────────────────────────────────

_cache_mem: dict | None = None   # in-memory copy (loaded once per process)


def _cache_load(cache_path: Path) -> dict:
    """Load the single cache JSON file (or empty dict if missing)."""
    global _cache_mem
    if _cache_mem is None:
        if cache_path.exists():
            _cache_mem = json.loads(cache_path.read_text())
        else:
            _cache_mem = {}
    return _cache_mem


def _cache_get(cache_path: Path, file_id: str) -> str | None:
    """Read cached refactored source, or None if not cached."""
    data = _cache_load(cache_path)
    entry = data.get(file_id)
    return entry['refactored_src'] if entry else None


def _cache_put(cache_path: Path, file_id: str, wm_src: str, attacked: str,
               original_file: str = '') -> None:
    """Append an entry and flush the whole file."""
    data = _cache_load(cache_path)
    data[file_id] = {
        'original_file': original_file,
        'watermarked_src': wm_src,
        'refactored_src': attacked,
    }
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(data, indent=2))


# ── API call ──────────────────────────────────────────────────────────────────

def _call_ollama(wm_src: str, model: str, retries: int = 2) -> str:
    """Call local Ollama API to refactor code."""
    import urllib.request
    prompt = SYSTEM_PROMPT + "\n\n" + USER_TEMPLATE.format(code=wm_src)
    payload = json.dumps({
        "model": model,
        "prompt": prompt,
        "stream": False,
        "options": {"temperature": 0, "num_predict": 4096},
    }).encode()

    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(
                "http://localhost:11434/api/generate",
                data=payload,
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=120) as resp:
                raw = json.loads(resp.read())["response"].strip()
            raw = _extract_code(raw)
            ast.parse(raw)
            return raw
        except SyntaxError as e:
            if attempt == retries:
                print(f'    [llm error] {e}', flush=True)
                return wm_src
            time.sleep(2)
        except Exception as e:
            if attempt == retries:
                print(f'    [ollama error] {e}', flush=True)
                return wm_src
            time.sleep(2)
    return wm_src


def _call_gpt(wm_src: str, model: str = 'gpt-4.1', retries: int = 2) -> str:
    """Call GPT API to refactor code. Returns refactored source or original on failure."""
    for attempt in range(retries + 1):
        try:
            response = openai.ChatCompletion.create(
                model=model,
                messages=[
                    {'role': 'system', 'content': SYSTEM_PROMPT},
                    {'role': 'user',   'content': USER_TEMPLATE.format(code=wm_src)},
                ],
                temperature=0.0,
                max_tokens=4096,
            )
            raw = response['choices'][0]['message']['content'].strip()
            raw = _extract_code(raw)
            ast.parse(raw)  # validate
            return raw

        except openai.error.RateLimitError:
            wait = 2 ** attempt * 5
            print(f'    [rate limit] waiting {wait}s...', flush=True)
            time.sleep(wait)
        except (SyntaxError, openai.error.OpenAIError) as e:
            if attempt == retries:
                print(f'    [llm error] {e}', flush=True)
                return wm_src
            time.sleep(2)

    return wm_src


# ── Main attack function ─────────────────────────────────────────────────────

def attack_llm_refactor(
    wm_src: str,
    file_id: str = '',
    cache_path: Path | None = None,
    model: str = 'gpt-4.1',
    original_file: str = '',
) -> str:
    """
    LLM refactoring attack with transparent JSON caching.

    - file_id    → key inside the cache JSON (e.g. 's023453487')
    - cache_path → single JSON file (e.g. data/LLM/t2.json)
    - cache hit  → reads from memory/disk, no API call (free)
    - cache miss → calls GPT API, appends to cache file
    - cache_path=None → always calls API (no caching)

    Returns refactored source code.
    """
    if cache_path is not None and file_id:
        cached = _cache_get(cache_path, file_id)
        if cached is not None:
            return cached

    # Route to ollama for local models, OpenAI API otherwise
    if model.startswith(('qwen', 'llama', 'deepseek', 'codellama', 'gpt-oss')):
        attacked = _call_ollama(wm_src, model=model)
    else:
        attacked = _call_gpt(wm_src, model=model)

    if cache_path is not None and file_id:
        _cache_put(cache_path, file_id, wm_src, attacked,
                   original_file=original_file)

    return attacked


# ── Standalone CLI (for batch pre-caching) ────────────────────────────────────

if __name__ == '__main__':
    import argparse
    from core.watermarker_mc import MultiChannelWatermarker
    from core.ast_utils import extend_single_word_variables, extract_variables
    from core.channels import normalize_structural, extract_structural_sites

    def iter_py_files(root: Path):
        probe = sorted(root.iterdir()) if root.exists() else []
        prob_dirs = [d for d in probe if d.is_dir()]
        if prob_dirs and any(prob_dirs[0].glob('*.py')):
            for prob in prob_dirs:
                yield from sorted(prob.glob('*.py'))
            return
        for prob in sorted(root.iterdir()):
            if prob.is_dir():
                yield from sorted(prob.glob('*.py'))

    parser = argparse.ArgumentParser(description='Pre-cache LLM refactoring attacks')
    parser.add_argument('--data',    default='data/t2')
    parser.add_argument('--t',       type=int, default=2)
    parser.add_argument('--model',   default='gpt-4.1')
    parser.add_argument('--samples', type=int, default=50)
    parser.add_argument('--cache',   default=None,
                        help='Cache JSON file (default: data/LLM/t{t}.json)')
    args = parser.parse_args()

    cache_path = Path(args.cache) if args.cache else Path(f'data/LLM/t{args.t}.json')
    wm = MultiChannelWatermarker(t=args.t)

    total = cached = api_calls = errors = 0
    for py_file in iter_py_files(Path(args.data)):
        if total >= args.samples:
            break
        try:
            source = py_file.read_text(errors='replace').strip()
            if not source:
                continue
            norm = normalize_structural(source)
            ext, _ = extend_single_word_variables(norm)
            n_vars = len(extract_variables(ext, embeddable_only=True))
            n_struct = sum(1 for s in extract_structural_sites(ext)
                          if s.channel in wm.enabled_channels)
            if n_vars * 2 + n_struct < wm.n_codeword_bits:
                continue

            wm_src, _ = wm.embed(source, 'gpt4')
            file_id = py_file.stem

            if _cache_get(cache_path, file_id):
                cached += 1
            else:
                print(f'  [{total+1}/{args.samples}] {py_file.name} (API)', flush=True)
                attack_llm_refactor(wm_src, file_id=file_id,
                                    cache_path=cache_path, model=args.model,
                                    original_file=str(py_file))
                api_calls += 1

            total += 1
        except Exception as e:
            errors += 1
            if errors <= 3:
                print(f'  error: {e}')

    print(f'\nDone: {total} files, {cached} cached, {api_calls} API calls, {errors} errors')
    print(f'Cache: {cache_path}')
