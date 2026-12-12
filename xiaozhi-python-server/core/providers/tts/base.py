import os
import re
import uuid
import queue
import asyncio
import threading
import time
import traceback
import concurrent.futures
from collections import deque

from core.utils import p3
from datetime import datetime
from core.utils import textUtils
from typing import Callable, Any
from abc import ABC, abstractmethod
from config.logger import setup_logging
from core.utils import opus_encoder_utils
from core.utils.tts import MarkdownCleaner
from core.utils.output_counter import add_device_output
from core.reporting.chat_reports import enqueue_tts_report
from core.handle.sendAudioHandle import sendAudioMessage
from core.utils.util import audio_bytes_to_data_stream, audio_to_data_stream
from core.providers.tts.dto.dto import (
    TTSMessageDTO,
    SentenceType,
    ContentType,
    InterfaceType,
)

TAG = __name__
logger = setup_logging()
MAX_SEGMENT_CHARS = 80
CLAUSE_BREAK_AFTER_CHARS = 36


class TTSProviderBase(ABC):
    def __init__(self, config, delete_audio_file):
        self.interface_type = InterfaceType.NON_STREAM
        self.conn = None
        self.delete_audio_file = delete_audio_file
        self.audio_file_type = "wav"
        self.output_file = config.get("output_dir", "tmp/")
        self.tts_timeout = int(config.get("tts_timeout", 15))
        self.tts_text_queue = queue.Queue()
        self.tts_audio_queue = queue.Queue()
        self.tts_audio_first_sentence = True
        self.report_on_last = False
        # sentence_id 到文本的映射，用于流式TTS获取正确的字幕文本
        self._sentence_text_map = {}
        # 加载替换词，用于一次性正则替换
        raw_words = config.get("correct_words", [])
        self.correct_words = {}
        for item in raw_words:
            parts = item.split("|", 1)
            if len(parts) == 2:
                self.correct_words[parts[0]] = parts[1]
        # 构建正则表达式，使用最长匹配优先（排序后转义拼接）
        if self.correct_words:
            # 按key长度降序排列，长的先匹配，避免短词部分干扰
            sorted_keys = sorted(self.correct_words.keys(), key=len, reverse=True)
            pattern_str = "|".join(re.escape(k) for k in sorted_keys)
            self._correct_words_pattern = re.compile(pattern_str)
        else:
            self._correct_words_pattern = None
        self.tts_text_buff = []
        self.punctuations = (
            "。",
            "？",
            "?",
            "！",
            "!",
            "；",
            ";",
            "：",
        )
        self.first_sentence_punctuations = (
            "，",
            "~",
            "、",
            ",",
            "。",
            "？",
            "?",
            "！",
            "!",
            "；",
            ";",
            "：",
        )
        self.processed_chars = 0
        self.is_first_sentence = True
        try:
            self.min_segment_chars = max(1, min(int(config.get("tts_min_segment_chars", 12)), MAX_SEGMENT_CHARS))
        except (TypeError, ValueError):
            self.min_segment_chars = 12

    def generate_filename(self, extension=".wav"):
        return os.path.join(
            self.output_file,
            f"tts-{datetime.now().date()}@{uuid.uuid4().hex}{extension}",
        )

    def handle_opus(self, opus_data: bytes):
        logger.bind(tag=TAG).debug(f"推送数据到队列里面帧数～～ {len(opus_data)}")
        self.tts_audio_queue.put((SentenceType.MIDDLE, opus_data, None, getattr(self, 'current_sentence_id', None)))

    @staticmethod
    def _run_async_with_timeout(coro_factory, timeout=30):
        """在独立事件循环中运行 async 函数，带超时保护"""
        try:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            try:
                return loop.run_until_complete(
                    asyncio.wait_for(coro_factory(), timeout=timeout)
                )
            except asyncio.TimeoutError:
                logger.bind(tag=TAG).error(f"TTS 请求超时（>{timeout}s）")
                return None
            finally:
                loop.close()
        except Exception as e:
            logger.bind(tag=TAG).error(f"TTS 异步执行异常: {e}")
            return None

    def _speech_cancelled(self, sentence_id, generation=None):
        stop_event = getattr(self.conn, "stop_event", None)
        return (self.conn.client_abort
                or getattr(self.conn, "_closing", False)
                or (sentence_id is not None and sentence_id != self.conn.sentence_id)
                or (generation is not None and generation != getattr(self.conn, "input_generation", 0))
                or (stop_event is not None and stop_event.is_set()))

    def _uses_buffered_lookahead(self):
        return False

    async def _prepare_buffered_segment(self, text, sentence_id):
        started = time.monotonic()
        spoken = MarkdownCleaner.clean_markdown(text)
        if self._correct_words_pattern:
            spoken = self._correct_words_pattern.sub(
                lambda match: self.correct_words[match.group(0)], spoken
            )
        for attempt in range(1, 6):
            if self._speech_cancelled(sentence_id):
                return None
            try:
                audio = await asyncio.wait_for(self.text_to_speak(spoken, None), self.tts_timeout)
            except Exception as error:
                logger.bind(tag=TAG).warning("语音生成失败第 {} 次，错误: {}", attempt, error)
                continue
            if audio:
                logger.bind(tag=TAG).info(
                    "tts_timing synthesis_ms={}, text_chars={}, sentence_id={}",
                    round((time.monotonic() - started) * 1000), len(text), sentence_id,
                )
                return audio
        return None

    def _emit_buffered_segment(self, text, sentence_id, audio, opus_handler, *, generation):
        if self._speech_cancelled(sentence_id, generation):
            return
        if not audio:
            logger.bind(tag=TAG).error("语音生成未完成，sentence_id={}", sentence_id)
            from core.conversation.requests import response_error
            response_error(self.conn, sentence_id)
            return

        def send_packet(data):
            if opus_handler and not self._speech_cancelled(sentence_id, generation):
                opus_handler(data)

        self.tts_audio_queue.put((SentenceType.FIRST, None, text, sentence_id))
        audio_bytes_to_data_stream(
            audio, file_type=self.audio_file_type, is_opus=True, callback=send_packet,
            sample_rate=self.conn.sample_rate, opus_encoder=self.opus_encoder,
        )

    def to_tts_stream(self, text, opus_handler: Callable[[bytes], None] = None) -> None:
        sentence_id = getattr(self, 'current_sentence_id', None)
        generation = getattr(self.conn, "input_generation", 0)
        if self._speech_cancelled(sentence_id):
            return
        if self.delete_audio_file:
            audio = self._run_async_with_timeout(
                lambda: self._prepare_buffered_segment(text, sentence_id),
                timeout=5 * self.tts_timeout + 1,
            )
            self._emit_buffered_segment(text, sentence_id, audio, opus_handler, generation=generation)
            return

        def cancelled():
            return self._speech_cancelled(sentence_id)
        original_handler = opus_handler
        def guarded_handler(data):
            if not cancelled() and original_handler:
                original_handler(data)
        opus_handler = guarded_handler
        if cancelled(): return None
        # 保留原始文本用于显示/上报
        original_text = text
        text = MarkdownCleaner.clean_markdown(text)
        # 使用正则一次性替换，避免重复遍历和部分匹配问题
        if self._correct_words_pattern:
            text = self._correct_words_pattern.sub(lambda m: self.correct_words[m.group(0)], text)
        max_repeat_time = 5
        tmp_file = self.generate_filename()
        try:
            while not os.path.exists(tmp_file) and max_repeat_time > 0:
                if cancelled(): return None
                try:
                    self._run_async_with_timeout(lambda: self.text_to_speak(text, tmp_file), timeout=self.tts_timeout)
                    if not os.path.exists(tmp_file): max_repeat_time -= 1
                except Exception as e:
                    logger.bind(tag=TAG).warning(
                        f"语音生成失败{5 - max_repeat_time + 1}次: {original_text}，错误: {e}"
                    )
                    # 未执行成功，删除文件
                    if os.path.exists(tmp_file):
                        os.remove(tmp_file)
                    max_repeat_time -= 1

            if cancelled(): return None
            if max_repeat_time > 0:
                logger.bind(tag=TAG).info(
                    f"语音生成成功: {original_text}:{tmp_file}，重试{5 - max_repeat_time}次"
                )
            else:
                logger.bind(tag=TAG).error(
                    f"语音生成失败: {original_text}，请检查网络或服务是否正常"
                )
                from core.conversation.requests import response_error
                response_error(self.conn, sentence_id)
                return None
            self.tts_audio_queue.put((SentenceType.FIRST, None, original_text, sentence_id))
            self._process_audio_file_stream(tmp_file, callback=opus_handler)
        except Exception as e:
            logger.bind(tag=TAG).error(f"Failed to generate TTS file: {e}")
            from core.conversation.requests import response_error
            response_error(self.conn, sentence_id)

    def to_tts(self, text):
        # 保留原始文本用于日志/显示
        original_text = text
        text = MarkdownCleaner.clean_markdown(text)
        if self._correct_words_pattern:
            text = self._correct_words_pattern.sub(lambda m: self.correct_words[m.group(0)], text)
        max_repeat_time = 5
        if self.delete_audio_file:
            # 需要删除文件的直接转为音频数据
            while max_repeat_time > 0:
                try:
                    audio_bytes = self._run_async_with_timeout(lambda: self.text_to_speak(text, None), timeout=self.tts_timeout)
                    if audio_bytes:
                        audio_datas = []
                        audio_bytes_to_data_stream(
                            audio_bytes,
                            file_type=self.audio_file_type,
                            is_opus=True,
                            callback=lambda data: audio_datas.append(data),
                            sample_rate=self.conn.sample_rate,
                        )
                        return audio_datas
                    else:
                        max_repeat_time -= 1
                except Exception as e:
                    logger.bind(tag=TAG).warning(
                        f"语音生成失败{5 - max_repeat_time + 1}次: {original_text}，错误: {e}"
                    )
                    max_repeat_time -= 1
            if max_repeat_time > 0:
                logger.bind(tag=TAG).info(
                    f"语音生成成功: {original_text}，重试{5 - max_repeat_time}次"
                )
            else:
                logger.bind(tag=TAG).error(
                    f"语音生成失败: {original_text}，请检查网络或服务是否正常"
                )
            return None
        else:
            tmp_file = self.generate_filename()
            try:
                while not os.path.exists(tmp_file) and max_repeat_time > 0:
                    try:
                        self._run_async_with_timeout(lambda: self.text_to_speak(text, tmp_file), timeout=self.tts_timeout)
                        if not os.path.exists(tmp_file): max_repeat_time -= 1
                    except Exception as e:
                        logger.bind(tag=TAG).warning(
                            f"语音生成失败{5 - max_repeat_time + 1}次: {original_text}，错误: {e}"
                        )
                        # 未执行成功，删除文件
                        if os.path.exists(tmp_file):
                            os.remove(tmp_file)
                        max_repeat_time -= 1

                if max_repeat_time > 0:
                    logger.bind(tag=TAG).info(
                        f"语音生成成功: {original_text}:{tmp_file}，重试{5 - max_repeat_time}次"
                    )
                else:
                    logger.bind(tag=TAG).error(
                        f"语音生成失败: {original_text}，请检查网络或服务是否正常"
                    )
                    return None

                return tmp_file
            except Exception as e:
                logger.bind(tag=TAG).error(f"Failed to generate TTS file: {e}")
                return None

    @abstractmethod
    async def text_to_speak(self, text, output_file):
        pass

    def audio_to_pcm_data_stream(
        self, audio_file_path, callback: Callable[[Any], Any] = None
    ):
        """音频文件转换为PCM编码"""
        return audio_to_data_stream(audio_file_path, is_opus=False, callback=callback, sample_rate=self.conn.sample_rate, opus_encoder=None)

    def audio_to_opus_data_stream(
        self, audio_file_path, callback: Callable[[Any], Any] = None
    ):
        """音频文件转换为Opus编码"""
        return audio_to_data_stream(audio_file_path, is_opus=True, callback=callback, sample_rate=self.conn.sample_rate, opus_encoder=self.opus_encoder)

    def tts_one_sentence(
        self,
        conn,
        content_type,
        content_detail=None,
        content_file=None,
        sentence_id=None,
    ):
        """发送一句话"""
        if not sentence_id:
            if conn.sentence_id:
                sentence_id = conn.sentence_id
            else:
                sentence_id = str(uuid.uuid4().hex)
                conn.sentence_id = sentence_id
        # 对于单句的文本，进行分段处理
        segments = re.split(r"([。！？!?；;\n])", content_detail)
        for seg in segments:
            self.tts_text_queue.put(
                TTSMessageDTO(
                    sentence_id=sentence_id,
                    sentence_type=SentenceType.MIDDLE,
                    content_type=content_type,
                    content_detail=seg,
                    content_file=content_file,
                )
            )

    async def open_audio_channels(self, conn):
        self.conn = conn

        # 使用硬件 output sample_rate 创建 Opus 编码器（默认 24000）
        sr = getattr(conn, "server_sample_rate", conn.sample_rate)
        if not hasattr(self, 'opus_encoder') or self.opus_encoder is None:
            self.opus_encoder = opus_encoder_utils.OpusEncoderUtils(
                sample_rate=sr, channels=1, frame_size_ms=60
            )

        # tts 消化线程
        self.tts_priority_thread = threading.Thread(
            target=self.tts_text_priority_thread, daemon=True
        )
        self.tts_priority_thread.start()

        # 音频播放 消化线程
        self.audio_play_priority_thread = threading.Thread(
            target=self._audio_play_priority_thread, daemon=True
        )
        self.audio_play_priority_thread.start()

    def store_tts_text(self, sentence_id, text):
        """存储指定 sentence_id 对应的文本，用于流式TTS获取正确的字幕文本

        Args:
            sentence_id: 会话ID
            text: 要存储的文本
        """
        if sentence_id and text:
            self._sentence_text_map[sentence_id] = text
            # 只保留最近 5 个，防止内存泄漏
            if len(self._sentence_text_map) > 5:
                oldest = next(iter(self._sentence_text_map))
                del self._sentence_text_map[oldest]

    def get_tts_text(self, sentence_id):
        """获取指定 sentence_id 对应的文本

        Args:
            sentence_id: 会话ID

        Returns:
            str: 对应的文本，如果不存在返回 None
        """
        return self._sentence_text_map.get(sentence_id)

    def clear_tts_text(self, sentence_id):
        """清除指定 sentence_id 的文本

        Args:
            sentence_id: 会话ID
        """
        if sentence_id in self._sentence_text_map:
            del self._sentence_text_map[sentence_id]

    # 这里默认是非流式的处理方式
    # 流式处理方式请在子类中重写
    def tts_text_priority_thread(self):
        lookahead = self._uses_buffered_lookahead()
        prepared = deque()
        turn_generation = getattr(self.conn, "input_generation", 0)

        def play_prepared(*, ready_only=False, leave=0):
            while len(prepared) > leave:
                sentence_id, generation, text, opus_handler, future = prepared[0]
                if self._speech_cancelled(sentence_id, generation):
                    prepared.popleft()
                    future.cancel()
                    continue
                if not future.done():
                    if ready_only:
                        return
                    concurrent.futures.wait((future,), timeout=0.05)
                    continue
                prepared.popleft()
                if not future.cancelled():
                    self._emit_buffered_segment(
                        text, sentence_id, future.result(), opus_handler, generation=generation
                    )

        def synthesize(text, opus_handler=None):
            sentence_id = getattr(self, "current_sentence_id", None)
            if self._speech_cancelled(sentence_id, turn_generation):
                return
            if not lookahead:
                self.to_tts_stream(text, opus_handler=opus_handler)
                return
            coroutine = self._prepare_buffered_segment(text, sentence_id)
            try:
                future = asyncio.run_coroutine_threadsafe(coroutine, self.conn.loop)
            except RuntimeError:
                coroutine.close()
                raise
            prepared.append((sentence_id, turn_generation, text, opus_handler, future))
            # One segment of lookahead. Decode and publish in order on this thread.
            play_prepared(leave=1)

        pending_message = None
        while not self.conn.stop_event.is_set():
            try:
                play_prepared(ready_only=True)
                message = pending_message if pending_message is not None else self.tts_text_queue.get(
                    timeout=0.025 if prepared else 1
                )
                pending_message = None
                if self.conn.client_abort:
                    logger.bind(tag=TAG).info("收到打断信息，终止TTS文本处理线程")
                    continue
                # 过滤旧消息：检查sentence_id是否匹配
                if message.sentence_id != self.conn.sentence_id:
                    continue
                if message.sentence_type == SentenceType.FIRST:
                    play_prepared()
                    if self._speech_cancelled(message.sentence_id):
                        continue
                    turn_generation = getattr(self.conn, "input_generation", 0)
                    self.current_sentence_id = message.sentence_id
                    self.processed_chars = 0
                    self.tts_text_buff = []
                    self.is_first_sentence = True
                    self.tts_audio_first_sentence = True
                elif ContentType.TEXT == message.content_type:
                    self.tts_text_buff.append(message.content_detail)
                    # Coalesce available text without crossing a FILE, FIRST or LAST boundary.
                    pending_message = self._collect_queued_text(message.sentence_id)
                    while (segment_text := self._get_segment_text()) is not None:
                        if segment_text:
                            synthesize(segment_text, opus_handler=self.handle_opus)
                elif ContentType.FILE == message.content_type:
                    self._process_remaining_text_stream(
                        opus_handler=self.handle_opus, synthesize=synthesize
                    )
                    play_prepared()
                    tts_file = message.content_file
                    if (tts_file and not self._speech_cancelled(message.sentence_id, turn_generation)
                            and os.path.exists(tts_file)):
                        self._process_audio_file_stream(
                            tts_file, callback=self.handle_opus
                        )
                if message.sentence_type == SentenceType.LAST:
                    self._process_remaining_text_stream(
                        opus_handler=self.handle_opus, synthesize=synthesize
                    )
                    play_prepared()
                    if not self._speech_cancelled(message.sentence_id, turn_generation):
                        self.tts_audio_queue.put(
                            (message.sentence_type, [], message.content_detail, message.sentence_id)
                        )

            except queue.Empty:
                continue
            except Exception as e:
                logger.bind(tag=TAG).error(
                    f"处理TTS文本失败: {str(e)}, 类型: {type(e).__name__}, 堆栈: {traceback.format_exc()}"
                )
                from core.conversation.requests import response_error
                response_error(self.conn, getattr(self,'current_sentence_id',None))
                continue

        for *_, future in prepared:
            future.cancel()

    def _audio_play_priority_thread(self):
        # 需要上报的文本和音频列表
        enqueue_text = None
        enqueue_sentence = None
        enqueue_audio = []
        while not self.conn.stop_event.is_set():
            text = None
            sentence_id = None
            try:
                try:
                    item = self.tts_audio_queue.get(timeout=0.1)
                    if len(item) == 4:
                        sentence_type, audio_datas, text, sentence_id = item
                    else:
                        sentence_type, audio_datas, text = item
                        sentence_id = None
                except queue.Empty:
                    if self.conn.stop_event.is_set():
                        break
                    continue

                if self.conn.client_abort:
                    logger.bind(tag=TAG).debug("收到打断信号，跳过当前音频数据")
                    enqueue_text, enqueue_audio = None, []
                    continue

                # Text-only history follows the paced subtitle callback instead
                # of synthesis/enqueue time. Keep legacy audio-history reporting.
                legacy_report = self.report_on_last or self.conn.chat_history_conf == 2
                if legacy_report and sentence_type is not SentenceType.MIDDLE:
                    if self.report_on_last:
                        # 累积模式：适用于全程只有一个语音流的TTS（如seed-tts-2.0）
                        # FIRST时只记录文本，音频持续累积，仅在LAST时统一上报
                        if text:
                            enqueue_text = text
                            enqueue_sentence = sentence_id or self.conn.sentence_id
                        if sentence_type == SentenceType.LAST:
                            enqueue_tts_report(self.conn, enqueue_text, enqueue_audio, enqueue_sentence)
                            enqueue_audio = []
                            enqueue_text = None
                    else:
                        # 非累积模式：每个句子分别上报
                        if enqueue_text is not None:
                            enqueue_tts_report(self.conn, enqueue_text, enqueue_audio, enqueue_sentence)
                        enqueue_audio = []
                        enqueue_text = text
                        enqueue_sentence = sentence_id or self.conn.sentence_id

                # 收集上报音频数据
                if legacy_report and isinstance(audio_datas, bytes):
                    enqueue_audio.append(audio_datas)

                # 发送音频
                future = asyncio.run_coroutine_threadsafe(
                    sendAudioMessage(self.conn, sentence_type, audio_datas, text, sentence_id,
                                     report_text=not legacy_report),
                    self.conn.loop,
                )
                try:
                    future.result(timeout=300)
                except TimeoutError:
                    future.cancel()
                    from core.conversation.requests import response_error
                    response_error(self.conn,sentence_id)
                    logger.bind(tag=TAG).error(f"发送音频超时（>300s），跳过: {text}")
                    continue

                # 记录输出和报告
                if self.conn.max_output_size > 0 and text:
                    add_device_output(self.conn.headers.get("device-id"), len(text))

            except Exception as e:
                logger.bind(tag=TAG).error(f"audio_play_priority_thread: {text} {e}")
                from core.conversation.requests import response_error
                response_error(self.conn, locals().get('sentence_id'))

    async def start_session(self, session_id):
        pass

    async def finish_session(self, session_id):
        pass

    async def close(self):
        """资源清理方法"""
        self._sentence_text_map.clear()
        if hasattr(self, "ws") and self.ws:
            await self.ws.close()

    def _collect_queued_text(self, sentence_id):
        """Drain bounded, contiguous text; return the first unconsumed boundary."""
        collected = 0
        while collected < 240:
            try:
                message = self.tts_text_queue.get_nowait()
            except queue.Empty:
                return None
            if (message.sentence_id != sentence_id
                    or message.sentence_type != SentenceType.MIDDLE
                    or message.content_type != ContentType.TEXT):
                return message
            self.tts_text_buff.append(message.content_detail)
            collected += len(message.content_detail or '')
        return None

    def _get_segment_text(self, *, flush=False):
        current_text = "".join(self.tts_text_buff)[self.processed_chars:]
        if not current_text:
            return None

        config = getattr(self.conn, "config", {})
        try:
            minimum = int(config.get("tts_min_segment_chars", self.min_segment_chars))
        except (TypeError, ValueError):
            minimum = self.min_segment_chars
        minimum = max(1, min(minimum, MAX_SEGMENT_CHARS))

        window = current_text[:MAX_SEGMENT_CHARS]
        if flush and len(current_text) <= MAX_SEGMENT_CHARS:
            end = len(current_text)
        else:
            end = 0
            punctuation = self.first_sentence_punctuations if self.is_first_sentence else self.punctuations
            for pos, char in enumerate(window, 1):
                if (char in punctuation
                        and len(textUtils.get_string_no_punctuation_or_emoji(window[:pos])) >= minimum):
                    end = pos
                    if self.is_first_sentence:
                        break
            if not end:
                clause_minimum = max(minimum, CLAUSE_BREAK_AFTER_CHARS)
                end = max(window.rfind(mark, clause_minimum) for mark in "，、,\n") + 1
            if not end:
                if len(window) < MAX_SEGMENT_CHARS:
                    return None
                # Prefer a clause or word boundary when a long segment has no sentence ending.
                end = max(window.rfind(mark, minimum) for mark in "，、, \n") + 1 or len(window)
        self.processed_chars += end
        segment = textUtils.get_string_no_punctuation_or_emoji(current_text[:end])
        if segment:
            self.is_first_sentence = False
        return segment

    def _process_audio_file_stream(
        self, tts_file, callback: Callable[[Any], Any]
    ) -> None:
        """处理音频文件并转换为指定格式

        Args:
            tts_file: 音频文件路径
            callback: 文件处理函数
        """
        if tts_file.endswith(".p3"):
            p3.decode_opus_from_file_stream(tts_file, callback=callback)
        elif self.conn.audio_format == "pcm":
            self.audio_to_pcm_data_stream(tts_file, callback=callback)
        else:
            self.audio_to_opus_data_stream(tts_file, callback=callback)

        if (
            self.delete_audio_file
            and tts_file is not None
            and os.path.exists(tts_file)
            and tts_file.startswith(self.output_file)
        ):
            os.remove(tts_file)

    def _process_remaining_text_stream(
        self, opus_handler: Callable[[bytes], None] = None, *, synthesize=None,
    ):
        """Flush the remaining text through the same segment size limit."""
        synthesize = synthesize or self.to_tts_stream
        spoken = False
        while (segment_text := self._get_segment_text(flush=True)) is not None:
            if segment_text:
                synthesize(segment_text, opus_handler=opus_handler)
                spoken = True
        return spoken
