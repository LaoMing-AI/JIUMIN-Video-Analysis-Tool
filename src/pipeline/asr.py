"""
ASR 语音转写
- aliyun: Qwen-Audio (本地文件, 默认) / Paraformer (需要公网URL)
- local: faster-whisper (备用)
"""
from __future__ import annotations
import base64
from pathlib import Path
from typing import Dict, Any, List

from ..utils.logger import get_logger
from ..utils.settings import get_setting
from .progress import ProgressReporter

log = get_logger("asr")


def _setup_dashscope():
    """初始化 dashscope SDK 的 api_key 和 base_url"""
    import dashscope
    api_key = get_setting("dashscope_api_key", "")
    if not api_key:
        raise RuntimeError("ASR 需要配置通义千问 API Key")
    dashscope.api_key = api_key
    base_url = get_setting(
        "dashscope_base_url",
        "https://dashscope.aliyuncs.com/compatible-mode/v1",
    )
    if "/compatible-mode/v1" in base_url:
        sdk_url = base_url.replace("/compatible-mode/v1", "/api/v1")
    else:
        sdk_url = base_url.rstrip("/")
        if not sdk_url.endswith("/api/v1"):
            sdk_url = sdk_url + "/api/v1"
    dashscope.base_http_api_url = sdk_url


def _transcribe_qwen_audio(audio_path: Path, language: str = "zh") -> Dict[str, Any]:
    """使用 Qwen-Audio 模型做语音转写 (支持本地文件)

    Qwen-Audio 对单次请求的音频长度有限制 (~30s), 长音频必须切片处理:
    1. 用 ffprobe 探测音频总时长
    2. 切成 N 段 (每段 ~25s, 步长 25s)
    3. 逐段调用 Qwen-Audio
    4. 合并转写结果 + 偏移时间戳
    """
    _setup_dashscope()
    from dashscope import MultiModalConversation

    # 探测音频时长
    duration_s = _probe_audio_duration(audio_path)
    if duration_s <= 0:
        return {"text": "", "segments": [], "language": language, "mode": "qwen-audio", "model": "qwen-audio-turbo"}

    # 单段长度 (Qwen-Audio turbo 实测单段最多 ~30s, 留 5s 余量)
    CHUNK_SEC = 25.0

    if duration_s <= CHUNK_SEC:
        # 短音频: 一次性转写
        text = _call_qwen_audio(audio_path)
        if not text or text == "无语音":
            return {"text": "", "segments": [], "language": language, "mode": "qwen-audio", "model": "qwen-audio-turbo"}
        return {
            "text": text,
            "segments": [{"start": 0.0, "end": duration_s, "text": text}],
            "language": language,
            "mode": "qwen-audio",
            "model": "qwen-audio-turbo",
        }

    # 长音频: 切片
    import tempfile
    segs = []
    full_text_parts = []
    n_chunks = int((duration_s + CHUNK_SEC - 1) // CHUNK_SEC)
    log.info("Qwen-Audio: 音频时长 %.1fs, 切成 %d 段 (每段 %.1fs)", duration_s, n_chunks, CHUNK_SEC)

    for i in range(n_chunks):
        start = i * CHUNK_SEC
        chunk_dur = min(CHUNK_SEC, duration_s - start)
        if chunk_dur < 1.0:
            break
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            tmp_path = Path(tmp.name)
        try:
            _slice_audio(audio_path, tmp_path, start, chunk_dur)
            text = _call_qwen_audio(tmp_path)
            if text and text != "无语音":
                segs.append({
                    "start": float(start),
                    "end": float(start + chunk_dur),
                    "text": text,
                })
                full_text_parts.append(text)
                log.info("  [chunk %d/%d %.1fs-%.1fs] %d 字: %s",
                         i + 1, n_chunks, start, start + chunk_dur, len(text), text[:50])
            else:
                log.info("  [chunk %d/%d %.1fs-%.1fs] 无语音", i + 1, n_chunks, start, start + chunk_dur)
        finally:
            try:
                tmp_path.unlink()
            except Exception:
                pass

    return {
        "text": "".join(full_text_parts),
        "segments": segs,
        "language": language,
        "mode": "qwen-audio",
        "model": "qwen-audio-turbo",
    }


def _probe_audio_duration(audio_path: Path) -> float:
    """用 ffprobe 取音频时长"""
    import json, subprocess
    try:
        r = subprocess.run([
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "json",
            str(audio_path),
        ], capture_output=True, text=True, timeout=10)
        info = json.loads(r.stdout)
        return float(info.get("format", {}).get("duration", 0))
    except Exception as e:
        log.warning("ffprobe 探测时长失败: %s", e)
        return 0.0


def _slice_audio(src: Path, dst: Path, start: float, duration: float) -> Path:
    """用 ffmpeg 切音频片段"""
    import subprocess
    cmd = [
        "ffmpeg", "-y", "-ss", str(start), "-i", str(src),
        "-t", str(duration),
        "-ac", "1", "-ar", "16000", "-f", "wav", str(dst),
    ]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg 切片失败: {r.stderr[:200]}")
    return dst


def _call_qwen_audio(audio_path: Path) -> str:
    """单段 Qwen-Audio 调用

    注意: prompt 要简洁开放式。早期版本用"无语音"做兜底词会让模型倾向于
    拒绝输出, 实测即便真的有人说话它也会答"无语音"。改用"音频转录："这种
    极简 prompt, 模型会老实把听到的语音写出来 (包括含混、带口音、被音乐
    盖住的部分), 没有任何语音时输出空字符串而非"无语音"。
    """
    from dashscope import MultiModalConversation
    abs_path = audio_path.resolve()
    file_url = f"file:///{str(abs_path).replace(chr(92), '/')}"
    # 极简开放式 prompt — 不要给"无语音"等兜底词, 会触发模型偷懒拒答
    prompt = "音频转录:"
    messages = [
        {
            "role": "user",
            "content": [
                {"audio": file_url},
                {"text": prompt},
            ],
        }
    ]
    resp = MultiModalConversation.call(model="qwen-audio-turbo", messages=messages)
    if resp.get("status_code") != 200:
        raise RuntimeError(f"Qwen-Audio 调用失败: {resp}")
    content = resp["output"]["choices"][0]["message"].content
    if not content:
        return ""
    text = content[0].get("text", "").strip()
    # 过滤模型拒答词
    REFUSAL_PATTERNS = ("无语音", "没有语音", "没有任何语音", "无内容", "无声音", "没有", "无")
    if text in REFUSAL_PATTERNS or len(text) < 2:
        return ""
    # 过滤"模型在描述音频内容"而非真实转写的输出
    # 当 chunk 实际只有音乐/环境音时, Qwen-Audio 倾向于编造一段描述性文字
    DESCRIPTION_PREFIXES = (
        "音频中", "音频内容", "这段音频", "该音频", "这是一个", "这是一段",
        "音乐是", "音乐内容", "这是一首", "是一首",
        "The audio", "This audio", "The music",
    )
    if any(text.startswith(p) for p in DESCRIPTION_PREFIXES):
        log.info("  (丢弃描述性输出: %s)", text[:60])
        return ""
    # 长度正常但明显是描述句 (含 "适合", "表现" 等描述用词)
    DESCRIPTION_HINTS = ("适合用来", "适合在", "庄重的场合", "电影开头", "背景音乐", "纯音乐")
    if any(h in text for h in DESCRIPTION_HINTS) and len(text) < 30:
        log.info("  (丢弃描述性短句: %s)", text[:60])
        return ""
    return text


def _transcribe_aliyun(audio_path: Path, language: str = "zh") -> Dict[str, Any]:
    """阿里云 Paraformer 录音文件识别 (dashscope SDK, 需要公网URL)"""
    _setup_dashscope()
    model = get_setting("paraformer_model", "paraformer-v2")

    from dashscope.audio.asr import Transcription

    # Paraformer 需要公网可访问的URL, 本地文件不支持
    # 如果传入的是本地路径, 转为 file:// 格式 (某些场景可用)
    file_url = str(audio_path)
    if not file_url.startswith(("http://", "https://")):
        abs_path = audio_path.resolve()
        file_url = f"file:///{str(abs_path).replace(chr(92), '/')}"

    # 提交任务
    resp = Transcription.call(
        model=model,
        file_urls=[file_url],
        format="wav",
    )
    if resp.get("status_code") != 200:
        raise RuntimeError(f"Paraformer 提交失败: {resp}")

    task_id = resp["output"]["task_id"]
    import time
    # 轮询结果
    status_resp = None
    for _ in range(120):
        status_resp = Transcription.fetch(task=task_id)
        if status_resp.get("status_code") != 200:
            time.sleep(2)
            continue
        task_status = status_resp["output"]["task_status"]
        if task_status == "SUCCEEDED":
            break
        elif task_status in ("FAILED", "UNKNOWN"):
            raise RuntimeError(f"Paraformer 任务失败: {task_status}")
        time.sleep(2)
    else:
        raise RuntimeError("Paraformer 超时")

    segs = []
    full_text = []
    results = status_resp["output"].get("results", [])
    for r in results:
        text = r.get("text", "").strip()
        if not text:
            continue
        full_text.append(text)
        sentences = r.get("sentences", [])
        if sentences:
            for s in sentences:
                segs.append({
                    "start": float(s.get("begin_time", 0)) / 1000.0,
                    "end": float(s.get("end_time", 0)) / 1000.0,
                    "text": s.get("text", "").strip(),
                })
        else:
            segs.append({
                "start": 0.0,
                "end": 0.0,
                "text": text,
            })

    return {
        "text": "".join(full_text),
        "segments": segs,
        "language": language,
        "mode": "aliyun",
        "model": model,
    }


def _transcribe_local(audio_path: Path, language: str = "zh") -> Dict[str, Any]:
    from faster_whisper import WhisperModel
    model_name = get_setting("whisper_model", "tiny")
    compute_type = get_setting("whisper_compute_type", "int8")
    log.info("加载本地 Whisper 模型: %s (%s)", model_name, compute_type)
    model = WhisperModel(model_name, device="cpu", compute_type=compute_type)
    segments, info = model.transcribe(
        str(audio_path),
        language=language or None,
        vad_filter=True,
    )
    segs = []
    full_text = []
    for s in segments:
        seg = {
            "start": float(s.start),
            "end": float(s.end),
            "text": s.text.strip(),
        }
        segs.append(seg)
        full_text.append(s.text.strip())
    return {
        "text": "".join(full_text),
        "segments": segs,
        "language": info.language,
        "mode": "local",
    }


def transcribe(
    audio_path: Path,
    reporter: ProgressReporter,
    language: str = "zh",
) -> Dict[str, Any]:
    if not audio_path or not audio_path.exists():
        return {"text": "", "segments": [], "language": "", "mode": "none"}

    mode = get_setting("asr_mode", "aliyun")
    if mode == "local":
        label = "本地 Whisper"
    elif mode == "paraformer":
        label = "阿里云 Paraformer"
    else:
        label = "Qwen-Audio"
    reporter.progress("asr", 0.68, f"语音转写中 ({label})...")

    if mode == "local":
        result = _transcribe_local(audio_path, language)
    elif mode == "paraformer":
        # Paraformer 需要公网URL, 本地文件会失败
        try:
            result = _transcribe_aliyun(audio_path, language)
        except Exception as e:
            log.warning("Paraformer 失败, 降级 Qwen-Audio: %s", e)
            reporter.log(f"Paraformer 失败，降级 Qwen-Audio: {e}")
            result = _transcribe_qwen_audio(audio_path, language)
    else:
        # 默认: Qwen-Audio (支持本地文件)
        try:
            result = _transcribe_qwen_audio(audio_path, language)
        except Exception as e:
            log.warning("Qwen-Audio 失败, 降级本地 Whisper: %s", e)
            reporter.log(f"Qwen-Audio 失败，降级本地 Whisper: {e}")
            try:
                result = _transcribe_local(audio_path, language)
            except Exception as e2:
                log.error("本地 Whisper 也失败: %s", e2)
                reporter.log(f"本地 Whisper 不可用: {e2}")
                result = {"text": "", "segments": [], "language": language, "mode": "none"}

    n_segs = len(result["segments"])
    n_chars = len(result["text"])
    reporter.log(f"ASR 完成: {n_segs} 段, {n_chars} 字")
    reporter.progress("asr", 0.72, f"ASR 完成 ({n_segs} 段, {n_chars} 字)")
    return result


def align_asr_to_shots(
    asr_segments: List[Dict[str, Any]],
    shots: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """
    把 ASR 段对齐到镜头。
    返回每个镜头对应一段 dialogue 文本。
    """
    for shot in shots:
        s_start = shot["start_time"]
        s_end = shot["end_time"]
        dialogues = []
        for seg in asr_segments:
            if seg["end"] < s_start:
                continue
            if seg["start"] > s_end:
                break
            # 有重叠
            overlap = min(seg["end"], s_end) - max(seg["start"], s_start)
            if overlap > 0.2:
                dialogues.append(seg["text"])
        shot["dialogue"] = "".join(dialogues).strip()
    return shots
