"""
FastAPI 后端: REST API + SSE 进度流 + 静态前端
"""
from __future__ import annotations
import asyncio
import json
import shutil
import uuid
import threading
from pathlib import Path
from typing import Dict, Any, List, Optional

from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.responses import (
    JSONResponse, StreamingResponse, FileResponse,
    HTMLResponse,
)
from fastapi.staticfiles import StaticFiles

from ..utils.logger import get_logger
from ..config import DATA_DIR, WEB_HOST, WEB_PORT, UPLOAD_DIR
from ..utils.settings import (
    load_settings, save_settings, validate_settings, has_cloud_keys,
)
from .tasks import create_task, get_task, get_task_manager, create_synthesize_task, cancel_task

log = get_logger("api")

app = FastAPI(title="短视频逆向拆解工具 API", version="1.0.0")

# ============== 历史记录辅助函数 ==============
_HISTORY_FILE = DATA_DIR / "history.json"

def _load_history() -> list:
    if not _HISTORY_FILE.exists():
        return []
    try:
        with open(_HISTORY_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []

def _save_history(items: list):
    _HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(_HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)


# 渐进式保存锁 - 防止并发写入冲突
_history_lock = threading.Lock()


def _upsert_history_snapshot(
    task_id: str,
    video_name: str,
    video_path: str = "",
    duration: float = 0,
    resolution: str = "",
    segment_count: int = 0,
    status: str = "running",
    current_stage: str = "",
    progress: float = 0.0,
    message: str = "",
    result_data: Optional[dict] = None,
    report_md: str = "",
    error: str = "",
):
    """写入/更新历史记录 (upsert)。多次调用安全, 并发由锁保护。
    任务运行期间每个阶段都会调用, 服务器被强杀也能保留最后进度。
    """
    from datetime import datetime as _dt
    now_iso = _dt.now().isoformat()
    with _history_lock:
        items = _load_history()
        # 查找现有记录
        existing_idx = next((i for i, it in enumerate(items) if it.get("id") == task_id), None)
        if existing_idx is not None:
            cur = items[existing_idx]
            cur["status"] = status
            cur["current_stage"] = current_stage
            cur["progress"] = progress
            cur["last_message"] = message
            cur["updated_at"] = now_iso
            if error:
                cur["error"] = error
            if result_data is not None:
                cur["result"] = result_data
                cur["report_md"] = report_md or result_data.get("report_md", "")
                bd = result_data.get("breakdown", {})
                cur["segment_count"] = bd.get("segment_count", segment_count)
                meta = result_data.get("meta", {})
                cur["duration"] = meta.get("duration", cur.get("duration", duration))
                cur["resolution"] = meta.get("resolution", cur.get("resolution", resolution))
            items[existing_idx] = cur
        else:
            new_item = {
                "id": task_id,
                "video_name": video_name,
                "video_path": video_path,
                "created_at": now_iso,
                "updated_at": now_iso,
                "status": status,
                "current_stage": current_stage,
                "progress": progress,
                "last_message": message,
                "duration": duration,
                "resolution": resolution,
                "segment_count": segment_count,
                "result": result_data or {},
                "report_md": report_md,
            }
            if error:
                new_item["error"] = error
            items.insert(0, new_item)
        items = items[:50]
        _save_history(items)

# ============== 设置路由 ==============

@app.get("/api/settings")
async def get_settings():
    """获取当前设置 (不含 API Key 的敏感信息)"""
    from ..config import BASE_DIR, DATA_DIR, OUTPUT_DIR
    s = load_settings()
    safe = dict(s)
    for k in list(safe.keys()):
        if "api_key" in k.lower() and safe[k]:
            safe[k] = "******" + safe[k][-4:] if len(safe[k]) > 4 else "******"
    safe["has_cloud_keys"] = has_cloud_keys()
    # 数据路径随项目位置动态变化（用户把项目放 D 盘或 E 盘自动跟随）
    safe["project_root"] = str(BASE_DIR)
    safe["data_dir"] = str(DATA_DIR)
    safe["output_dir"] = str(OUTPUT_DIR)
    safe["settings_path"] = str(DATA_DIR / "settings.json")
    return safe


@app.post("/api/settings")
async def update_settings_endpoint(payload: dict):
    """更新设置（允许只更新部分字段，如主题偏好）"""
    current = load_settings()
    for k, v in payload.items():
        if k in current:
            if "api_key" in k.lower():
                if v.startswith("******"):
                    continue
                current[k] = v
            else:
                current[k] = v
    saved = save_settings(current)
    # 仅校验有意义的必填项，UI 偏好（theme）等不影响保存
    result = validate_settings(saved)
    safe = dict(saved)
    for k in list(safe.keys()):
        if "api_key" in k.lower() and safe[k]:
            safe[k] = "******" + safe[k][-4:] if len(safe[k]) > 4 else "******"
    safe["has_cloud_keys"] = has_cloud_keys()
    # 警告字段不阻止保存，只在响应里提示
    if not result["ok"]:
        safe["warnings"] = result["errors"]
    return safe


@app.post("/api/settings/reset")
async def reset_settings():
    """恢复所有设置为默认值"""
    from ..utils.settings import _defaults
    saved = save_settings(dict(_defaults))
    safe = dict(saved)
    for k in list(safe.keys()):
        if "api_key" in k.lower() and safe[k]:
            safe[k] = "******" + safe[k][-4:] if len(safe[k]) > 4 else "******"
    safe["has_cloud_keys"] = has_cloud_keys()
    safe["settings_path"] = str(UPLOAD_DIR.parent / "settings.json")
    return safe


def _call_openai_chat(key, base_url, model, prompt, timeout=8):
    from openai import OpenAI
    client = OpenAI(api_key=key, base_url=base_url, timeout=timeout)
    resp = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": prompt}],
        max_tokens=10,
    )
    return resp.choices[0].message.content.strip() if resp.choices else ""


@app.post("/api/settings/test")
async def test_api_keys():
    """测试 API Key 是否有效 — 并行测试 LLM + VL，8s 超时"""
    import asyncio
    from ..utils.logger import get_logger as _gl
    _log = _gl("api_test")
    s = load_settings()

    dashscope_key = s.get("dashscope_api_key", "")
    base_url = s.get(
        "dashscope_base_url",
        "https://dashscope.aliyuncs.com/compatible-mode/v1",
    )
    is_workspace_key = dashscope_key.startswith("sk-ws-")

    results = {}
    errors = {}

    if not dashscope_key:
        results["qwen_llm"] = "未配置"
        errors["qwen_llm"] = "请先配置通义千问 API Key"
        results["qwen_vl"] = "未配置"
        errors["qwen_vl"] = "请先配置通义千问 API Key"
        results["paraformer"] = "未配置"
        errors["paraformer"] = "请先配置通义千问 API Key"
    else:
        # ── 并行测试 LLM + VL（两个 API 调用同时发）──
        async def _test_llm():
            try:
                content = await asyncio.to_thread(
                    _call_openai_chat,
                    dashscope_key, base_url,
                    s.get("qwen_llm_model", "qwen-plus"),
                    "Hi, reply OK."
                )
                if content:
                    return ("qwen_llm", "OK", "")
                    _log.info("通义千问 LLM 连通性正常")
                else:
                    return ("qwen_llm", "异常", "模型返回为空")
            except Exception as e:
                err_str = str(e)
                if "404" in err_str:
                    if is_workspace_key:
                        return ("qwen_llm", "失败",
                            "404: 请确认 Base URL 是否正确。Workspace Key（sk-ws-开头）需填写专属端点，"
                            "格式为 https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/compatible-mode/v1")
                    else:
                        return ("qwen_llm", "失败",
                            "404: 模型未找到。请到百炼控制台→模型广场 开通所需模型（qwen-plus 等），"
                            "或检查 Base URL 是否正确")
                elif "authentication" in err_str.lower() or "invalid" in err_str.lower():
                    return ("qwen_llm", "失败", "API Key 无效，请检查 Key 是否正确")
                elif "quota" in err_str.lower() or "balance" in err_str.lower():
                    return ("qwen_llm", "失败", "API 额度不足或账户余额不足")
                elif "connection" in err_str.lower() or "timeout" in err_str.lower():
                    return ("qwen_llm", "失败", "网络连接失败（8s超时），请检查网络或 API 地址")
                else:
                    return ("qwen_llm", "失败", err_str[:100])

        async def _test_vl():
            try:
                await asyncio.to_thread(
                    _call_openai_chat,
                    dashscope_key, base_url,
                    s.get("qwen_vl_model", "qwen3-vl-plus"),
                    "Reply OK."
                )
                return ("qwen_vl", "OK", "")
            except Exception as e:
                err_str = str(e)
                if "404" in err_str:
                    if is_workspace_key:
                        return ("qwen_vl", "失败",
                            "404: 请确认 Base URL 是否正确（Workspace 需专属端点）")
                    else:
                        return ("qwen_vl", "失败",
                            "404: 模型未开通，请到百炼控制台→模型广场开通视觉模型")
                else:
                    return ("qwen_vl", "失败", str(e)[:100])

        # 并行执行 LLM + VL 测试
        llm_result, vl_result = await asyncio.gather(
            _test_llm(), _test_vl()
        )
        for name, status, error in [llm_result, vl_result]:
            results[name] = status
            if error:
                errors[name] = error
                _log.warning("%s 测试失败: %s", name, error)

        # ── Paraformer 快速检查（仅 import，不发 API 请求）──
        try:
            from dashscope.audio.asr import Transcription  # noqa: F401
            results["paraformer"] = "OK（SDK可用）"
        except ImportError:
            results["paraformer"] = "OK（需安装 dashscope SDK）"
        except Exception as e:
            results["paraformer"] = "失败"
            errors["paraformer"] = str(e)[:100]

    model_map = {
        "qwen_llm": s.get("qwen_llm_model", "qwen-plus"),
        "qwen_vl": s.get("qwen_vl_model", "qwen3-vl-plus"),
        "paraformer": s.get("paraformer_model", "paraformer-v2"),
    }
    formatted = {}
    for k, v in results.items():
        ok_ = v == "OK" or "OK" in v or "SDK可用" in v
        formatted[k] = {
            "ok": ok_,
            "model": model_map.get(k, ""),
            "error": errors.get(k, ""),
        }
    all_ok = all(
        x["ok"] for x in formatted.values()
        if x["model"] and x.get("error", "") not in ("请先配置通义千问 API Key",)
    )
    return {
        "ok": all_ok,
        "results": formatted,
    }

# ============== 路由 ==============

@app.get("/api/health")
async def health():
    return {"status": "ok"}


@app.post("/api/inspect")
async def inspect_video(file: UploadFile = File(...), quality: str = "standard", first_n_seconds: float = 0):
    """
    上传后先探测视频元数据 + 预估费用 (不做真正分析)
    返回三档预估, 供前端切换档位时实时更新
    """
    from ..pipeline.preprocess import probe_metadata, estimate_cost
    task_id = str(uuid.uuid4())[:8]
    ext = Path(file.filename).suffix.lower()
    if ext not in (".mp4", ".mov", ".webm", ".mkv", ".avi"):
        raise HTTPException(status_code=400, detail="不支持的视频格式")

    save_path = UPLOAD_DIR / f"{task_id}{ext}"
    content = await file.read()
    if len(content) > 2 * 1024 * 1024 * 1024:  # 2GB
        raise HTTPException(status_code=400, detail="视频过大 (超过 2GB)")
    save_path.write_bytes(content)

    try:
        meta = probe_metadata(save_path)
        if meta["duration"] > 600:
            return JSONResponse(
                status_code=400,
                content={"error": f"视频时长 {meta['duration']:.0f}s 超过 10 分钟上限"},
            )
        # 同时返回三档预估 (含 first_n_seconds), 前端切换档位时无需重新请求
        estimates = {
            "economy": estimate_cost(meta, model="economy", first_n_seconds=first_n_seconds),
            "standard": estimate_cost(meta, model="standard", first_n_seconds=first_n_seconds),
            "quality": estimate_cost(meta, model="quality", first_n_seconds=first_n_seconds),
        }
        est = estimates.get(quality, estimates["standard"])
        return {
            "task_id": task_id,
            "video_path": str(save_path),
            "meta": meta,
            "estimate": est,
            "estimates": estimates,
        }
    except Exception as e:
        return JSONResponse(
            status_code=500,
            content={"error": str(e)},
        )


@app.post("/api/estimate")
async def re_estimate(payload: dict):
    """根据当前质量和首段秒数, 重算三档预估 (前端切换档位/调节首段时调用)"""
    from ..pipeline.preprocess import estimate_cost
    quality = payload.get("quality", "standard")
    first_n = float(payload.get("first_n_seconds", 0))
    meta = payload.get("meta") or {}
    if not meta.get("duration"):
        return {"estimates": {}}
    estimates = {
        "economy": estimate_cost(meta, model="economy", first_n_seconds=first_n),
        "standard": estimate_cost(meta, model="standard", first_n_seconds=first_n),
        "quality": estimate_cost(meta, model="quality", first_n_seconds=first_n),
    }
    return {"estimates": estimates, "current": estimates.get(quality, estimates["standard"])}


@app.post("/api/analyze")
async def start_analysis(
    video_path: str,
    quality: str = "standard",
    first_n_seconds: float = 0,
):
    """开始分析任务 (异步)"""
    p = Path(video_path)
    if not p.exists():
        raise HTTPException(status_code=404, detail="视频不存在")

    task = create_task(p, quality=quality, first_n_seconds=first_n_seconds)
    return {"task_id": task["id"], "status": "running"}


@app.get("/api/tasks/{task_id}")
async def get_task_state(task_id: str):
    """获取任务状态"""
    task = get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    return {
        "id": task["id"],
        "status": task["status"],
        "stage": task["reporter"].current_stage if task["reporter"] else "",
        "progress": task["reporter"].current_progress if task["reporter"] else 0,
        "result": task.get("result"),
        "error": task.get("error"),
    }


@app.delete("/api/tasks/{task_id}")
async def cancel_task_endpoint(task_id: str):
    """取消任务"""
    ok = cancel_task(task_id)
    return {"ok": ok, "task_id": task_id}


@app.get("/api/tasks/{task_id}/progress")
async def progress_stream(task_id: str):
    """SSE 进度流"""
    task = get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")

    async def event_generator():
        sent_idx = 0
        reporter = task["reporter"]
        while True:
            history = reporter.history
            while sent_idx < len(history):
                ev = history[sent_idx]
                data = json.dumps({
                    "stage": ev.stage,
                    "progress": ev.progress,
                    "message": ev.message,
                    "detail": ev.detail,
                    "timestamp": ev.timestamp,
                }, ensure_ascii=False)
                yield f"data: {data}\n\n"
                sent_idx += 1
            if reporter.finished:
                is_error = bool(reporter.error)
                is_cancelled = reporter.cancelled
                final_stage = "done" if (not is_error and not is_cancelled) else ("cancelled" if is_cancelled else "error")
                final = json.dumps({
                    "stage": final_stage,
                    "progress": 1.0 if final_stage == "done" else reporter.current_progress,
                    "message": "完成" if final_stage == "done" else ("任务已取消" if is_cancelled else reporter.error),
                    "done": True,
                }, ensure_ascii=False)
                yield f"data: {final}\n\n"
                # 历史记录由 tasks.py 渐进式保存 (每个stage + 终态)
                break
            await asyncio.sleep(0.5)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )


@app.get("/api/report/{record_id}")
async def download_combined_report(record_id: str, format: str = "md"):
    """下载合并报告: md / json / docx / txt — 包含结构分析+文案提取+提示词+质量评估"""
    # 先查任务, 再查历史
    result = None
    task = get_task(record_id)
    if task and task.get("result"):
        result = task["result"]
    else:
        history_items = _load_history()
        for h in history_items:
            if h.get("id") == record_id and h.get("result"):
                result = h["result"]
                break

    if not result:
        raise HTTPException(status_code=404, detail="报告未就绪")

    vname = result.get("video_name", "video")
    vhash = result.get("video_hash", record_id)[:8]

    if format == "json":
        content = json.dumps(result, ensure_ascii=False, indent=2)
        return Response(
            content=content,
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{vname}_report.json"'},
        )

    # 生成四合一报告
    md = build_combined_report(result)

    if format == "md":
        return Response(
            content=md,
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{vname}_report.md"'},
        )
    elif format == "txt":
        # Markdown → 纯文本 (保留结构)
        txt = md_to_text(md)
        return Response(
            content=txt,
            media_type="text/plain; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{vname}_report.txt"'},
        )
    elif format == "docx":
        docx_bytes = build_docx(result)
        return Response(
            content=docx_bytes,
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={"Content-Disposition": f'attachment; filename="{vname}_report.docx"'},
        )
    else:
        raise HTTPException(status_code=400, detail="不支持的格式, 可选: md / json / docx / txt")


# ============== 视频合成 ==============

@app.post("/api/synthesize")
async def start_synthesize(payload: dict):
    """提交视频合成任务"""
    task = create_synthesize_task(payload)
    return {"task_id": task["id"], "status": "running"}


@app.get("/api/synthesize/{task_id}")
async def get_synthesize_state(task_id: str):
    """获取合成任务状态"""
    task = get_task(task_id)
    if not task or task.get("type") != "synthesize":
        raise HTTPException(status_code=404, detail="任务不存在")
    return {
        "id": task["id"],
        "status": task["status"],
        "progress": task["reporter"].current_progress if task["reporter"] else 0,
        "result": task.get("result"),
        "error": task.get("error"),
    }


@app.get("/api/synthesize/{task_id}/progress")
async def synthesize_progress_stream(task_id: str):
    """合成任务 SSE 进度流"""
    task = get_task(task_id)
    if not task or task.get("type") != "synthesize":
        raise HTTPException(status_code=404, detail="任务不存在")

    async def event_generator():
        sent_idx = 0
        reporter = task["reporter"]
        while True:
            history = reporter.history
            while sent_idx < len(history):
                ev = history[sent_idx]
                data = json.dumps({
                    "stage": ev.stage,
                    "progress": ev.progress,
                    "message": ev.message,
                    "detail": ev.detail,
                    "timestamp": ev.timestamp,
                }, ensure_ascii=False)
                yield f"data: {data}\n\n"
                sent_idx += 1
            if reporter.finished:
                is_error = bool(reporter.error)
                is_cancelled = reporter.cancelled
                final_stage = "done" if (not is_error and not is_cancelled) else ("cancelled" if is_cancelled else "error")
                final = json.dumps({
                    "stage": final_stage,
                    "progress": 1.0 if final_stage == "done" else reporter.current_progress,
                    "message": "完成" if final_stage == "done" else ("任务已取消" if is_cancelled else reporter.error),
                    "done": True,
                }, ensure_ascii=False)
                yield f"data: {final}\n\n"
                break
            await asyncio.sleep(0.5)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )


@app.get("/api/synthesize/{task_id}/download")
async def download_synthesized(task_id: str):
    """下载合成好的视频"""
    task = get_task(task_id)
    if not task or task.get("type") != "synthesize":
        raise HTTPException(status_code=404, detail="任务不存在")
    if task["status"] != "done" or not task.get("result"):
        raise HTTPException(status_code=400, detail="视频未就绪")
    output_path = task["result"].get("output_path", "")
    if not output_path or not Path(output_path).exists():
        raise HTTPException(status_code=404, detail="视频文件不存在")
    return FileResponse(
        output_path,
        media_type="video/mp4",
        filename=f"synthesized_{task_id}.mp4",
    )


from fastapi import Response

# ============== 历史记录 ==============

@app.get("/api/history")
async def list_history(date_from: str = "", date_to: str = ""):
    """获取历史记录列表，支持日期筛选"""
    items = _load_history()
    items.sort(key=lambda x: x.get("created_at", ""), reverse=True)

    if date_from:
        items = [i for i in items if (i.get("created_at", "") or "")[:10] >= date_from]
    if date_to:
        items = [i for i in items if (i.get("created_at", "") or "")[:10] <= date_to]

    result = []
    for item in items:
        created = item.get("created_at", "")
        result.append({
            "id": item.get("id", ""),
            "video_name": item.get("video_name", ""),
            "created_at": created,
            "date_str": created[:10] if created else "",
            "time_str": created[11:19] if len(created) > 11 else "",
            "status": item.get("status", ""),
            "duration": item.get("duration", 0),
            "resolution": item.get("resolution", ""),
            "segment_count": item.get("segment_count", 0),
            "marked": item.get("marked", False),
            "current_stage": item.get("current_stage", ""),
            "progress": item.get("progress", 0.0),
            "last_message": item.get("last_message", ""),
            "updated_at": item.get("updated_at", ""),
            "error": item.get("error", ""),
        })
    return result


@app.get("/api/history/{record_id}")
async def get_history_record(record_id: str):
    """获取历史记录详情"""
    items = _load_history()
    for item in items:
        if item.get("id") == record_id:
            return item
    raise HTTPException(status_code=404, detail="记录不存在")


@app.delete("/api/history/{record_id}")
async def delete_history_record(record_id: str):
    """删除历史记录"""
    items = _load_history()
    new_items = [i for i in items if i.get("id") != record_id]
    _save_history(new_items)
    return {"ok": True}


@app.post("/api/history/batch-delete")
async def batch_delete_history(payload: dict):
    """批量删除历史记录"""
    ids = set(payload.get("ids", []))
    if not ids:
        raise HTTPException(status_code=400, detail="请提供要删除的记录 ID")
    items = _load_history()
    new_items = [i for i in items if i.get("id") not in ids]
    _save_history(new_items)
    return {"ok": True, "deleted": len(items) - len(new_items)}


@app.patch("/api/history/{record_id}")
async def update_history_record(record_id: str, payload: dict):
    """更新历史记录: rename, mark"""
    items = _load_history()
    for item in items:
        if item.get("id") == record_id:
            if "video_name" in payload:
                item["video_name"] = payload["video_name"]
            if "marked" in payload:
                item["marked"] = payload["marked"]
            _save_history(items)
            return {"ok": True}
    raise HTTPException(status_code=404, detail="记录不存在")

# ============== 静态前端 ==============
_web_dir = Path(__file__).resolve().parent.parent / "web"

@app.get("/", response_class=HTMLResponse)
async def index():
    index_path = _web_dir / "index.html"
    if not index_path.exists():
        return HTMLResponse("<h1>前端未构建</h1>")
    return index_path.read_text(encoding="utf-8")


# 挂载静态资源
app.mount("/static", StaticFiles(directory=str(_web_dir)), name="static")
