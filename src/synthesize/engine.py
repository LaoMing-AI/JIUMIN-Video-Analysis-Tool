"""
视频合成引擎 - 主入口
把所有模块串起来：TTS配音 + BGM混音 + 视频拼接 + 字幕烧录
"""
from __future__ import annotations
import os
import gc
import tempfile
from pathlib import Path
from typing import Dict, Any, List, Optional, Callable

from ..utils.logger import get_logger

log = get_logger("synthesize_engine")


class SynthesisEngine:
    """视频合成引擎"""

    def __init__(self, work_dir: Optional[str] = None):
        self.work_dir = Path(work_dir) if work_dir else Path(tempfile.mkdtemp(prefix="synth_"))
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self._progress_cb: Optional[Callable[[float, str], None]] = None

    def set_progress_callback(self, cb: Callable[[float, str], None]):
        """设置进度回调"""
        self._progress_cb = cb

    def _progress(self, pct: float, msg: str):
        if self._progress_cb:
            try:
                self._progress_cb(pct, msg)
            except Exception:
                pass

    def synthesize(
        self,
        params: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        执行完整的视频合成流程

        Args:
            params: 合成参数
                - video_clips: 视频片段列表 [{file_path, start, duration}]
                - script_text: 配音文案
                - srt_path: 字幕文件路径 (可选，没有则自动生成)
                - target_width: 目标宽度
                - target_height: 目标高度
                - transition: 转场效果 none/fade
                - bgm_dir: BGM 目录 (可选)
                - bgm_volume: BGM 音量
                - tts_provider: TTS 提供商 auto/aliyun/edge
                - tts_voice: 音色
                - tts_rate: 语速
                - enable_subtitles: 是否启用字幕
                - subtitle_position: 字幕位置
                - output_path: 输出路径

        Returns:
            {
                "success": bool,
                "error": str,
                "output_path": str,
                "duration": float,
            }
        """
        result = {
            "success": False,
            "error": "",
            "output_path": "",
            "duration": 0.0,
        }

        try:
            work = self.work_dir
            video_clips = params.get("video_clips", [])
            script_text = params.get("script_text", "")
            target_w = params.get("target_width", 1080)
            target_h = params.get("target_height", 1920)
            transition = params.get("transition", "none")
            bgm_dir = params.get("bgm_dir", "")
            bgm_volume = params.get("bgm_volume", 0.3)
            tts_provider = params.get("tts_provider", "auto")
            tts_voice = params.get("tts_voice")
            tts_rate = params.get("tts_rate", 1.0)
            enable_subtitles = params.get("enable_subtitles", True)
            subtitle_pos = params.get("subtitle_position", "bottom")
            output_path = params.get("output_path", str(work / "output.mp4"))

            if not video_clips:
                result["error"] = "没有视频片段"
                return result

            # Step 1: TTS 配音
            self._progress(0.1, "生成配音中...")
            narration_mp3 = str(work / "narration.mp3")
            narration_srt = str(work / "narration.srt")

            if script_text.strip():
                from .tts import text_to_speech
                tts_result = text_to_speech(
                    text=script_text,
                    output_mp3=narration_mp3,
                    output_srt=narration_srt if enable_subtitles else None,
                    provider=tts_provider,
                    voice=tts_voice,
                    rate=tts_rate,
                )
                if not tts_result["success"]:
                    result["error"] = f"TTS 失败: {tts_result['error']}"
                    return result
                result["duration"] = tts_result.get("duration", 0)
            else:
                # 没有文案，生成空音频
                narration_mp3 = ""
                narration_srt = ""

            # Step 2: BGM 混音
            self._progress(0.3, "混音中...")
            final_audio = str(work / "final_audio.mp3")
            if narration_mp3:
                bgm_file = ""
                if bgm_dir:
                    from .bgm import get_random_bgm
                    bgm_file = get_random_bgm(bgm_dir)

                if bgm_file:
                    from .bgm import mix_audio
                    ok, err = mix_audio(
                        narration_mp3, bgm_file, final_audio,
                        narration_volume=1.0,
                        bgm_volume=bgm_volume,
                    )
                    if not ok:
                        log.warning("BGM 混音失败，使用纯旁白: %s", err)
                        import shutil
                        shutil.copy(narration_mp3, final_audio)
                else:
                    import shutil
                    shutil.copy(narration_mp3, final_audio)
            else:
                final_audio = ""

            # Step 3: 视频拼接
            self._progress(0.5, "拼接视频中...")
            combined_video = str(work / "combined.mp4")
            from .video_composer import combine_video_clips
            ok, err = combine_video_clips(
                clips=video_clips,
                output_path=combined_video,
                target_width=target_w,
                target_height=target_h,
                transition=transition,
            )
            if not ok:
                result["error"] = f"视频拼接失败: {err}"
                return result

            # Step 4: 字幕烧录
            video_with_subs = combined_video
            if enable_subtitles and narration_srt and Path(narration_srt).exists():
                self._progress(0.75, "烧录字幕中...")
                video_with_subs = str(work / "with_subs.mp4")
                from .subtitle_render import render_subtitles
                ok, err = render_subtitles(
                    video_path=combined_video,
                    srt_path=narration_srt,
                    output_path=video_with_subs,
                    position=subtitle_pos,
                )
                if not ok:
                    log.warning("字幕烧录失败，使用无字幕版本: %s", err)
                    video_with_subs = combined_video

            # Step 5: 添加音轨
            self._progress(0.9, "合成最终视频...")
            if final_audio and Path(final_audio).exists():
                from .bgm import add_audio_to_video
                ok, err = add_audio_to_video(
                    video_with_subs, final_audio, output_path
                )
                if not ok:
                    result["error"] = f"添加音轨失败: {err}"
                    return result
            else:
                import shutil
                shutil.copy(video_with_subs, output_path)

            self._progress(1.0, "完成")
            result["success"] = True
            result["output_path"] = output_path
            gc.collect()
            return result

        except Exception as e:
            log.error("合成引擎异常: %s", e, exc_info=True)
            result["error"] = str(e)
            gc.collect()
            return result


def synthesize_video(
    params: Dict[str, Any],
    work_dir: Optional[str] = None,
    progress_cb: Optional[Callable[[float, str], None]] = None,
) -> Dict[str, Any]:
    """便捷函数：直接合成视频"""
    engine = SynthesisEngine(work_dir)
    if progress_cb:
        engine.set_progress_callback(progress_cb)
    return engine.synthesize(params)
