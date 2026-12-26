import os, re, base64
import time
from openai import OpenAI
from .logger import log_ok, log_err
MIMO_API_KEY = os.getenv("MIMO_API_KEY", "your_api_key_here")
MIMO_BASE_URL = "https://api.xiaomimimo.com/v1"
_CLONE_STORE = {}

def preprocess_text(md):
    if not md: return ""
    t = re.sub(r'^#{1,6}\s+', '', md, flags=re.MULTILINE)
    t = re.sub(r'\*{1,3}(.+?)\*{1,3}', r'\1', t)
    t = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', t)
    t = re.sub(r'<[^>]+>', '', t)
    t = re.sub(r'\$\$([\s\S]*?)\$\$', r'\1', t)
    t = re.sub(r'\$([^\$]+)\$', r'\1', t)
    t = t.replace('\\sqrt', '根号').replace('\\frac', '分之')
    t = re.sub(r'\{([^}]+)\}', r'\1', t)
    return t.strip()[:4000]

def synthesize(text, voice="冰糖"):
    if not MIMO_API_KEY or MIMO_API_KEY == "your_api_key_here":
        return (False, "Configure MIMO_API_KEY in .env", None)
    t = preprocess_text(text)
    if not t: return (False, "No text", None)
    try:
        t0 = time.time()
        c = OpenAI(api_key=MIMO_API_KEY, base_url=MIMO_BASE_URL)
        r = c.chat.completions.create(model="mimo-v2.5-tts",
            messages=[{"role":"user","content":"清晰朗读"},{"role":"assistant","content":t}],
            audio={"format":"wav","voice":voice},
            timeout=30)
        if not r.choices[0].message.audio or not r.choices[0].message.audio.data:
            return (False, "No audio data", None)
        log_ok("tts", f"synthesize OK voice={voice} len={len(t)} ({time.time()-t0:.1f}s)")
        return (True, base64.b64decode(r.choices[0].message.audio.data), "wav")
    except Exception as e:
        log_err("tts", f"synthesize failed voice={voice}", e)
        return (False, f"TTS error: {str(e)}", None)

def store_clone_audio(cid, data, mime="audio/wav"):
    log_ok("tts", f"clone stored cid={cid} size={len(data)}")
    _CLONE_STORE[cid] = (base64.b64encode(data).decode(), mime)
    return cid

def synthesize_with_clone(text, clone_id=None, voice_base64=None):
    if not MIMO_API_KEY or MIMO_API_KEY == "your_api_key_here":
        return (False, "Configure MIMO_API_KEY", None)
    t = preprocess_text(text)
    if not t: return (False, "No text", None)
    if voice_base64: vb, mt = voice_base64, "audio/wav"
    elif clone_id:
        s = _CLONE_STORE.get(clone_id)
        if not s: return (False, "Clone voice not found", None)
        vb, mt = s
    else: return (False, "No clone voice", None)
    try:
        t0 = time.time()
        c = OpenAI(api_key=MIMO_API_KEY, base_url=MIMO_BASE_URL)
        r = c.chat.completions.create(model="mimo-v2.5-tts-voiceclone",
            messages=[{"role":"user","content":""},{"role":"assistant","content":t}],
            audio={"format":"wav","voice":f"data:{mt};base64,{vb}"},
            timeout=30)
        if not r.choices[0].message.audio: return (False, "No audio", None)
        log_ok("tts", f"synthesize_with_clone OK ({time.time()-t0:.1f}s)")
        return (True, base64.b64decode(r.choices[0].message.audio.data), "wav")
    except Exception as e:
        log_err("tts", "synthesize_with_clone failed", e)
        err_msg = str(e)
        if "429" in err_msg or "Too many requests" in err_msg:
            return (False, "Voice clone API rate limited, please wait (429 from Mimo)", None)
        return (False, f"Clone error: {err_msg}", None)

def get_available_voices():
    return [
        {"id":"冰糖","name":"冰糖","lang":"zh","gender":"female"},
        {"id":"茉莉","name":"茉莉","lang":"zh","gender":"female"},
        {"id":"苏打","name":"苏打","lang":"zh","gender":"male"},
        {"id":"白桦","name":"白桦","lang":"zh","gender":"male"},
        {"id":"Mia","name":"Mia","lang":"en","gender":"female"},
        {"id":"Chloe","name":"Chloe","lang":"en","gender":"female"},
        {"id":"Milo","name":"Milo","lang":"en","gender":"male"},
        {"id":"Dean","name":"Dean","lang":"en","gender":"male"},
    ]
