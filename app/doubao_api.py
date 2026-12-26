import base64, json, requests, os
from dotenv import load_dotenv

load_dotenv()
API_KEY = os.getenv('DOUBAO_API_KEY')
MODEL = os.getenv('DOUBAO_MODEL', 'doubao-seed-2-0-mini-260428')
API_URL = 'https://ark.cn-beijing.volces.com/api/v3/chat/completions'

SYSTEM_PROMPT = "You are a document analysis expert. Extract all text from the image and format as structured Markdown. Use # for headings, - for lists, | for tables, $ for LaTeX math. Output ONLY the Markdown."
QUIZ_SYSTEM_PROMPT = "You are a quiz analysis expert. Extract each question as JSON: question_stem, answer, question_type, difficulty, knowledge_points, error_reason, solution_approach. Use $ for LaTeX math. Return ONLY JSON array."

def image_to_base64(image_path):
    with open(image_path, 'rb') as f:
        return base64.b64encode(f.read()).decode('utf-8')

def _call_api(system_prompt, user_text, image_path, temperature=0.3, max_tokens=4096, timeout=120):
    if not API_KEY:
        return {'success': False, 'error': 'DOUBAO_API_KEY missing in .env'}
    try:
        img = image_to_base64(image_path)
        headers = {'Content-Type': 'application/json', 'Authorization': f'Bearer {API_KEY}'}
        payload = {
            'model': MODEL,
            'messages': [
                {'role': 'system', 'content': system_prompt},
                {'role': 'user', 'content': [
                    {'type': 'image_url', 'image_url': {'url': f'data:image/jpeg;base64,{img}'}},
                    {'type': 'text', 'text': user_text}
                ]}
            ],
            'temperature': temperature,
            'max_tokens': max_tokens
        }
        resp = requests.post(API_URL, headers=headers, json=payload, timeout=timeout)
        resp.encoding = 'utf-8'
        resp.raise_for_status()
        content = resp.json()['choices'][0]['message']['content'].strip()
        return {'success': True, 'markdown': content}
    except Exception as e:
        return {'success': False, 'error': str(e)}

def process_image(image_path):
    return _call_api(SYSTEM_PROMPT, 'Extract text from this image and format as Markdown.', image_path)

def process_quiz_image(image_path):
    r = _call_api(QUIZ_SYSTEM_PROMPT, 'Extract questions as JSON array.', image_path, temperature=0.1, max_tokens=8192, timeout=120)
    if not r.get('success'): return r
    try:
        raw = r['markdown'].replace('```json','').replace('```','').strip()
        questions = json.loads(raw) if raw else []
        md = '\n'.join([f'### Q{i+1}. {q.get("question_stem","")}' + (f'\n> **Answer**: {q["answer"]}' if q.get('answer') else '') + (f'\n- **Knowledge**: {q.get("knowledge_points","")}' if q.get('knowledge_points') else '') + '\n' for i,q in enumerate(questions)])
        return {'success': True, 'markdown': md, 'questions': questions, 'question_count': len(questions)}
    except Exception as e:
        return {'success': True, 'markdown': r['markdown'], 'questions': [], 'question_count': 0, 'parse_error': str(e)}

def process_batch_images(image_paths):
    parts, errors = [], []
    for i, p in enumerate(image_paths):
        r = _call_api(SYSTEM_PROMPT, f'Extract text from page {i+1}.', p, timeout=120)
        if r.get('success') and r.get('markdown'):
            parts.append(f'\n\n---\n\n## Page {i+1}\n\n{r["markdown"]}')
        else:
            parts.append(f'\n\n---\n\n## Page {i+1}\n\n*(Failed)*')
            errors.append(f'Page {i+1}: {r.get("error","?")}')
    merged = ''.join(parts)
    if len(image_paths) > 1:
        toc = '# Table of Contents\n\n' + '\n'.join([f'- [Page {j+1}](#page-{j+1})' for j in range(len(image_paths))]) + '\n\n---\n'
        merged = toc + merged
    return {'success': True, 'markdown': merged, 'page_count': len(image_paths), 'toc': len(image_paths) > 1, 'errors': errors}