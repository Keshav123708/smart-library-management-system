"""Minimal OpenRouter client (OpenAI-compatible chat completions).

Free models on OpenRouter are often rate-limited, so each call walks the
configured model list until one answers, within an overall time budget.
Every AI feature in SLMS has a deterministic fallback, so when no key is set
or every model is busy the caller catches ``LLMUnavailable`` and carries on.
"""
import json
import logging
import re
import time

import requests
from django.conf import settings

logger = logging.getLogger('slms.ai')


class LLMUnavailable(Exception):
    pass


def config():
    return settings.SLMS_AI


def is_enabled():
    cfg = config()
    return bool(cfg['ENABLED'] and cfg['API_KEY'])


def _clean_message(msg):
    """Keep only the fields we send back to the API on the next turn."""
    out = {'role': 'assistant', 'content': msg.get('content') or ''}
    if msg.get('tool_calls'):
        out['tool_calls'] = [
            {'id': call.get('id') or f'call_{i}', 'type': 'function',
             'function': {'name': call['function']['name'],
                          'arguments': call['function'].get('arguments') or '{}'}}
            for i, call in enumerate(msg['tool_calls'])
        ]
    return out


def chat(messages, tools=None, max_tokens=700, temperature=0.3, skip=()):
    """Return ``{'model': str, 'message': {...}}`` from the first model that answers."""
    if not is_enabled():
        raise LLMUnavailable('AI is not configured (set OPENROUTER_API_KEY).')
    cfg = config()
    deadline = time.monotonic() + cfg['TOTAL_TIMEOUT']
    last_error = 'no model tried'
    for model in [m for m in cfg['MODELS'] if m not in skip]:
        remaining = deadline - time.monotonic()
        if remaining < 3:
            break
        body = {
            'model': model, 'messages': messages, 'max_tokens': max_tokens,
            'temperature': temperature,
            # Reasoning models would otherwise spend the token budget thinking.
            'reasoning': {'enabled': False},
        }
        if tools:
            body['tools'] = tools
        try:
            res = requests.post(
                f"{cfg['BASE_URL'].rstrip('/')}/chat/completions",
                headers={
                    'Authorization': f"Bearer {cfg['API_KEY']}",
                    'Content-Type': 'application/json',
                    'HTTP-Referer': settings.SLMS_PUBLIC_URL,
                    'X-Title': 'SLMS - Nava Nalanda Central Library',
                },
                data=json.dumps(body), timeout=min(cfg['REQUEST_TIMEOUT'], remaining),
            )
        except requests.RequestException as exc:
            last_error = f'{model}: {exc.__class__.__name__}'
            logger.warning('LLM request failed: %s', last_error)
            continue
        try:
            data = res.json()
        except ValueError:
            data = {}
        if res.status_code != 200 or 'error' in data or not data.get('choices'):
            err = (data.get('error') or {}).get('message') if isinstance(data.get('error'), dict) else None
            last_error = f'{model}: HTTP {res.status_code} {err or ""}'.strip()
            logger.info('LLM model skipped: %s', last_error)
            continue
        message = data['choices'][0].get('message') or {}
        if not (message.get('content') or '').strip() and not message.get('tool_calls'):
            last_error = f'{model}: empty reply'
            logger.info('LLM model skipped: %s', last_error)
            continue
        return {'model': data.get('model') or model, 'message': message,
                'clean': _clean_message(message)}
    raise LLMUnavailable(last_error)


def _loads_lenient(text):
    """Parse the first JSON object in ``text``, repairing common small-model slips."""
    match = re.search(r'\{.*\}', text, re.S)
    if not match:
        return None
    raw = match.group(0)
    candidates = [
        raw,
        re.sub(r',\s*([}\]])', r'\1', raw),                 # trailing commas
        re.sub(r'\]\s*"+\s*}\s*$', ']}', raw),              # stray quote before the final brace
        raw[:raw.rfind(']') + 1] + '}' if ']' in raw else raw,  # junk after the last list
    ]
    for candidate in candidates:
        try:
            value = json.loads(candidate)
            if isinstance(value, dict):
                return value
        except ValueError:
            continue
    return None


def complete_json(system, user, max_tokens=600, attempts=2):
    """Ask for a JSON object and parse it; on a malformed reply, retry with the next model."""
    tried = []
    for _ in range(attempts):
        result = chat([{'role': 'system', 'content': system}, {'role': 'user', 'content': user}],
                      max_tokens=max_tokens, temperature=0.2, skip=tried)
        text = result['message'].get('content') or ''
        data = _loads_lenient(text)
        if data is not None:
            return data, result['model']
        logger.info('LLM reply was not valid JSON (%s): %s', result['model'], text[:200])
        tried.append(result['model'])
    raise LLMUnavailable('no model returned valid JSON')
